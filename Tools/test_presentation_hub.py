"""Unit tests for Tools/presentation_hub.py and strict .spp / UE5 anti-substitution validation."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor

TOOLS_DIR = Path(__file__).resolve().parent
BLEND2PDF_DIR = Path.home() / "appDev" / "blend2pdf"
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(BLEND2PDF_DIR))

import presentation_hub as hub  # noqa: E402
from presentation_validator import PresentationValidationError, validate_presentation  # noqa: E402
from ue5_capture import find_unreal_editor  # noqa: E402


def _make_textured_png(path: Path, color: tuple[int, int, int]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (320, 200), color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([20, 20, 140, 140], outline=(240, 240, 240), width=4)
    draw.line([0, 0, 320, 200], fill=(220, 160, 80), width=3)
    im.save(path, "PNG")
    h = hashlib.sha256(path.read_bytes()).hexdigest()
    return h


def _build_valid_fixture(base: Path) -> tuple[Path, dict]:
    assets = base / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    _make_textured_png(assets / "sample.png", (40, 80, 120))
    _make_textured_png(assets / "spp_uv_master_sheet.png", (20, 24, 32))
    _make_textured_png(assets / "spp_shots" / "pillar" / "03_uv_layout.png", (22, 26, 34))

    ue_dir = assets / "ue5_lit"
    ue_shots = []
    for i in range(1, 5):
        fname = f"ue5_lit_{i}.png"
        sha = _make_textured_png(ue_dir / fname, (30 + i * 15, 50, 70))
        ue_shots.append({"file": fname, "label": f"UE5 Shot {i}", "sha256": sha})
    (ue_dir / "ue5_capture_manifest.json").write_text(
        json.dumps({
            "schema_version": 1,
            "source_kind": "unreal_engine_5_lit",
            "capture_executable": r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe",
            "shots": ue_shots,
        }),
        encoding="utf-8",
    )

    cfg = {
        "meta": {
            "title": "Test 3D Showcase",
            "subtitle": "Minimal Prompt Deck",
            "author": "TestAuthor",
        },
        "page1": {
            "concept_image": "assets/sample.png",
            "floorplan_image": "assets/sample.png",
            "blocking_images": ["assets/sample.png", "assets/sample.png"],
            "assets_title": "Assets",
            "asset_list": ["Crate x 4", "Lamp x 2"],
        },
        "page2": {
            "title": "Wireframe & UV Unwrap (.spp)",
            "uv_sheet_image": "assets/spp_uv_master_sheet.png",
            "wireframe_iso": "assets/sample.png",
            "uv_props": [
                {
                    "label": "pillar.spp",
                    "spp_file": "pillar.spp",
                    "objects": ["Cube.021"],
                    "texture_sets": ["DefaultMaterial"],
                    "objects_summary": "Obj: Cube.021 · Set: DefaultMaterial",
                    "image": "assets/spp_shots/pillar/03_uv_layout.png",
                    "source_kind": "spp_2d_uv",
                }
            ],
        },
        "page3": {
            "title": "Textured Assets & PBR Props",
            "subtitle": "PBR Props",
            "props": [{"label": "Crate", "desc": "Metal Box", "image": "assets/sample.png"}],
        },
        "page4": {
            "title": "Final Scene & Lighting",
            "subtitle": "LibraryEscapeMap · Unreal Engine 5 In-Engine Lit",
            "lit_source": "unreal_engine_5",
            "lit_manifest": "assets/ue5_lit/ue5_capture_manifest.json",
            "hero_top": "assets/ue5_lit/ue5_lit_1.png",
            "hero_mid": "assets/ue5_lit/ue5_lit_2.png",
            "bottom_left": "assets/ue5_lit/ue5_lit_3.png",
            "bottom_right": "assets/ue5_lit/ue5_lit_4.png",
            "shot_labels": ["UE5 Shot 1", "UE5 Shot 2", "UE5 Shot 3", "UE5 Shot 4"],
        },
    }
    json_path = base / "presentation.json"
    json_path.write_text(json.dumps(cfg), encoding="utf-8")
    return json_path, cfg


class PresentationHubTests(unittest.TestCase):
    def test_status_reports_tools_and_presets(self) -> None:
        st = hub.get_status()
        self.assertTrue(st["ok"])
        self.assertIn("tools", st)
        self.assertTrue(st["tools"]["validator_ready"])
        self.assertIn("presets", st)
        preset_ids = {p["id"] for p in st["presets"]}
        self.assertEqual(preset_ids, {"library_escape", "blend_auto", "fast_rebuild", "ai_brief"})

    def test_allowed_path_guard_blocks_outside_paths(self) -> None:
        self.assertIsNone(hub.is_allowed_presentation_path(r"C:\Windows\System32\cmd.exe"))
        self.assertIsNone(hub.is_allowed_presentation_path(""))
        allowed = hub.is_allowed_presentation_path(str(hub.DEFAULT_ATLAS_PRESENTATION_DIR / "presentation.json"))
        self.assertIsNotNone(allowed)

    def test_generate_pptx_from_json_creates_4_native_slides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            json_path, _ = _build_valid_fixture(base)
            out_pptx = base / "output" / "Test_Showcase.pptx"

            res = hub.generate_pptx_from_json(json_path, out_pptx)
            self.assertTrue(res.is_file())

            prs = Presentation(str(res))
            self.assertEqual(len(prs.slides), 4)
            slide1_texts = [sh.text for sh in prs.slides[0].shapes if sh.has_text_frame]
            self.assertTrue(any("Test 3D Showcase" in t for t in slide1_texts))
            self.assertTrue(any("Crate x 4" in t for t in slide1_texts))
            slide2_texts = [sh.text for sh in prs.slides[1].shapes if sh.has_text_frame]
            self.assertTrue(any("pillar.spp" in t for t in slide2_texts))
            self.assertTrue(any("Cube.021" in t for t in slide2_texts))

    def test_validator_rejects_wireframe_uv_substitution_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            _, cfg = _build_valid_fixture(base)
            _make_textured_png(base / "assets" / "wireframe_top.png", (18, 20, 24))
            cfg["page2"]["uv_sheet_image"] = "assets/wireframe_top.png"
            with self.assertRaises(PresentationValidationError) as ctx:
                validate_presentation(cfg, base, require_spp_uv=True, require_ue5_lit=True)
            self.assertIn("wireframe", str(ctx.exception).lower())

    def test_validator_rejects_blender_eevee_lit_substitution_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            _, cfg = _build_valid_fixture(base)
            _make_textured_png(base / "assets" / "lit_1.png", (30, 30, 30))
            cfg["page4"]["lit_source"] = "blender_eevee"
            cfg["page4"]["hero_top"] = "assets/lit_1.png"
            with self.assertRaises(PresentationValidationError) as ctx:
                validate_presentation(cfg, base, require_spp_uv=True, require_ue5_lit=True)
            self.assertIn("unreal_engine_5", str(ctx.exception).lower())

    def test_ue5_capture_rejects_unrealeditor_cmd_exe(self) -> None:
        with self.assertRaises(ValueError):
            find_unreal_editor(r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe")

    def test_generate_pptx_from_json_uses_open_source_light_studio_palette(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            json_path, _ = _build_valid_fixture(base)
            out_pptx = base / "output" / "Light_Showcase.pptx"
            hub.generate_pptx_from_json(json_path, out_pptx)

            prs = Presentation(str(out_pptx))
            self.assertEqual(round(prs.slide_width.inches, 2), 13.33)
            self.assertEqual(round(prs.slide_height.inches, 2), 7.50)

            forbidden = {RGBColor(0x12, 0x16, 0x1C), RGBColor(0x1B, 0x22, 0x2B), RGBColor(0xD4, 0x88, 0x4E)}
            seen_fills: set[RGBColor] = set()
            seen_fonts: set[RGBColor] = set()
            for slide in prs.slides:
                self.assertEqual(slide.background.fill.fore_color.rgb, RGBColor(0xFF, 0xFF, 0xFF))
                for shape in slide.shapes:
                    try:
                        if shape.fill.type is not None and shape.fill.fore_color.rgb is not None:
                            c = shape.fill.fore_color.rgb
                            self.assertNotIn(c, forbidden)
                            seen_fills.add(c)
                    except Exception:
                        pass
                    if shape.has_text_frame:
                        for para in shape.text_frame.paragraphs:
                            if para.font.color.type is not None:
                                fc = para.font.color.rgb
                                self.assertNotIn(fc, forbidden)
                                seen_fonts.add(fc)

            self.assertIn(RGBColor(0xF8, 0xFA, 0xFC), seen_fills)
            self.assertIn(RGBColor(0x25, 0x63, 0xEB), seen_fills)
            self.assertIn(RGBColor(0x0F, 0x17, 0x2A), seen_fonts)
            self.assertIn(RGBColor(0x25, 0x63, 0xEB), seen_fonts)

    def _build_spp_shots_fixture(self, shots_dir: Path) -> None:
        doors_dir = shots_dir / "doors"
        for name, color in (
            ("01_beauty_shot.png", (160, 130, 100)),
            ("02_wireframe_shot.png", (180, 180, 180)),
            ("03_uv_layout.png", (25, 32, 46)),
            ("05_painter_inapp.png", (48, 52, 60)),
        ):
            _make_textured_png(doors_dir / name, color)
        for ch, col in (
            ("BaseColor", (150, 120, 90)),
            ("Normal", (128, 128, 255)),
            ("Roughness", (110, 110, 110)),
            ("Metallic", (30, 30, 30)),
            ("Height", (90, 90, 90)),
        ):
            _make_textured_png(doors_dir / "textures" / f"M_MetalDoorShelf_{ch}.png", col)
        (doors_dir / "spp_metadata.json").write_text(
            json.dumps({
                "schema_version": 1,
                "source_kind": "spp_2d_uv",
                "stem": "doors",
                "spp_file": "doors.spp",
                "vertices": 1079,
                "faces": 1376,
                "triangles": 1913,
                "objects": [{"name": "Cube"}, {"name": "SM_MetalDoorShelf_02"}],
                "texture_sets": [{"name": "M_MetalDoorShelf", "layers": ["Folder 1", "Clay Earthenware"]}],
            }),
            encoding="utf-8",
        )

        person_dir = shots_dir / "person"
        for name, color in (
            ("01_beauty_shot.png", (90, 110, 150)),
            ("02_wireframe_shot.png", (170, 170, 175)),
            ("03_uv_layout.png", (25, 32, 46)),
            ("05_painter_inapp.png", (45, 48, 56)),
        ):
            _make_textured_png(person_dir / name, color)
        for tset in ("M_GasMask", "red"):
            for ch in ("BaseColor", "Normal", "Roughness", "Metallic", "AO", "Height"):
                _make_textured_png(person_dir / "textures" / f"{tset}_{ch}.png", (70, 90, 110))

    def test_generate_spp_portfolio_pptx_multi_object_and_multi_texture_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shots_dir = base / "Portfolio_Shots"
            self._build_spp_shots_fixture(shots_dir)
            out_pptx = base / "out" / "Portfolio.pptx"

            res = hub.generate_spp_portfolio_pptx(shots_dir, out_pptx, include_overview=True)
            self.assertTrue(res.is_file())

            prs = Presentation(str(res))
            self.assertEqual(len(prs.slides), 3)  # 1 overview + 2 per-object breakdown slides
            for s in prs.slides:
                self.assertEqual(s.background.fill.fore_color.rgb, RGBColor(0xFF, 0xFF, 0xFF))

            doors_texts = [sh.text for sh in prs.slides[1].shapes if sh.has_text_frame]
            self.assertTrue(any("doors.spp" in t for t in doors_texts))
            self.assertTrue(any("Hero Beauty Render" in t for t in doors_texts))
            self.assertTrue(any("Substance Painter In-App" in t for t in doors_texts))
            self.assertTrue(any("Quad Wireframe Topology" in t for t in doors_texts))
            self.assertTrue(any("2D UV Layout" in t for t in doors_texts))
            self.assertTrue(any("PBR Texture Maps" in t for t in doors_texts))
            self.assertTrue(any("SM_MetalDoorShelf_02" in t for t in doors_texts))
            self.assertIn("Folder 1", prs.slides[1].notes_slide.notes_text_frame.text)

            person_texts = [sh.text for sh in prs.slides[2].shapes if sh.has_text_frame]
            self.assertTrue(any("M_GasMask · BaseColor" in t for t in person_texts))
            self.assertTrue(any("red · BaseColor" in t for t in person_texts))

    def test_cli_action_spp_portfolio_generates_native_pptx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shots_dir = base / "Portfolio_Shots"
            self._build_spp_shots_fixture(shots_dir)
            out_pptx = base / "cli_out" / "CLI_Portfolio.pptx"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "presentation_hub.py"),
                    "--action",
                    "spp-portfolio",
                    "--shots-dir",
                    str(shots_dir),
                    "--out",
                    str(out_pptx),
                    "--no-overview",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout.strip())
            self.assertTrue(payload["ok"])
            self.assertTrue(out_pptx.is_file())
            prs = Presentation(str(out_pptx))
            self.assertEqual(len(prs.slides), 2)

    def test_capture_spp_inapp_shots_skips_valid_existing_png(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shots_dir = base / "Portfolio_Shots"
            spp_path = base / "doors.spp"
            spp_path.write_bytes(b"SPP")
            existing = shots_dir / "doors" / "05_painter_inapp.png"
            _make_textured_png(existing, (60, 70, 80))

            res = hub.capture_spp_inapp_shots([spp_path], shots_dir, refresh=False)
            self.assertEqual(res, [existing])


if __name__ == "__main__":
    unittest.main()
