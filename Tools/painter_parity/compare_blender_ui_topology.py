"""Compare Blender area topology with a manually annotated Painter reference.

This reports structural differences (area presence, editor type, bounds, and
required scene state). It is not a pixel-perfect score or proof of feature parity.
"""
import argparse
import json
from pathlib import Path


def _box_from_capture(area):
    box = area.get("geometry_normalized", {})
    x = float(box.get("x", 0.0))
    y = float(box.get("y", 0.0))
    return [x, y, x + float(box.get("width", 0.0)), y + float(box.get("height", 0.0))]


def _iou(a, b):
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union else 0.0


def _edge_deltas(expected, actual):
    return {
        key: round(actual[index] - expected[index], 5)
        for index, key in enumerate(("left", "top", "right", "bottom"))
    }


def compare(reference, candidate):
    windows = candidate.get("windows", [])
    areas = [area for window in windows for area in window.get("areas", [])]
    used = set()
    results = []
    for role in reference.get("areas", []):
        pool = [
            (index, area) for index, area in enumerate(areas)
            if area.get("type") == role.get("type")
            and (role.get("ui_type") is None or area.get("ui_type") == role["ui_type"])
        ]
        target = role["bounds"]
        ranked = sorted(
            ((-_iou(target, _box_from_capture(area)), index, area) for index, area in pool),
            key=lambda item: item[0],
        )
        if not ranked:
            results.append({
                "id": role["id"],
                "status": "missing",
                "expected_type": role.get("type"),
                "expected_ui_type": role.get("ui_type"),
                "reference_bounds": target,
            })
            continue
        _, index, area = ranked[0]
        used.add(index)
        actual = _box_from_capture(area)
        results.append({
            "id": role["id"],
            "status": "matched",
            "expected_type": role.get("type"),
            "expected_ui_type": role.get("ui_type"),
            "candidate_area_type": area.get("type"),
            "candidate_ui_type": area.get("ui_type"),
            "reference_bounds": target,
            "candidate_bounds": actual,
            "intersection_over_union": round(_iou(target, actual), 5),
            "edge_delta_candidate_minus_reference": _edge_deltas(target, actual),
            "reference_notes": role.get("notes", []),
        })

    forbidden = []
    for rule in reference.get("forbidden_areas", []):
        found = [
            {"type": area.get("type"), "ui_type": area.get("ui_type"),
             "bounds": _box_from_capture(area)}
            for area in areas
            if area.get("type") == rule.get("type")
            and (rule.get("ui_type") is None or area.get("ui_type") == rule["ui_type"])
        ]
        forbidden.append({
            "type": rule.get("type"),
            "ui_type": rule.get("ui_type"),
            "present": bool(found),
            "reason": rule.get("reason", ""),
            "matches": found,
        })

    expected_scene = reference.get("required_scene_state", {})
    actual_scene = candidate.get("scene", {})
    state_checks = [
        {"field": key, "expected": value, "actual": actual_scene.get(key),
         "match": actual_scene.get(key) == value}
        for key, value in expected_scene.items()
    ]
    extra = [
        {"type": area.get("type"), "ui_type": area.get("ui_type"),
         "bounds": _box_from_capture(area)}
        for index, area in enumerate(areas) if index not in used
    ]
    return {
        "schema": "atlas-ui-topology-comparison/v1",
        "reference_id": reference.get("id"),
        "candidate_schema": candidate.get("schema"),
        "candidate_blender_version": candidate.get("blender_version"),
        "candidate_workspaces": [window.get("workspace") for window in windows],
        "candidate_area_count": len(areas),
        "reference_area_results": results,
        "forbidden_area_results": forbidden,
        "required_scene_state_results": state_checks,
        "unassigned_candidate_areas": extra,
        "interpretation": (
            "Bounds and editor types expose layout differences for review. "
            "The reference bounds are manual estimates from a screenshot; "
            "no aggregate percentage establishes visual or functional parity."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
    print(json.dumps(compare(reference, candidate), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
