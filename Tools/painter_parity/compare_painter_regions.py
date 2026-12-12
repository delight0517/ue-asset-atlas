#!/usr/bin/env python3
"""Compare named UI regions in Substance Painter and Blender screenshots.

Region coordinates are normalized independently in each original screenshot.
The tool creates per-region crops, overlays, difference maps, and an AI-readable
review brief. Pixel and SSIM values are evidence for review, not parity claims.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw

RESAMPLE = Image.Resampling.LANCZOS
SSIM_C1 = 0.01 ** 2
SSIM_C2 = 0.03 ** 2


def crop_normalized(image: Image.Image, box: list[float]) -> Image.Image:
    left, top, right, bottom = box
    bounds = (
        max(0, min(image.width - 1, math.floor(left * image.width))),
        max(0, min(image.height - 1, math.floor(top * image.height))),
        max(1, min(image.width, math.ceil(right * image.width))),
        max(1, min(image.height, math.ceil(bottom * image.height))),
    )
    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError(f"Normalized crop is empty: {box}")
    return image.crop(bounds)


def contain(image: Image.Image, size: tuple[int, int]) -> tuple[Image.Image, Image.Image]:
    width, height = size
    scale = min(width / image.width, height / image.height)
    resized_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    resized = image.resize(resized_size, RESAMPLE)
    canvas = Image.new("RGB", size, (0, 0, 0))
    valid = Image.new("L", size, 0)
    left, top = (width - resized_size[0]) // 2, (height - resized_size[1]) // 2
    canvas.paste(resized, (left, top))
    ImageDraw.Draw(valid).rectangle(
        (left, top, left + resized_size[0] - 1, top + resized_size[1] - 1), fill=255
    )
    return canvas, valid


def _blur_rgb(values: np.ndarray) -> np.ndarray:
    sigma = 1.5
    radius = 5
    positions = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-(positions * positions) / (2.0 * sigma * sigma))
    kernel /= kernel.sum()

    def blur_axis(source: np.ndarray, axis: int) -> np.ndarray:
        pad = [(0, 0), (0, 0), (0, 0)]
        pad[axis] = (radius, radius)
        padded = np.pad(source, pad, mode="reflect")
        result = np.zeros_like(source)
        length = source.shape[axis]
        for index, weight in enumerate(kernel):
            start = index
            end = start + length
            if axis == 0:
                result += padded[start:end, :, :] * weight
            else:
                result += padded[:, start:end, :] * weight
        return result

    return blur_axis(blur_axis(values, 0), 1)


def ssim_mean(reference: Image.Image, candidate: Image.Image, valid: Image.Image) -> float:
    x = np.asarray(reference, dtype=np.float64) / 255.0
    y = np.asarray(candidate, dtype=np.float64) / 255.0
    mx, my = _blur_rgb(x), _blur_rgb(y)
    vx = np.maximum(_blur_rgb(x * x) - mx * mx, 0.0)
    vy = np.maximum(_blur_rgb(y * y) - my * my, 0.0)
    cov = _blur_rgb(x * y) - mx * my
    numerator = (2 * mx * my + SSIM_C1) * (2 * cov + SSIM_C2)
    denominator = (mx * mx + my * my + SSIM_C1) * (vx + vy + SSIM_C2)
    score = numerator / np.maximum(denominator, 1e-12)
    mask = np.asarray(valid, dtype=np.uint8) > 0
    return float(np.mean(score[mask])) if np.any(mask) else 0.0


def validate_spec(spec: dict) -> list[dict]:
    regions = spec.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ValueError("Region file must contain a non-empty 'regions' array.")
    seen = set()
    for region in regions:
        if not isinstance(region, dict):
            raise ValueError("Each region must be a JSON object.")
        name = region.get("id")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name):
            raise ValueError(f"Invalid region id: {name!r}")
        if name in seen:
            raise ValueError(f"Duplicate region id: {name}")
        seen.add(name)
        for key in ("reference", "candidate"):
            box = region.get(key)
            if (not isinstance(box, list) or len(box) != 4
                    or any(not isinstance(v, (int, float)) for v in box)
                    or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)):
                raise ValueError(f"Region {name!r} needs a normalized {key} box [left,top,right,bottom].")
        priority = region.get("priority", 3)
        if not isinstance(priority, int) or not 1 <= priority <= 5:
            raise ValueError(f"Region {name!r} priority must be an integer from 1 to 5.")
        checks = region.get("checks", [])
        if not isinstance(checks, list) or any(not isinstance(item, str) for item in checks):
            raise ValueError(f"Region {name!r} checks must be an array of strings.")
    return regions


def compare_region(reference: Image.Image, candidate: Image.Image, region: dict,
                   out_dir: Path, threshold: int) -> dict:
    ref_crop = crop_normalized(reference, region["reference"]).convert("RGB")
    candidate_crop = crop_normalized(candidate, region["candidate"]).convert("RGB")
    fitted, valid = contain(candidate_crop, ref_crop.size)
    diff = ImageChops.difference(ref_crop, fitted)
    channels = [diff.getchannel(i) for i in range(3)]
    max_error = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    mask = ImageChops.multiply(max_error.point(lambda value: 255 if value > threshold else 0), valid)
    valid_pixels = max(1, valid.histogram()[255])
    mismatch_pixels = sum(mask.histogram()[1:])
    diff_hist = ImageChops.multiply(max_error, valid).histogram()
    mean_error = sum(value * count for value, count in enumerate(diff_hist)) / valid_pixels
    agreement = 1.0 - mismatch_pixels / valid_pixels
    ssim = ssim_mean(ref_crop, fitted, valid)
    valid_ratio = valid_pixels / (ref_crop.width * ref_crop.height)
    reference_aspect = ref_crop.width / ref_crop.height
    candidate_aspect = candidate_crop.width / candidate_crop.height
    aspect_similarity = min(reference_aspect, candidate_aspect) / max(reference_aspect, candidate_aspect)
    reference_area_fraction = (region["reference"][2] - region["reference"][0]) * (region["reference"][3] - region["reference"][1])
    candidate_area_fraction = (region["candidate"][2] - region["candidate"][0]) * (region["candidate"][3] - region["candidate"][1])
    area_similarity = min(reference_area_fraction, candidate_area_fraction) / max(reference_area_fraction, candidate_area_fraction)
    same_state = bool(region.get("same_state", False))
    geometry_interpretable = aspect_similarity >= 0.7 and valid_ratio >= 0.7
    metrics_interpretable = same_state and geometry_interpretable
    if not same_state:
        metrics_warning = "State/content was not confirmed as matched; pixel and SSIM values are diagnostic only."
        comparison_status = "unconfirmed_state"
    elif not geometry_interpretable:
        metrics_warning = "Crop shapes differ substantially; use crop geometry and overlay, not pixel scores."
        comparison_status = "geometry_mismatch"
    else:
        metrics_warning = ""
        comparison_status = "reviewable_match"

    overlay = Image.blend(ref_crop, fitted, 0.5)
    draw = ImageDraw.Draw(overlay)
    if metrics_interpretable:
        label = f'{region.get("label", region["id"])} | pixel {agreement:.1%} | SSIM {ssim:.3f}'
    else:
        label = f'{region.get("label", region["id"])} | {comparison_status.upper()} | diagnostic only'
    draw.rectangle((0, 0, min(overlay.width, 900), 28), fill=(20, 20, 20))
    draw.text((8, 6), label, fill=(255, 255, 255))
    safe_id = region["id"]
    overlay.save(out_dir / f"{safe_id}_overlay.png")
    heat = Image.merge("RGB", (max_error, Image.new("L", ref_crop.size, 0), mask))
    heat.putalpha(valid)
    heat.save(out_dir / f"{safe_id}_difference.png")

    return {
        "id": safe_id,
        "label": region.get("label", safe_id),
        "priority": region.get("priority", 3),
        "same_state": same_state,
        "comparison_status": comparison_status,
        "reference_box_normalized": region["reference"],
        "candidate_box_normalized": region["candidate"],
        "reference_crop_size": list(ref_crop.size),
        "candidate_crop_size": list(candidate_crop.size),
        "reference_crop_aspect": round(reference_aspect, 6),
        "candidate_crop_aspect": round(candidate_aspect, 6),
        "aspect_similarity": round(aspect_similarity, 6),
        "normalized_area_similarity": round(area_similarity, 6),
        "pixel_metrics_interpretable": metrics_interpretable,
        "metrics_warning": metrics_warning,
        "valid_pixel_ratio": round(valid_ratio, 6),
        "pixel_agreement_at_threshold": round(agreement, 6),
        "mean_max_channel_error_0_255": round(mean_error, 4),
        "ssim_local_approx": round(ssim, 6),
        "checks_for_visual_review": region.get("checks", []),
        "outputs": [f"{safe_id}_overlay.png", f"{safe_id}_difference.png"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--regions", required=True, type=Path, help="JSON file with named normalized crop boxes")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--threshold", type=int, default=24)
    args = parser.parse_args()
    if not 0 <= args.threshold <= 255:
        parser.error("--threshold must be from 0 to 255")

    spec = json.loads(args.regions.read_text(encoding="utf-8"))
    regions = validate_spec(spec)
    reference = Image.open(args.reference).convert("RGB")
    candidate = Image.open(args.candidate).convert("RGB")
    args.out.mkdir(parents=True, exist_ok=True)
    results = [compare_region(reference, candidate, region, args.out, args.threshold) for region in regions]
    results.sort(key=lambda item: (-item["priority"], item["pixel_agreement_at_threshold"]))

    report = {
        "reference": str(args.reference.resolve()),
        "candidate": str(args.candidate.resolve()),
        "regions_spec": str(args.regions.resolve()),
        "reference_size": list(reference.size),
        "candidate_size": list(candidate.size),
        "pixel_threshold": args.threshold,
        "same_state_regions": sum(item["same_state"] for item in results),
        "reviewable_match_regions": sum(item["comparison_status"] == "reviewable_match" for item in results),
        "unconfirmed_state_regions": sum(item["comparison_status"] == "unconfirmed_state" for item in results),
        "geometry_mismatch_regions": sum(item["comparison_status"] == "geometry_mismatch" for item in results),
        "region_count": len(results),
        "results_worst_first": results,
        "interpretation": "Region scores are diagnostic. SSIM is a local Gaussian approximation; neither metric establishes semantic or functional equivalence.",
    }
    (args.out / "regions_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with (args.out / "regions_report.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        fields = ["id", "label", "priority", "same_state", "comparison_status", "pixel_metrics_interpretable",
                  "aspect_similarity", "normalized_area_similarity", "pixel_agreement_at_threshold",
                  "ssim_local_approx", "mean_max_channel_error_0_255", "valid_pixel_ratio", "outputs"]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for item in results:
            writer.writerow({key: json.dumps(item[key], ensure_ascii=False) if isinstance(item[key], list) else item[key]
                             for key in fields})
    lines = [
        "# Painter UI named-region review",
        "",
        f"- Reference: {args.reference} ({reference.width}x{reference.height})",
        f"- Blender/Atlas: {args.candidate} ({candidate.width}x{candidate.height})",
        f"- Regions: {len(results)}; same-state regions explicitly marked: {report['same_state_regions']}",
        "- Read each score alongside its overlay and review checklist. Scores are not a parity percentage.",
        "- Only regions explicitly confirmed as the same UI state are eligible for pixel/SSIM review; unconfirmed regions are diagnostic only.",
        f"- Reviewable same-state regions: {report['reviewable_match_regions']}/{len(results)}.",
        "",
    ]
    for item in results:
        lines.extend([
            f"## {item['label']} (priority {item['priority']})",
            f"- State matched: {'yes' if item['same_state'] else 'not confirmed'}",
            f"- Pixel metrics interpretable: {'yes' if item['pixel_metrics_interpretable'] else ('no; same state unconfirmed' if item['comparison_status'] == 'unconfirmed_state' else 'no; crop geometry differs')}; aspect similarity: {item['aspect_similarity']:.2f}; normalized area similarity: {item['normalized_area_similarity']:.2f}",
            f"- {'Pixel agreement' if item['pixel_metrics_interpretable'] else 'Diagnostic pixel agreement'}: {item['pixel_agreement_at_threshold']:.2%}; {'local SSIM' if item['pixel_metrics_interpretable'] else 'diagnostic SSIM'}: {item['ssim_local_approx']:.4f}; mean error: {item['mean_max_channel_error_0_255']:.2f}/255",
            f"- Metric note: {item['metrics_warning'] or 'State/content still requires human review.'}",
            f"- Reference crop: {item['reference_box_normalized']}; candidate crop: {item['candidate_box_normalized']}",
            f"- Visual checks: {'; '.join(item['checks_for_visual_review']) if item['checks_for_visual_review'] else 'Add explicit visual checks to the regions JSON.'}",
            f"- Evidence: {item['outputs'][0]}, {item['outputs'][1]}",
            "",
        ])
    (args.out / "analysis_brief.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"region_count": len(results), "outputs": ["regions_report.json", "regions_report.csv", "analysis_brief.md"]}, indent=2))


if __name__ == "__main__":
    main()
