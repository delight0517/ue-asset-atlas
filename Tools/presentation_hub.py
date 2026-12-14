"""Atlas AI Hub — Low-prompt 3D Presentation (PDF + Editable PPTX) orchestrator.

Strict provenance guarantees (never silently substitutes):
- Page 2 UV Unwrap MUST use real Substance 3D Painter (.spp) 2D UV layout sheets + object/texture-set lists.
- Page 4 Final Scene & Lighting MUST use real Unreal Engine 5 in-engine lit captures (UnrealEditor.exe, never UnrealEditor-Cmd.exe).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

USER_HOME = Path.home()
BLEND2PDF_DIR = Path(os.environ.get("ATLAS_BLEND2PDF_DIR", str(USER_HOME / "appDev" / "blend2pdf")))
BLEND2PDF_PY = BLEND2PDF_DIR / "blend2pdf.py"
DEFAULT_ATLAS_PRESENTATION_DIR = USER_HOME / "Documents" / "Unreal Projects" / "AtlasThirdPerson" / "Presentation"
DEFAULT_ATLAS_UPROJECT = USER_HOME / "Documents" / "Unreal Projects" / "AtlasThirdPerson" / "AtlasThirdPerson.uproject"
DEFAULT_ATLAS_UE_MAP = "/Game/LibraryEscape/Maps/LibraryEscapeMap"
DEFAULT_UNTITLED_BLEND = USER_HOME / "Desktop" / "Untitled.blend"
CODEX_DIR = USER_HOME / "Documents" / "Codex"
ATLAS_PRESENTATIONS_DIR = USER_HOME / "Documents" / "AtlasPresentations"

if BLEND2PDF_DIR.is_dir() and str(BLEND2PDF_DIR) not in sys.path:
    sys.path.insert(0, str(BLEND2PDF_DIR))

from presentation_validator import PresentationValidationError, validate_presentation  # noqa: E402
from spp_uv import extract_spp_uv_bundle, is_painter_live_link_up  # noqa: E402
from ue5_capture import capture_ue5_lit_shots, find_unreal_editor  # noqa: E402

ALLOWED_PREVIEW_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_OPEN_EXTS = {".pdf", ".pptx", ".json", ".html", ".png"}

# Open-Source Standard Light Studio Format (Reveal.js White + Tailwind Slate)
LIGHT_STUDIO_PALETTE: dict[str, str] = {
    "bg": "#FFFFFF",
    "surface": "#F8FAFC",
    "surface_alt": "#F1F5F9",
    "border": "#E2E8F0",
    "text": "#0F172A",
    "muted": "#475569",
    "subtle": "#64748B",
    "accent": "#2563EB",
    "accent_soft": "#EFF6FF",
}

_PBR_CHANNEL_ORDER: tuple[tuple[str, str], ...] = (
    ("basecolor", "BaseColor"),
    ("base_color", "BaseColor"),
    ("diffuse", "BaseColor"),
    ("albedo", "BaseColor"),
    ("normal", "Normal"),
    ("roughness", "Roughness"),
    ("metallic", "Metallic"),
    ("ao", "AO"),
    ("ambientocclusion", "AO"),
    ("height", "Height"),
    ("emissive", "Emissive"),
    ("opacity", "Opacity"),
)


def allowed_presentation_roots() -> list[Path]:
    roots = [
        DEFAULT_ATLAS_PRESENTATION_DIR,
        CODEX_DIR,
        ATLAS_PRESENTATIONS_DIR,
    ]
    return [r.resolve() for r in roots]


def is_allowed_presentation_path(raw_path: str) -> Path | None:
    if not raw_path or not raw_path.strip():
        return None
    try:
        candidate = Path(raw_path).resolve()
    except OSError:
        return None
    for root in allowed_presentation_roots():
        if candidate == root or candidate.is_relative_to(root):
            return candidate
    return None


def _tcp_open(port: int, timeout_s: float = 0.25) -> bool:
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout_s):
            return True
    except OSError:
        return False


def _has_module(mod_name: str) -> bool:
    try:
        return importlib.util.find_spec(mod_name) is not None
    except Exception:
        return False


def _find_preview_images(project_dir: Path) -> list[str]:
    previews_dir = project_dir / "output" / "previews"
    if not previews_dir.is_dir():
        return []
    found = []
    for i in range(1, 9):
        p = previews_dir / f"page_{i}.png"
        if p.is_file():
            found.append(str(p))
    if not found:
        for p in sorted(previews_dir.glob("*.png"))[:8]:
            found.append(str(p))
    return found


def _inspect_project_dir(label: str, project_dir: Path) -> dict[str, Any] | None:
    if not project_dir.is_dir():
        return None
    json_path = project_dir / "presentation.json"
    out_dir = project_dir / "output"
    pdfs = sorted(out_dir.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True) if out_dir.is_dir() else []
    pptxs = sorted(out_dir.glob("*.pptx"), key=lambda p: p.stat().st_mtime, reverse=True) if out_dir.is_dir() else []
    previews = _find_preview_images(project_dir)
    if not (json_path.is_file() or pdfs or pptxs or previews):
        return None
    meta_title = label
    if json_path.is_file():
        try:
            meta = json.loads(json_path.read_text(encoding="utf-8")).get("meta", {})
            if meta.get("title"):
                meta_title = str(meta["title"])
        except Exception:
            pass
    return {
        "label": label,
        "title": meta_title,
        "dir": str(project_dir),
        "json_path": str(json_path) if json_path.is_file() else "",
        "pdf_path": str(pdfs[0]) if pdfs else "",
        "pptx_path": str(pptxs[0]) if pptxs else "",
        "output_dir": str(out_dir if out_dir.is_dir() else project_dir),
        "previews": previews,
    }


def collect_recent_outputs() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    main_item = _inspect_project_dir("AtlasThirdPerson · Library Escape", DEFAULT_ATLAS_PRESENTATION_DIR)
    if main_item:
        items.append(main_item)
    if CODEX_DIR.is_dir():
        for entry in sorted(CODEX_DIR.glob("blend2pdf_*"), key=lambda p: p.stat().st_mtime, reverse=True):
            item = _inspect_project_dir(entry.name.replace("blend2pdf_", ""), entry)
            if item:
                items.append(item)
    if ATLAS_PRESENTATIONS_DIR.is_dir():
        for entry in sorted(ATLAS_PRESENTATIONS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if entry.is_dir():
                item = _inspect_project_dir(entry.name, entry)
                if item:
                    items.append(item)
    return items[:8]


def _ue5_editor_ready() -> bool:
    try:
        return find_unreal_editor().is_file()
    except Exception:
        return False


def get_status() -> dict[str, Any]:
    recent = collect_recent_outputs()
    presets = [
        {
            "id": "library_escape",
            "badge": "1-Click Showcase",
            "title": "Library Escape 4p 풀 패키지 (PDF + PPTX)",
            "desc": "검증된 .spp 2D UV 전개도 + UE5 LibraryEscapeMap 라이팅 샷으로 PDF와 편집용 PPTX를 즉시 생성합니다.",
            "project_dir": str(DEFAULT_ATLAS_PRESENTATION_DIR),
            "blend_path": "",
            "ue_project": str(DEFAULT_ATLAS_UPROJECT) if DEFAULT_ATLAS_UPROJECT.is_file() else "",
            "ue_map": DEFAULT_ATLAS_UE_MAP,
            "skip_render": True,
            "format": "both",
            "available": (DEFAULT_ATLAS_PRESENTATION_DIR / "presentation.json").is_file(),
        },
        {
            "id": "blend_auto",
            "badge": "Zero-Token .blend + .spp + UE5",
            "title": ".blend + .spp + UE5 맵 → 4p PDF + PPTX 자동 생성",
            "desc": "Blender 씬·Substance .spp 2D UV 시트·UE5 인엔진 라이팅 샷을 자동 추출·검증해 PDF와 PPTX를 뽑습니다.",
            "project_dir": "",
            "blend_path": str(DEFAULT_UNTITLED_BLEND) if DEFAULT_UNTITLED_BLEND.is_file() else "",
            "ue_project": str(DEFAULT_ATLAS_UPROJECT) if DEFAULT_ATLAS_UPROJECT.is_file() else "",
            "ue_map": DEFAULT_ATLAS_UE_MAP,
            "skip_render": False,
            "format": "both",
            "available": BLEND2PDF_PY.is_file(),
        },
        {
            "id": "fast_rebuild",
            "badge": "~2s Fast Rebuild",
            "title": "텍스트·제목만 수정 후 고속 재빌드",
            "desc": "3D 재렌더링 없이(--skip-render) 검증 게이트를 통과한 자료로 PDF + PPTX를 몇 초 만에 다시 빌드합니다.",
            "project_dir": str(DEFAULT_ATLAS_PRESENTATION_DIR),
            "blend_path": "",
            "ue_project": "",
            "ue_map": "",
            "skip_render": True,
            "format": "both",
            "available": (DEFAULT_ATLAS_PRESENTATION_DIR / "presentation.json").is_file(),
        },
        {
            "id": "ai_brief",
            "badge": "1-Line Prompt",
            "title": "한 줄 브리프로 발표 카피 자동 정리 + 빌드",
            "desc": "짧은 한 줄 메모만 입력하면 제목·부제·발표 목적 문구를 자동 정리해 검증 후 PDF + PPTX로 만듭니다.",
            "project_dir": str(DEFAULT_ATLAS_PRESENTATION_DIR),
            "blend_path": "",
            "ue_project": "",
            "ue_map": "",
            "skip_render": True,
            "format": "both",
            "available": True,
        },
    ]
    return {
        "ok": True,
        "tools": {
            "blend2pdf": BLEND2PDF_PY.is_file(),
            "blend2pdf_path": str(BLEND2PDF_PY),
            "python_pptx": _has_module("pptx"),
            "playwright": _has_module("playwright"),
            "pymupdf": _has_module("pymupdf") or _has_module("fitz"),
            "spp_live_link_up": is_painter_live_link_up(),
            "ue5_editor_ready": _ue5_editor_ready(),
            "validator_ready": True,
            "pc_router_up": _tcp_open(18880),
            "ollama_up": _tcp_open(11434),
            "light_studio_palette": dict(LIGHT_STUDIO_PALETTE),
            "spp_portfolio_ready": _has_module("pptx"),
            "default_blend_exists": DEFAULT_UNTITLED_BLEND.is_file(),
            "default_blend_path": str(DEFAULT_UNTITLED_BLEND) if DEFAULT_UNTITLED_BLEND.is_file() else "",
            "default_project_dir": str(DEFAULT_ATLAS_PRESENTATION_DIR),
            "default_ue_project": str(DEFAULT_ATLAS_UPROJECT) if DEFAULT_ATLAS_UPROJECT.is_file() else "",
            "default_ue_map": DEFAULT_ATLAS_UE_MAP,
        },
        "presets": presets,
        "recent_outputs": recent,
    }


def _enrich_brief_with_local_ai(prompt: str, base_title: str, base_sub: str) -> tuple[str, str, str]:
    """Turn a 1-line user prompt into crisp title/subtitle via local router or deterministic fallback."""
    clean = prompt.strip()
    if not clean:
        return base_title, base_sub, "deterministic-empty"

    sys_msg = (
        "Convert a short user presentation brief into strict JSON with keys "
        "'title' (max 48 chars) and 'subtitle' (max 80 chars). Return JSON only."
    )
    user_msg = f"Brief: {clean}\nFallback title: {base_title}\nFallback subtitle: {base_sub}"

    if _tcp_open(18880, 0.2):
        try:
            body = json.dumps({
                "model": "auto",
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": 0.2,
                "max_tokens": 180,
            }).encode("utf-8")
            req = urllib.request.Request(
                "http://127.0.0.1:18880/v1/chat/completions",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=4.5) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                txt = raw["choices"][0]["message"]["content"].strip()
                start = txt.find("{")
                end = txt.rfind("}")
                if start >= 0 and end > start:
                    parsed = json.loads(txt[start : end + 1])
                    t = str(parsed.get("title") or "").strip()
                    s = str(parsed.get("subtitle") or "").strip()
                    if t:
                        return t[:64], (s[:96] if s else base_sub), "pc-ai-router"
        except Exception:
            pass

    parts = [p.strip() for p in clean.replace("|", "\n").replace("/", "\n").splitlines() if p.strip()]
    if len(parts) >= 2:
        return parts[0][:64], parts[1][:96], "zero-token-brief"
    if len(clean) <= 36:
        return clean, base_sub, "zero-token-brief"
    return base_title, clean[:96], "zero-token-brief"


def _resolve_img(base_dir: Path, rel_or_abs: str) -> Path | None:
    if not rel_or_abs:
        return None
    p = Path(rel_or_abs)
    if not p.is_absolute():
        p = base_dir / p
    return p if p.is_file() else None


def _add_picture_fit(slide: Any, img_path: Path, left: float, top: float, width: float, height: float) -> None:
    from PIL import Image
    from pptx.util import Inches

    with Image.open(img_path) as im:
        iw, ih = im.size
    if iw <= 0 or ih <= 0:
        return
    box_ratio = width / height
    img_ratio = iw / ih
    if img_ratio >= box_ratio:
        draw_w = width
        draw_h = width / img_ratio
    else:
        draw_h = height
        draw_w = height * img_ratio
    dx = left + (width - draw_w) / 2.0
    dy = top + (height - draw_h) / 2.0
    slide.shapes.add_picture(str(img_path), Inches(dx), Inches(dy), width=Inches(draw_w), height=Inches(draw_h))


def _clear_tf_margins(tf: Any, lr_in: float = 0.02, tb_in: float = 0.0) -> None:
    from pptx.util import Inches

    tf.margin_left = Inches(lr_in)
    tf.margin_right = Inches(lr_in)
    tf.margin_top = Inches(tb_in)
    tf.margin_bottom = Inches(tb_in)


def _join_limited(items: list[str], *, max_items: int = 3, max_chars: int = 44) -> str:
    clean = [str(x).strip() for x in items if str(x).strip()]
    if not clean:
        return ""
    chosen: list[str] = []
    for idx, item in enumerate(clean):
        if idx >= max_items:
            break
        candidate = ", ".join(chosen + [item])
        if chosen and len(candidate) > max_chars:
            break
        chosen.append(item)
    rem = len(clean) - len(chosen)
    out = ", ".join(chosen)
    if rem > 0:
        out += f" (+{rem})"
    return out


def _rgb_hex(hex_str: str) -> Any:
    from pptx.dml.color import RGBColor

    clean = hex_str.strip().lstrip("#")
    return RGBColor(int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))


def _style_card_shape(shape: Any, fill_hex: str, border_hex: str, *, radius: float = 0.025, line_pt: float = 0.75) -> None:
    from pptx.util import Pt

    shape.fill.solid()
    shape.fill.fore_color.rgb = _rgb_hex(fill_hex)
    shape.line.color.rgb = _rgb_hex(border_hex)
    shape.line.width = Pt(line_pt)
    try:
        shape.shadow.inherit = False
    except Exception:
        pass
    try:
        if len(shape.adjustments) > 0:
            shape.adjustments[0] = radius
    except Exception:
        pass


def generate_pptx_from_json(json_path: Path, out_pptx: Path, *, strict_validate: bool = True) -> Path:
    """Generate a 100% native editable 4-slide 16:9 PPTX in Open-Source Light Studio format."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    data = json.loads(json_path.read_text(encoding="utf-8"))
    base_dir = json_path.parent
    if strict_validate:
        validate_presentation(data, base_dir, require_spp_uv=True, require_ue5_lit=True)

    meta = data.get("meta", {})
    p1 = data.get("page1", {})
    p2 = data.get("page2", {})
    p3 = data.get("page3", {})
    p4 = data.get("page4", {})

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    BG = _rgb_hex(LIGHT_STUDIO_PALETTE["bg"])
    PANEL = _rgb_hex(LIGHT_STUDIO_PALETTE["surface"])
    LINE = _rgb_hex(LIGHT_STUDIO_PALETTE["border"])
    ACCENT = _rgb_hex(LIGHT_STUDIO_PALETTE["accent"])
    SUB_ACCENT = _rgb_hex(LIGHT_STUDIO_PALETTE["muted"])
    TEXT = _rgb_hex(LIGHT_STUDIO_PALETTE["text"])
    MUTED = _rgb_hex(LIGHT_STUDIO_PALETTE["subtle"])

    def init_slide(title_text: str, sub_text: str, page_num: int):
        slide = prs.slides.add_slide(blank)
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = BG

        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.4), Inches(0.28), Inches(12.533), Inches(0.72))
        _style_card_shape(bar, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.0)

        accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.4), Inches(0.28), Inches(0.08), Inches(0.72))
        accent.fill.solid()
        accent.fill.fore_color.rgb = ACCENT
        accent.line.fill.background()
        try:
            accent.shadow.inherit = False
        except Exception:
            pass

        tb = slide.shapes.add_textbox(Inches(0.62), Inches(0.34), Inches(7.8), Inches(0.58))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = str(title_text or "3D Presentation")
        p.font.name = "Segoe UI"
        p.font.size = Pt(20)
        p.font.bold = True
        p.font.color.rgb = TEXT

        sb = slide.shapes.add_textbox(Inches(8.45), Inches(0.38), Inches(4.3), Inches(0.5))
        stf = sb.text_frame
        stf.word_wrap = True
        sp = stf.paragraphs[0]
        sp.alignment = PP_ALIGN.RIGHT
        sp.text = str(sub_text or "")
        sp.font.name = "Segoe UI"
        sp.font.size = Pt(11)
        sp.font.bold = True
        sp.font.color.rgb = ACCENT

        ft = slide.shapes.add_textbox(Inches(0.4), Inches(7.12), Inches(12.533), Inches(0.28))
        fp = ft.text_frame.paragraphs[0]
        fp.alignment = PP_ALIGN.RIGHT
        fp.text = f"Slide {page_num} / 4 · {meta.get('author', 'UE Asset Atlas')}"
        fp.font.name = "Segoe UI"
        fp.font.size = Pt(9.5)
        fp.font.color.rgb = MUTED
        return slide

    def add_card(
        slide: Any, x: float, y: float, w: float, h: float, img_rel: str, caption: str = "", subcaption: str = ""
    ) -> None:
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        _style_card_shape(box, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.025)
        cap_h = (0.42 if subcaption else 0.28) if caption else 0.0
        img_p = _resolve_img(base_dir, img_rel)
        if img_p:
            _add_picture_fit(slide, img_p, x + 0.06, y + 0.06, w - 0.12, max(0.2, h - 0.12 - cap_h))
        if caption:
            cy = y + h - cap_h
            cb = slide.shapes.add_textbox(Inches(x + 0.08), Inches(cy), Inches(w - 0.16), Inches(cap_h - 0.02))
            ctf = cb.text_frame
            ctf.word_wrap = True
            cp = ctf.paragraphs[0]
            cp.text = str(caption)
            cp.font.name = "Segoe UI"
            cp.font.size = Pt(9.0 if subcaption else 9.5)
            cp.font.bold = bool(subcaption)
            cp.font.color.rgb = TEXT
            if subcaption:
                sp = ctf.add_paragraph()
                sp.text = str(subcaption)
                sp.font.name = "Segoe UI"
                sp.font.size = Pt(7.5)
                sp.font.color.rgb = ACCENT

    # Slide 1: Concept, Floorplan, Blocking & Asset List
    s1 = init_slide(meta.get("title", "3D Scene Presentation"), meta.get("subtitle", ""), 1)
    add_card(s1, 0.4, 1.15, 4.1, 2.55, p1.get("concept_image", ""), p1.get("concept_caption", "Concept / Overview"))
    add_card(s1, 4.65, 1.15, 4.1, 2.55, p1.get("floorplan_image", ""), p1.get("floorplan_caption", "Floorplan"))
    for idx, b_img in enumerate(p1.get("blocking_images", [])[:4]):
        col = idx % 2
        row = idx // 2
        labels = p1.get("blocking_labels", [])
        lbl = labels[idx] if idx < len(labels) else f"Blocking {idx + 1}"
        add_card(s1, 0.4 + col * 4.25, 3.85 + row * 1.62, 4.1, 1.52, b_img, lbl)

    side = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(8.95), Inches(1.15), Inches(3.98), Inches(5.82))
    _style_card_shape(side, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.025)
    st_tb = s1.shapes.add_textbox(Inches(9.15), Inches(1.3), Inches(3.6), Inches(5.5))
    st_tf = st_tb.text_frame
    st_tf.word_wrap = True
    hd = st_tf.paragraphs[0]
    hd.text = str(p1.get("assets_title", "Assets"))
    hd.font.name = "Segoe UI"
    hd.font.size = Pt(15)
    hd.font.bold = True
    hd.font.color.rgb = ACCENT
    for item in p1.get("asset_list", [])[:16]:
        para = st_tf.add_paragraph()
        para.text = f"• {item}"
        para.font.name = "Segoe UI"
        para.font.size = Pt(10.5)
        para.font.color.rgb = TEXT
        para.space_before = Pt(4)

    # Slide 2: Wireframe & .spp 2D UV Unwrap
    s2 = init_slide(p2.get("title", "Wireframe & UV Unwrap (.spp)"), meta.get("title", ""), 2)
    add_card(
        s2, 0.4, 1.15, 6.15, 2.65, p2.get("uv_sheet_image", ""), p2.get("uv_sheet_caption", "Substance 3D Painter · 2D UV Sheet")
    )
    add_card(
        s2, 6.75, 1.15, 6.18, 2.65, p2.get("wireframe_iso", ""), p2.get("wireframe_iso_caption", "Level Layout Wireframe")
    )
    uv_items = p2.get("uv_props", [])[:12]
    uv_cols = 4 if len(uv_items) <= 8 else 6
    uv_rows = max(1, (len(uv_items) + uv_cols - 1) // uv_cols)
    cell_gap_x = 0.14
    cell_w = (12.533 - (uv_cols - 1) * cell_gap_x) / uv_cols
    cell_h = 3.05 / max(uv_rows, 1) - 0.08
    for idx, item in enumerate(uv_items):
        col = idx % uv_cols
        row = idx // uv_cols
        sub = item.get("objects_summary") or ""
        if not sub:
            objs = item.get("objects") or []
            tsets = item.get("texture_sets") or []
            parts = []
            if objs:
                parts.append("Obj: " + ", ".join(objs[:2]))
            if tsets:
                parts.append("Set: " + ", ".join(tsets[:2]))
            sub = " · ".join(parts)
        add_card(
            s2,
            0.4 + col * (cell_w + cell_gap_x),
            3.95 + row * (cell_h + 0.1),
            cell_w,
            cell_h,
            item.get("image", ""),
            item.get("label", ""),
            subcaption=sub,
        )

    # Slide 3: Textured Assets & PBR Props
    s3 = init_slide(p3.get("title", "Textured Assets & PBR Props"), p3.get("subtitle", ""), 3)
    for idx, item in enumerate(p3.get("props", [])[:12]):
        col = idx % 4
        row = idx // 4
        cap = f"{item.get('label', '')}" + (f" · {item['desc']}" if item.get("desc") else "")
        add_card(
            s3,
            0.4 + col * 3.17,
            1.15 + row * 1.98,
            3.02,
            1.86,
            item.get("image", ""),
            cap,
        )

    # Slide 4: Final Scene & Lighting (Unreal Engine 5)
    s4 = init_slide(p4.get("title", "Final Scene & Lighting"), p4.get("subtitle", ""), 4)
    shot_labels = p4.get("shot_labels", ["UE5 View 01", "UE5 View 02", "UE5 View 03", "UE5 View 04"])
    add_card(s4, 0.4, 1.15, 6.15, 2.88, p4.get("hero_top", ""), shot_labels[0] if len(shot_labels) > 0 else "UE5 View 01")
    add_card(s4, 6.75, 1.15, 6.18, 2.88, p4.get("hero_mid", ""), shot_labels[1] if len(shot_labels) > 1 else "UE5 View 02")
    add_card(s4, 0.4, 4.18, 6.15, 2.82, p4.get("bottom_left", ""), shot_labels[2] if len(shot_labels) > 2 else "UE5 View 03")
    add_card(s4, 6.75, 4.18, 6.18, 2.82, p4.get("bottom_right", ""), shot_labels[3] if len(shot_labels) > 3 else "UE5 View 04")

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return out_pptx


def _painter_live_link_request(payload: dict[str, Any], timeout: float = 180.0) -> dict[str, Any]:
    import socket

    with socket.create_connection(("127.0.0.1", 29876), timeout=timeout) as sock:
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            buf = sock.recv(65536)
            if not buf:
                break
            chunks.append(buf)
            if b"\n" in buf:
                break
    raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
    if not raw:
        raise RuntimeError("Empty response from Substance Painter Live Link (127.0.0.1:29876)")
    return json.loads(raw)


def _find_painter_hwnd_win32() -> int:
    ps = (
        "Get-Process | Where-Object { $_.ProcessName -eq 'Adobe Substance 3D Painter' } "
        "| Select-Object -First 1 -ExpandProperty MainWindowHandle"
    )
    out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], text=True, timeout=10).strip()
    hwnd = int(out) if out else 0
    if hwnd <= 0:
        raise RuntimeError("Adobe Substance 3D Painter main window handle not found.")
    return hwnd


def _capture_hwnd_printwindow(hwnd: int, out_path: Path) -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes
    from PIL import Image, ImageStat

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w < 200 or h < 200:
        raise RuntimeError(f"Substance Painter window rect too small for capture ({w}x{h}).")

    hwnd_dc = user32.GetWindowDC(hwnd)
    mfc_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    save_bm = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
    old_bm = gdi32.SelectObject(mfc_dc, save_bm)
    user32.PrintWindow(hwnd, mfc_dc, 2)  # PW_RENDERFULLCONTENT
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mfc_dc, save_bm, 0, h, buf, ctypes.byref(bmi), 0)
    gdi32.SelectObject(mfc_dc, old_bm)
    gdi32.DeleteObject(save_bm)
    gdi32.DeleteDC(mfc_dc)
    user32.ReleaseDC(hwnd, hwnd_dc)

    im = Image.frombuffer("RGBA", (w, h), bytes(buf), "raw", "BGRA", 0, 1).convert("RGB")
    stat = ImageStat.Stat(im)
    if max(stat.stddev) < 5.0:
        raise RuntimeError(f"Captured blank Painter window screenshot for {out_path.name}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(str(out_path), "PNG")
    return im.size


def capture_spp_inapp_shots(
    spp_files: list[Path],
    shots_dir: Path,
    *,
    refresh: bool = False,
    settle_sec: float = 2.5,
) -> list[Path]:
    """Capture Substance 3D Painter in-app screenshots (05_painter_inapp.png) via Live Link + PrintWindow."""
    from PIL import Image, ImageStat

    pending: list[Path] = []
    captured: list[Path] = []
    for spp in spp_files:
        target_png = shots_dir / spp.stem / "05_painter_inapp.png"
        if not refresh and target_png.is_file():
            try:
                with Image.open(target_png) as im:
                    if im.width >= 200 and max(ImageStat.Stat(im.convert("RGB")).stddev) >= 5.0:
                        captured.append(target_png)
                        continue
            except Exception:
                pass
        pending.append(spp)

    if not pending:
        return captured

    if os.name != "nt":
        raise RuntimeError("Win32 PrintWindow capture requires Windows.")
    if not is_painter_live_link_up():
        raise RuntimeError("Substance 3D Painter Live Link (127.0.0.1:29876) is not reachable.")

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", POINT),
            ("ptMaxPosition", POINT),
            ("rcNormalPosition", RECT),
        ]

    hwnd = _find_painter_hwnd_win32()
    was_min = bool(user32.IsIconic(hwnd))
    if was_min:
        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
        wp.showCmd = 4
        user32.SetWindowPlacement(hwnd, ctypes.byref(wp))
        user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0010 | 0x0002 | 0x0001)
        time.sleep(0.9)

    try:
        cur_ping = _painter_live_link_request({"action": "ping"}, timeout=5.0)
        cur_stem = Path(str(cur_ping.get("spp_path") or "")).stem.lower()
        ordered = sorted(pending, key=lambda p: (0 if p.stem.lower() == cur_stem else 1, p.stem.lower()))
        for spp in ordered:
            stem = spp.stem
            if stem.lower() != cur_stem:
                resp = _painter_live_link_request({"action": "open_spp", "spp_path": str(spp), "timeout": 180.0}, timeout=185.0)
                if not resp.get("ok"):
                    raise RuntimeError(f"Painter open_spp failed for {spp.name}: {resp.get('error')}")
                deadline = time.monotonic() + 60.0
                ready = False
                while time.monotonic() < deadline:
                    ping = _painter_live_link_request({"action": "ping"}, timeout=5.0)
                    if ping.get("ok") and ping.get("open") and Path(str(ping.get("spp_path") or "")).stem.lower() == stem.lower():
                        ready = True
                        break
                    time.sleep(0.5)
                if not ready:
                    raise RuntimeError(f"Timed out waiting for Painter to load {spp.name}")
                time.sleep(settle_sec)
                cur_stem = stem.lower()
            else:
                time.sleep(min(settle_sec, 1.0))

            user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0010 | 0x0002 | 0x0001)
            out_png = shots_dir / stem / "05_painter_inapp.png"
            _capture_hwnd_printwindow(hwnd, out_png)
            captured.append(out_png)
    finally:
        if was_min:
            user32.ShowWindow(hwnd, 7)

    return captured


def _parse_texture_file_info(tex_path: Path) -> tuple[str, str, int]:
    stem = tex_path.stem
    lower = stem.lower()
    for order_idx, (suffix_tok, canonical_ch) in enumerate(_PBR_CHANNEL_ORDER):
        marker = f"_{suffix_tok}"
        if lower.endswith(marker):
            tset = stem[: len(stem) - len(marker)] or "DefaultMaterial"
            return tset, canonical_ch, order_idx
    return "DefaultMaterial", stem, 99


def discover_spp_portfolio_assets(
    shots_dir: Path,
    *,
    spp_dir: Path | None = None,
    metadata_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Collect verified .spp object shot folders (beauty, in-app Painter, wireframe, 2D UV, PBR maps)."""
    shots_dir = Path(shots_dir).resolve()
    if not shots_dir.is_dir():
        raise FileNotFoundError(f"Portfolio shots directory not found: {shots_dir}")

    manifest_entries: dict[str, dict[str, Any]] = {}
    manifest_file = shots_dir / "spp_uv_manifest.json"
    if manifest_file.is_file():
        try:
            mdata = json.loads(manifest_file.read_text(encoding="utf-8"))
            for entry in mdata.get("entries", []):
                if isinstance(entry, dict) and entry.get("stem"):
                    manifest_entries[str(entry["stem"])] = entry
        except Exception:
            pass

    assets: list[dict[str, Any]] = []
    for obj_dir in sorted(shots_dir.iterdir(), key=lambda p: p.name.lower()):
        if not obj_dir.is_dir() or obj_dir.name.startswith("_"):
            continue
        stem = obj_dir.name
        beauty = obj_dir / "01_beauty_shot.png"
        wire = obj_dir / "02_wireframe_shot.png"
        uv = obj_dir / "03_uv_layout.png"
        sheet = obj_dir / "04_texture_uv_sheet.png"
        inapp = obj_dir / "05_painter_inapp.png"
        if not any(p.is_file() for p in (beauty, wire, uv, inapp)):
            continue

        meta: dict[str, Any] = {}
        meta_file = obj_dir / "spp_metadata.json"
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        elif stem in manifest_entries:
            meta = dict(manifest_entries[stem])
        elif metadata_dir:
            cand_meta = Path(metadata_dir) / stem / "spp_metadata.json"
            if cand_meta.is_file():
                try:
                    meta = json.loads(cand_meta.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}

        tex_dir = obj_dir / "textures"
        tex_items: list[dict[str, Any]] = []
        parsed_tsets: list[str] = []
        if tex_dir.is_dir():
            raw_files = [p for p in sorted(tex_dir.iterdir()) if p.is_file() and p.suffix.lower() in ALLOWED_PREVIEW_EXTS]
            parsed: list[tuple[str, int, str, Path]] = []
            for tp in raw_files:
                tset, channel, order_idx = _parse_texture_file_info(tp)
                if tset not in parsed_tsets:
                    parsed_tsets.append(tset)
                parsed.append((tset, order_idx, channel, tp))
            tset_rank = {name: idx for idx, name in enumerate(parsed_tsets)}
            parsed.sort(key=lambda row: (row[1], tset_rank.get(row[0], 99)) if len(parsed_tsets) <= 1 else (tset_rank.get(row[0], 99), row[1]))
            multi_set = len(parsed_tsets) > 1
            for tset, _ord, channel, tp in parsed:
                label = f"{tset} · {channel}" if multi_set else channel
                tex_items.append({"texture_set": tset, "channel": channel, "label": label, "path": tp})

        spp_path = ""
        if spp_dir and (Path(spp_dir) / f"{stem}.spp").is_file():
            spp_path = str((Path(spp_dir) / f"{stem}.spp").resolve())
        elif meta.get("spp_path"):
            spp_path = str(meta["spp_path"])

        tsets = [t.get("name", "") for t in (meta.get("texture_sets") or []) if isinstance(t, dict) and t.get("name")]
        if not tsets:
            tsets = parsed_tsets or ["DefaultMaterial"]
        layers = [
            ly
            for t in (meta.get("texture_sets") or [])
            if isinstance(t, dict)
            for ly in (t.get("layers") or [])
            if ly
        ]
        objs = [o.get("name", "") for o in (meta.get("objects") or []) if isinstance(o, dict) and o.get("name")]

        assets.append({
            "stem": stem,
            "spp_file": meta.get("spp_file") or f"{stem}.spp",
            "spp_path": spp_path,
            "dir": obj_dir,
            "beauty": beauty if beauty.is_file() else None,
            "wireframe": wire if wire.is_file() else None,
            "uv": uv if uv.is_file() else None,
            "sheet": sheet if sheet.is_file() else None,
            "inapp": inapp if inapp.is_file() else None,
            "textures": tex_items,
            "texture_sets": tsets,
            "objects": objs,
            "layers": layers,
            "vertices": int(meta.get("vertices") or 0),
            "faces": int(meta.get("faces") or 0),
            "triangles": int(meta.get("triangles") or 0),
        })

    if not assets:
        raise RuntimeError(f"No valid .spp portfolio shot folders found under: {shots_dir}")
    return assets


def generate_spp_portfolio_pptx(
    shots_dir: Path,
    out_pptx: Path,
    *,
    title: str = "Substance 3D Painter · Asset Portfolio",
    subtitle: str = "Per-Object PBR Render, In-App Painter, Wireframe, 2D UV & Texture Maps",
    author: str = "UE Asset Atlas",
    include_overview: bool = True,
    capture_inapp: bool = False,
    refresh_inapp: bool = False,
    spp_dir: Path | None = None,
    metadata_dir: Path | None = None,
) -> Path:
    """Build a 100% native editable 16:9 PPTX portfolio in Open-Source Light Studio format."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    shots_dir = Path(shots_dir).resolve()
    if capture_inapp or refresh_inapp:
        spp_root = Path(spp_dir).resolve() if spp_dir else (USER_HOME / "Desktop")
        spp_files = sorted(spp_root.glob("*.spp"), key=lambda p: p.stem.lower())
        if spp_files:
            capture_spp_inapp_shots(spp_files, shots_dir, refresh=refresh_inapp)

    assets = discover_spp_portfolio_assets(shots_dir, spp_dir=spp_dir, metadata_dir=metadata_dir)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    BG = _rgb_hex(LIGHT_STUDIO_PALETTE["bg"])
    TEXT = _rgb_hex(LIGHT_STUDIO_PALETTE["text"])
    MUTED = _rgb_hex(LIGHT_STUDIO_PALETTE["muted"])
    SUBTLE = _rgb_hex(LIGHT_STUDIO_PALETTE["subtle"])
    ACCENT = _rgb_hex(LIGHT_STUDIO_PALETTE["accent"])

    show_overview = bool(include_overview and len(assets) > 1)
    overview_chunks = [assets[i : i + 8] for i in range(0, len(assets), 8)] if show_overview else []
    total_slides = len(overview_chunks) + len(assets)

    def _add_slide_chrome(head_title: str, head_sub: str, right_tag: str, right_sub: str, slide_num: int) -> Any:
        slide = prs.slides.add_slide(blank)
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = BG

        hbar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.40), Inches(0.22), Inches(12.533), Inches(0.68))
        _style_card_shape(hbar, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.0)

        accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.40), Inches(0.22), Inches(0.08), Inches(0.68))
        accent.fill.solid()
        accent.fill.fore_color.rgb = ACCENT
        accent.line.fill.background()
        try:
            accent.shadow.inherit = False
        except Exception:
            pass

        tb = slide.shapes.add_textbox(Inches(0.58), Inches(0.25), Inches(7.35), Inches(0.35))
        tf = tb.text_frame
        _clear_tf_margins(tf, 0.02, 0.01)
        tf.word_wrap = False
        p = tf.paragraphs[0]
        p.text = head_title
        p.font.name = "Segoe UI"
        p.font.size = Pt(17)
        p.font.bold = True
        p.font.color.rgb = TEXT

        sb = slide.shapes.add_textbox(Inches(0.58), Inches(0.59), Inches(7.50), Inches(0.26))
        stf = sb.text_frame
        _clear_tf_margins(stf, 0.02, 0.0)
        stf.word_wrap = False
        sp = stf.paragraphs[0]
        sp.text = head_sub
        sp.font.name = "Segoe UI"
        sp.font.size = Pt(9.0)
        sp.font.color.rgb = MUTED

        rtb = slide.shapes.add_textbox(Inches(8.10), Inches(0.26), Inches(4.68), Inches(0.28))
        _clear_tf_margins(rtb.text_frame, 0.02, 0.01)
        rp = rtb.text_frame.paragraphs[0]
        rp.alignment = PP_ALIGN.RIGHT
        rp.text = right_tag
        rp.font.name = "Segoe UI"
        rp.font.size = Pt(9.5)
        rp.font.bold = True
        rp.font.color.rgb = ACCENT

        rsb = slide.shapes.add_textbox(Inches(8.10), Inches(0.58), Inches(4.68), Inches(0.26))
        _clear_tf_margins(rsb.text_frame, 0.02, 0.0)
        rsb.text_frame.word_wrap = False
        rsp = rsb.text_frame.paragraphs[0]
        rsp.alignment = PP_ALIGN.RIGHT
        rsp.text = right_sub
        rsp.font.name = "Segoe UI"
        rsp.font.size = Pt(8.5)
        rsp.font.color.rgb = MUTED

        ft_l = slide.shapes.add_textbox(Inches(0.40), Inches(7.14), Inches(8.0), Inches(0.24))
        flp = ft_l.text_frame.paragraphs[0]
        flp.text = "Reveal.js White · Tailwind Slate Light Studio Format · 100% Native Editable PPTX"
        flp.font.name = "Segoe UI"
        flp.font.size = Pt(8.5)
        flp.font.color.rgb = SUBTLE

        ft_r = slide.shapes.add_textbox(Inches(8.50), Inches(7.14), Inches(4.433), Inches(0.24))
        frp = ft_r.text_frame.paragraphs[0]
        frp.alignment = PP_ALIGN.RIGHT
        frp.text = f"Slide {slide_num} / {total_slides} · {author}"
        frp.font.name = "Segoe UI"
        frp.font.size = Pt(8.5)
        frp.font.color.rgb = SUBTLE
        return slide

    def _add_media_card(
        slide: Any,
        x: float,
        y: float,
        w: float,
        h: float,
        img_path: Path | None,
        label: str,
        tag: str = "",
        placeholder: str = "Image not found",
    ) -> None:
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        _style_card_shape(box, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.02)

        cap_h = 0.28
        img_top = y + 0.06
        img_h = max(0.3, h - cap_h - 0.12)
        if img_path and img_path.is_file():
            _add_picture_fit(slide, img_path, x + 0.06, img_top, w - 0.12, img_h)
        else:
            ph = slide.shapes.add_textbox(Inches(x + 0.15), Inches(y + h * 0.40), Inches(w - 0.30), Inches(0.45))
            ptf = ph.text_frame
            ptf.word_wrap = True
            pp = ptf.paragraphs[0]
            pp.alignment = PP_ALIGN.CENTER
            pp.text = placeholder
            pp.font.name = "Segoe UI"
            pp.font.size = Pt(9.0)
            pp.font.color.rgb = SUBTLE

        cap_y = y + h - cap_h - 0.02
        lbl_w = (w - 0.18) * (0.66 if tag else 1.0)
        lb = slide.shapes.add_textbox(Inches(x + 0.09), Inches(cap_y), Inches(lbl_w), Inches(cap_h))
        _clear_tf_margins(lb.text_frame, 0.01, 0.02)
        lp = lb.text_frame.paragraphs[0]
        lp.text = label
        lp.font.name = "Segoe UI"
        lp.font.size = Pt(9.5)
        lp.font.bold = True
        lp.font.color.rgb = TEXT

        if tag:
            tb = slide.shapes.add_textbox(Inches(x + 0.09 + lbl_w), Inches(cap_y + 0.01), Inches((w - 0.18) - lbl_w), Inches(cap_h))
            _clear_tf_margins(tb.text_frame, 0.01, 0.02)
            tp = tb.text_frame.paragraphs[0]
            tp.alignment = PP_ALIGN.RIGHT
            tp.text = tag
            tp.font.name = "Segoe UI"
            tp.font.size = Pt(8.5)
            tp.font.bold = True
            tp.font.color.rgb = ACCENT

    slide_cursor = 0

    # Overview index slides (4x2 grid)
    for chunk_idx, chunk in enumerate(overview_chunks):
        slide_cursor += 1
        slide = _add_slide_chrome(
            title,
            subtitle,
            f"Asset Index · {len(assets)} .spp Projects",
            f"Page {chunk_idx + 1} / {len(overview_chunks)}",
            slide_cursor,
        )
        gap_x, gap_y = 0.18, 0.18
        card_w = (12.533 - 3 * gap_x) / 4.0
        card_h = (5.92 - gap_y) / 2.0
        for idx, asset in enumerate(chunk):
            col = idx % 4
            row = idx // 4
            cx = 0.40 + col * (card_w + gap_x)
            cy = 1.06 + row * (card_h + gap_y)
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx), Inches(cy), Inches(card_w), Inches(card_h))
            _style_card_shape(card, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.02)

            if asset["beauty"] and asset["beauty"].is_file():
                _add_picture_fit(slide, asset["beauty"], cx + 0.08, cy + 0.08, card_w - 0.16, 1.66)

            global_idx = chunk_idx * 8 + idx + 1
            t_box = slide.shapes.add_textbox(Inches(cx + 0.10), Inches(cy + 1.80), Inches(card_w - 0.20), Inches(0.28))
            tp = t_box.text_frame.paragraphs[0]
            tp.text = f"{global_idx:02d} · {asset['spp_file']}"
            tp.font.name = "Segoe UI"
            tp.font.size = Pt(11.0)
            tp.font.bold = True
            tp.font.color.rgb = TEXT

            stats_bits = []
            if asset["vertices"]:
                stats_bits.append(f"{asset['vertices']:,}V")
            if asset["faces"]:
                stats_bits.append(f"{asset['faces']:,}F")
            stats_bits.append(f"{len(asset['textures'])} PBR Maps")
            if asset["inapp"]:
                stats_bits.append("In-App")
            s_box = slide.shapes.add_textbox(Inches(cx + 0.10), Inches(cy + 2.09), Inches(card_w - 0.20), Inches(0.24))
            sp = s_box.text_frame.paragraphs[0]
            sp.text = " · ".join(stats_bits)
            sp.font.name = "Segoe UI"
            sp.font.size = Pt(8.5)
            sp.font.bold = True
            sp.font.color.rgb = ACCENT

            tsets_txt = ", ".join(asset["texture_sets"][:2])
            if len(asset["texture_sets"]) > 2:
                tsets_txt += f" +{len(asset['texture_sets']) - 2}"
            objs_txt = ", ".join(asset["objects"][:2])
            if len(asset["objects"]) > 2:
                objs_txt += f" +{len(asset['objects']) - 2}"
            meta_line = f"Set: {tsets_txt}" + (f" · Mesh: {objs_txt}" if objs_txt else "")
            m_box = slide.shapes.add_textbox(Inches(cx + 0.10), Inches(cy + 2.34), Inches(card_w - 0.20), Inches(0.42))
            mtf = m_box.text_frame
            mtf.word_wrap = True
            mp = mtf.paragraphs[0]
            mp.text = meta_line
            mp.font.name = "Segoe UI"
            mp.font.size = Pt(8.0)
            mp.font.color.rgb = MUTED

        notes_lines = [f"Asset Portfolio Overview ({len(assets)} .spp files):"]
        for i, a in enumerate(chunk, start=chunk_idx * 8 + 1):
            notes_lines.append(f"{i:02d}. {a['spp_file']} | Sets: {', '.join(a['texture_sets'])} | Maps: {len(a['textures'])}")
        slide.notes_slide.notes_text_frame.text = "\n".join(notes_lines)

    # Per-Object Breakdown Slides
    for obj_idx, asset in enumerate(assets, start=1):
        slide_cursor += 1
        tsets_str = ", ".join(asset["texture_sets"][:3])
        if len(asset["texture_sets"]) > 3:
            tsets_str += f" (+{len(asset['texture_sets']) - 3})"

        sub_parts = []
        if asset["vertices"] or asset["faces"]:
            sub_parts.append(f"Verts {asset['vertices']:,} · Faces {asset['faces']:,} · Tris {asset['triangles']:,}")
        sub_parts.append(f"Texture Sets: {tsets_str}")
        sub_parts.append(f"{len(asset['textures'])} PBR Maps")

        objs_shown = _join_limited(asset["objects"], max_items=3, max_chars=44)
        right_sub = f"Meshes: {objs_shown}" if objs_shown else f"Source: {asset['spp_file']}"

        slide = _add_slide_chrome(
            f"{obj_idx:02d} · {asset['spp_file']}",
            " · ".join(sub_parts),
            f"Asset {obj_idx:02d} / {len(assets):02d} · Substance 3D Painter",
            right_sub,
            slide_cursor,
        )

        # LEFT COLUMN (x=0.40, w=6.42 -> exact 16:9 proportions): Hero Beauty + In-App + Wireframe
        _add_media_card(
            slide,
            0.40,
            1.02,
            6.42,
            3.84,
            asset["beauty"],
            "Hero Beauty Render (Studio PBR)",
            tag="1920×1080",
            placeholder="01_beauty_shot.png missing",
        )
        _add_media_card(
            slide,
            0.40,
            4.98,
            3.14,
            2.08,
            asset["inapp"],
            "Substance Painter In-App",
            tag="3D/2D/Layers",
            placeholder="05_painter_inapp.png (run --capture-inapp)",
        )
        _add_media_card(
            slide,
            3.68,
            4.98,
            3.14,
            2.08,
            asset["wireframe"],
            "Quad Wireframe Topology",
            tag="Clay + Wire",
            placeholder="02_wireframe_shot.png missing",
        )

        # RIGHT COLUMN TOP (x=7.04, w=5.89): 2D UV Layout (left) + Asset/Layer Spec Card (right)
        _add_media_card(
            slide,
            7.04,
            1.02,
            3.04,
            2.94,
            asset["uv"],
            "2D UV Layout (0–1 Unwrap)",
            placeholder="03_uv_layout.png missing",
        )

        spec_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(10.20), Inches(1.02), Inches(2.73), Inches(2.94))
        _style_card_shape(spec_box, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.02)
        spec_tb = slide.shapes.add_textbox(Inches(10.31), Inches(1.10), Inches(2.51), Inches(2.78))
        stf = spec_tb.text_frame
        _clear_tf_margins(stf, 0.02, 0.01)
        stf.word_wrap = True
        sp0 = stf.paragraphs[0]
        sp0.text = "Asset & Layer Spec"
        sp0.font.name = "Segoe UI"
        sp0.font.size = Pt(10.0)
        sp0.font.bold = True
        sp0.font.color.rgb = ACCENT

        def _add_spec_row(heading: str, value: str) -> None:
            hp = stf.add_paragraph()
            hp.text = heading
            hp.font.name = "Segoe UI"
            hp.font.size = Pt(8.0)
            hp.font.bold = True
            hp.font.color.rgb = TEXT
            hp.space_before = Pt(4)
            vp = stf.add_paragraph()
            vp.text = value
            vp.font.name = "Segoe UI"
            vp.font.size = Pt(7.8)
            vp.font.color.rgb = MUTED

        mesh_str = ", ".join(asset["objects"][:3]) + (f" (+{len(asset['objects']) - 3})" if len(asset["objects"]) > 3 else "")
        _add_spec_row("Mesh Objects", mesh_str or asset["stem"])
        if asset["vertices"] or asset["faces"]:
            _add_spec_row("Topology", f"{asset['vertices']:,} verts / {asset['faces']:,} faces / {asset['triangles']:,} tris")
        _add_spec_row("Texture Sets", tsets_str)
        layers_str = ", ".join(asset["layers"][:4]) + (f" (+{len(asset['layers']) - 4})" if len(asset["layers"]) > 4 else "")
        if layers_str:
            _add_spec_row("Painter Layers", layers_str)

        # RIGHT COLUMN BOTTOM (x=7.04, y=4.08, w=5.89, h=2.98): PBR Texture Maps Grid
        pbr_panel = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(7.04), Inches(4.08), Inches(5.89), Inches(2.98))
        _style_card_shape(pbr_panel, LIGHT_STUDIO_PALETTE["surface"], LIGHT_STUDIO_PALETTE["border"], radius=0.02)

        pbr_hd = slide.shapes.add_textbox(Inches(7.16), Inches(4.13), Inches(3.20), Inches(0.24))
        _clear_tf_margins(pbr_hd.text_frame, 0.01, 0.0)
        ph_p = pbr_hd.text_frame.paragraphs[0]
        ph_p.text = "PBR Texture Maps"
        ph_p.font.name = "Segoe UI"
        ph_p.font.size = Pt(9.5)
        ph_p.font.bold = True
        ph_p.font.color.rgb = TEXT

        pbr_cnt = slide.shapes.add_textbox(Inches(10.50), Inches(4.14), Inches(2.31), Inches(0.24))
        _clear_tf_margins(pbr_cnt.text_frame, 0.01, 0.0)
        pc_p = pbr_cnt.text_frame.paragraphs[0]
        pc_p.alignment = PP_ALIGN.RIGHT
        pc_p.text = f"{len(asset['textures'])} Maps · {len(asset['texture_sets'])} Set(s)"
        pc_p.font.name = "Segoe UI"
        pc_p.font.size = Pt(8.5)
        pc_p.font.bold = True
        pc_p.font.color.rgb = ACCENT

        shown_tex = asset["textures"][:12]
        n_tex = len(shown_tex)
        if n_tex <= 3:
            t_cols, t_rows = max(1, n_tex), 1
        elif n_tex <= 6:
            t_cols, t_rows = 3, 2
        elif n_tex <= 8:
            t_cols, t_rows = 4, 2
        else:
            t_cols, t_rows = 4, 3

        grid_x, grid_y, grid_w, grid_h = 7.14, 4.40, 5.69, 2.58
        t_gap_x = 0.08 if t_cols >= 4 else 0.12
        t_gap_y = 0.07 if t_rows >= 3 else 0.10
        cell_w = (grid_w - (t_cols - 1) * t_gap_x) / t_cols
        cell_h = (grid_h - (t_rows - 1) * t_gap_y) / t_rows
        lbl_h = 0.18 if t_rows >= 3 else 0.22

        for tidx, titem in enumerate(shown_tex):
            tc = tidx % t_cols
            tr = tidx // t_cols
            tx = grid_x + tc * (cell_w + t_gap_x)
            ty = grid_y + tr * (cell_h + t_gap_y)

            tile = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(tx), Inches(ty), Inches(cell_w), Inches(cell_h))
            _style_card_shape(tile, LIGHT_STUDIO_PALETTE["bg"], LIGHT_STUDIO_PALETTE["border"], radius=0.02, line_pt=0.5)

            _add_picture_fit(slide, titem["path"], tx + 0.04, ty + 0.04, cell_w - 0.08, max(0.2, cell_h - lbl_h - 0.06))

            tlb = slide.shapes.add_textbox(Inches(tx + 0.02), Inches(ty + cell_h - lbl_h - 0.02), Inches(cell_w - 0.04), Inches(lbl_h))
            _clear_tf_margins(tlb.text_frame, 0.01, 0.0)
            tlb.text_frame.word_wrap = False
            tlp = tlb.text_frame.paragraphs[0]
            tlp.alignment = PP_ALIGN.CENTER
            tlp.text = titem["label"]
            tlp.font.name = "Segoe UI"
            if t_rows >= 3:
                tlp.font.size = Pt(6.3 if len(titem["label"]) > 15 else 6.8)
            else:
                tlp.font.size = Pt(7.8)
            tlp.font.bold = True
            tlp.font.color.rgb = TEXT

        notes = [
            f"Asset: {asset['spp_file']}",
            f"Source .spp: {asset['spp_path'] or asset['spp_file']}",
            f"Topology: {asset['vertices']} verts, {asset['faces']} faces, {asset['triangles']} tris",
            f"Objects: {', '.join(asset['objects']) or asset['stem']}",
            f"Texture Sets: {', '.join(asset['texture_sets'])}",
            f"Painter Layers: {', '.join(asset['layers'])}",
            "PBR Textures: " + ", ".join(t["path"].name for t in asset["textures"]),
        ]
        slide.notes_slide.notes_text_frame.text = "\n".join(notes)

    out_pptx = Path(out_pptx).resolve()
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return out_pptx


def _apply_json_overrides(
    json_path: Path,
    title: str = "",
    subtitle: str = "",
    dimensions_label: str = "",
    prompt: str = "",
) -> tuple[dict[str, Any], str]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    meta = data.setdefault("meta", {})
    brief_source = "direct"

    if prompt.strip():
        ai_title, ai_sub, brief_source = _enrich_brief_with_local_ai(
            prompt,
            str(meta.get("title") or "3D Presentation"),
            str(meta.get("subtitle") or "3D Environment & Asset Portfolio"),
        )
        if not title.strip():
            title = ai_title
        if not subtitle.strip():
            subtitle = ai_sub

    if title.strip():
        meta["title"] = title.strip()
    if subtitle.strip():
        meta["subtitle"] = subtitle.strip()
    if dimensions_label.strip():
        meta["dimensions_label"] = dimensions_label.strip()

    json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data, brief_source


def _parse_spp_files_arg(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        parts = [p.strip() for p in raw.replace(",", "\n").splitlines() if p.strip()]
        return parts
    return []


def run_generate(req: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    preset = str(req.get("preset") or "library_escape").strip()
    fmt = str(req.get("format") or "both").strip().lower()
    if fmt not in {"both", "pdf", "pptx"}:
        fmt = "both"

    blend_raw = str(req.get("blend_path") or "").strip()
    project_raw = str(req.get("project_dir") or "").strip()
    title = str(req.get("title") or "").strip()
    subtitle = str(req.get("subtitle") or "").strip()
    dimensions_label = str(req.get("dimensions_label") or "").strip()
    prompt = str(req.get("prompt") or "").strip()
    concept_img = str(req.get("concept_image") or "").strip()
    floorplan_img = str(req.get("floorplan_image") or "").strip()
    uv_sheet_img = str(req.get("uv_sheet_image") or "").strip()
    spp_files = _parse_spp_files_arg(req.get("spp_files"))
    spp_dir = str(req.get("spp_dir") or "").strip()
    spp_shots_dir = str(req.get("spp_shots_dir") or "").strip()
    ue_project = str(req.get("ue_project") or "").strip()
    ue_map = str(req.get("ue_map") or "").strip()
    ue_lit_dir = str(req.get("ue_lit_dir") or "").strip()
    refresh_spp = bool(req.get("refresh_spp", False))
    refresh_ue5 = bool(req.get("refresh_ue5", False))
    skip_render = bool(req.get("skip_render", False))

    cli_parts: list[str] = []
    project_dir: Path | None = None
    json_path: Path | None = None
    pdf_path: Path | None = None
    pptx_path: Path | None = None
    brief_source = "direct"

    # Case A0: Per-object .spp portfolio PPTX in Open-Source Light Studio format
    if preset == "spp_portfolio":
        shots_dir_path = Path(spp_shots_dir).expanduser().resolve() if spp_shots_dir else (USER_HOME / "Desktop" / "Portfolio_Shots")
        out_raw = str(req.get("out") or "").strip()
        if out_raw:
            cand_out = is_allowed_presentation_path(out_raw)
            if cand_out is None:
                return {"ok": False, "message": f"허용되지 않은 출력 경로입니다: {out_raw}"}
            out_pptx = cand_out
        else:
            out_pptx = CODEX_DIR / "Substance_Painter_Portfolio" / "Substance_Painter_Portfolio.pptx"
        try:
            built_pptx = generate_spp_portfolio_pptx(
                shots_dir_path,
                out_pptx,
                title=title or "Substance 3D Painter · Asset Portfolio",
                subtitle=subtitle or "Per-Object PBR Render, In-App Painter, Wireframe, 2D UV & Texture Maps",
                author=str(req.get("author") or "UE Asset Atlas").strip() or "UE Asset Atlas",
                include_overview=bool(req.get("include_overview", True)),
                capture_inapp=bool(req.get("capture_inapp", False)),
                refresh_inapp=bool(req.get("refresh_inapp", False)),
                spp_dir=Path(spp_dir).expanduser().resolve() if spp_dir else None,
                metadata_dir=Path(str(req.get("metadata_dir"))).expanduser().resolve() if req.get("metadata_dir") else None,
            )
        except Exception as exc:
            return {"ok": False, "message": f"spp-portfolio PPTX 생성 오류: {exc}"}
        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "ok": True,
            "preset": preset,
            "format": "pptx",
            "elapsed_sec": elapsed,
            "output_dir": str(built_pptx.parent),
            "pptx_path": str(built_pptx),
            "cli_equivalent": f'python "{Path(__file__).resolve()}" --action spp-portfolio --shots-dir "{shots_dir_path}" --out "{built_pptx}"',
            "message": f"spp-portfolio Light Studio PPTX 생성 완료 ({elapsed}s)",
        }

    # Case A: .blend input via blend2pdf CLI (with strict .spp UV + UE5 lit enforcement)
    if blend_raw or preset == "blend_auto":
        blend_path = Path(blend_raw) if blend_raw else DEFAULT_UNTITLED_BLEND
        if not blend_path.is_file():
            return {"ok": False, "message": f".blend 파일을 찾을 수 없습니다: {blend_path}"}
        if not BLEND2PDF_PY.is_file():
            return {"ok": False, "message": f"blend2pdf CLI를 찾을 수 없습니다: {BLEND2PDF_PY}"}

        if project_raw:
            cand = is_allowed_presentation_path(project_raw)
            if cand is None:
                return {"ok": False, "message": f"허용되지 않은 출력 폴더입니다: {project_raw}"}
            project_dir = cand
        else:
            codex_candidate = CODEX_DIR / f"blend2pdf_{blend_path.stem}"
            project_dir = codex_candidate if codex_candidate.exists() else (ATLAS_PRESENTATIONS_DIR / blend_path.stem)
        project_dir.mkdir(parents=True, exist_ok=True)

        if prompt and (not title or not subtitle):
            ai_t, ai_s, brief_source = _enrich_brief_with_local_ai(
                prompt,
                title or f"{blend_path.stem} — 3D Presentation",
                subtitle or "Automated 3D Asset & Scene Portfolio",
            )
            if not title:
                title = ai_t
            if not subtitle:
                subtitle = ai_s

        cmd = [sys.executable, str(BLEND2PDF_PY), str(blend_path), "--work-dir", str(project_dir)]
        if title:
            cmd.extend(["--title", title])
        if subtitle:
            cmd.extend(["--subtitle", subtitle])
        if concept_img:
            cmd.extend(["--concept", concept_img])
        if floorplan_img:
            cmd.extend(["--floorplan", floorplan_img])
        if uv_sheet_img:
            cmd.extend(["--uv-sheet", uv_sheet_img])
        if spp_files:
            cmd.append("--spp")
            cmd.extend(spp_files)
        if spp_dir:
            cmd.extend(["--spp-dir", spp_dir])
        if spp_shots_dir:
            cmd.extend(["--spp-shots-dir", spp_shots_dir])
        if refresh_spp:
            cmd.append("--refresh-spp")
        if ue_project:
            cmd.extend(["--ue-project", ue_project])
        if ue_map:
            cmd.extend(["--ue-map", ue_map])
        if ue_lit_dir:
            cmd.extend(["--ue-lit-dir", ue_lit_dir])
        if refresh_ue5:
            cmd.append("--refresh-ue5")
        if skip_render:
            cmd.append("--skip-render")

        cli_parts.append(subprocess.list2cmdline(cmd))
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=420)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()[:800]
            return {"ok": False, "message": f"blend2pdf 검증/실행 오류: {err}", "cli_equivalent": " && ".join(cli_parts)}

        json_path = project_dir / "presentation.json"
        if json_path.is_file():
            data = json.loads(json_path.read_text(encoding="utf-8"))
            if dimensions_label:
                data.setdefault("meta", {})["dimensions_label"] = dimensions_label
                json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            rel_pdf = data.get("meta", {}).get("output_pdf") or f"output/{blend_path.stem}_Presentation.pdf"
            cand_pdf = project_dir / rel_pdf
            if cand_pdf.is_file():
                pdf_path = cand_pdf

    # Case B: Existing Presentation folder (e.g. AtlasThirdPerson/Presentation)
    else:
        target_dir = Path(project_raw) if project_raw else DEFAULT_ATLAS_PRESENTATION_DIR
        allowed_dir = is_allowed_presentation_path(str(target_dir))
        if allowed_dir is None or not allowed_dir.is_dir():
            return {"ok": False, "message": f"Presentation 폴더를 찾을 수 없습니다: {target_dir}"}
        project_dir = allowed_dir
        json_path = project_dir / "presentation.json"
        if not json_path.is_file():
            return {"ok": False, "message": f"presentation.json이 없습니다: {json_path}"}

        data, brief_source = _apply_json_overrides(
            json_path,
            title=title,
            subtitle=subtitle,
            dimensions_label=dimensions_label,
            prompt=prompt,
        )

        # Optional live extraction/refresh when user supplies .spp or UE5 map
        if not skip_render and (spp_files or spp_dir or refresh_spp):
            try:
                spp_target = Path(spp_shots_dir) if spp_shots_dir else (project_dir / "assets" / "spp_shots")
                spp_res = extract_spp_uv_bundle(
                    spp_files=spp_files or None,
                    spp_dir=spp_dir or None,
                    spp_shots_dir=spp_target,
                    work_dir=project_dir,
                    refresh=refresh_spp,
                )
                p2 = data.setdefault("page2", {})
                p2["uv_sheet_image"] = spp_res["master_sheet"]
                p2["uv_sheet_caption"] = f"Substance 3D Painter (.spp) · {len(spp_res['uv_props'])} 2D UV Layouts"
                p2["spp_manifest"] = spp_res["manifest_path"]
                p2["uv_props"] = spp_res["uv_props"]
                json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                return {"ok": False, "message": f".spp 2D UV 추출 실패: {exc}"}

        if not skip_render and ue_project and ue_map:
            try:
                lit_out = Path(ue_lit_dir) if ue_lit_dir else (project_dir / "assets" / "ue5_lit")
                ue_res = capture_ue5_lit_shots(Path(ue_project), ue_map, lit_out)
                shots = ue_res["shots"]
                p4 = data.setdefault("page4", {})
                p4["subtitle"] = f"{ue_map.split('/')[-1]} · Unreal Engine 5 In-Engine Lit"
                p4["lit_source"] = "unreal_engine_5"
                p4["lit_manifest"] = "assets/ue5_lit/ue5_capture_manifest.json"
                p4["hero_top"] = f"assets/ue5_lit/{shots[0]['file']}"
                p4["hero_mid"] = f"assets/ue5_lit/{shots[1]['file']}"
                p4["bottom_left"] = f"assets/ue5_lit/{shots[2]['file']}"
                p4["bottom_right"] = f"assets/ue5_lit/{shots[3]['file']}"
                p4["shot_labels"] = [s.get("label", f"UE5 View {i+1}") for i, s in enumerate(shots[:4])]
                json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                return {"ok": False, "message": f"UE5 라이팅 캡처 실패: {exc}"}

        # Strict validation BEFORE building PDF/PPTX — never silently substitute!
        try:
            validation = validate_presentation(data, project_dir, require_spp_uv=True, require_ue5_lit=True)
        except PresentationValidationError as exc:
            return {"ok": False, "message": str(exc)}

        if fmt in {"pdf", "both"}:
            local_build_pdf = project_dir / "build_pdf.py"
            if local_build_pdf.is_file():
                cmd = [sys.executable, str(local_build_pdf)]
            elif (BLEND2PDF_DIR / "pdf_builder.py").is_file():
                cmd = [sys.executable, str(BLEND2PDF_DIR / "pdf_builder.py"), "--config", str(json_path)]
            else:
                return {"ok": False, "message": "build_pdf.py 또는 pdf_builder.py를 찾을 수 없습니다."}
            cli_parts.append(subprocess.list2cmdline(cmd))
            proc = subprocess.run(cmd, cwd=str(project_dir), capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip()[:800]
                return {"ok": False, "message": f"PDF 빌드 오류: {err}", "cli_equivalent": " && ".join(cli_parts)}

        rel_pdf = data.get("meta", {}).get("output_pdf") or "output/Presentation.pdf"
        cand_pdf = project_dir / rel_pdf
        if cand_pdf.is_file():
            pdf_path = cand_pdf

    # Build editable PPTX if requested
    if fmt in {"pptx", "both"} and project_dir and json_path and json_path.is_file():
        local_build_pptx = project_dir / "build_pptx.py"
        if local_build_pptx.is_file():
            cmd = [sys.executable, str(local_build_pptx)]
            cli_parts.append(subprocess.list2cmdline(cmd))
            proc = subprocess.run(cmd, cwd=str(project_dir), capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip()[:800]
                return {"ok": False, "message": f"PPTX 빌드 오류: {err}", "cli_equivalent": " && ".join(cli_parts)}
            pptxs = sorted((project_dir / "output").glob("*.pptx"), key=lambda p: p.stat().st_mtime, reverse=True)
            if pptxs:
                pptx_path = pptxs[0]
        else:
            if not _has_module("pptx"):
                return {"ok": False, "message": "python-pptx 패키지가 설치되어 있지 않습니다."}
            stem = pdf_path.stem if pdf_path else f"{project_dir.name}_Presentation"
            out_pptx = project_dir / "output" / f"{stem}.pptx"
            try:
                pptx_path = generate_pptx_from_json(json_path, out_pptx, strict_validate=True)
            except PresentationValidationError as exc:
                return {"ok": False, "message": str(exc)}
            cli_parts.append(f'python "{Path(__file__).resolve()}" --action pptx-only --json "{json_path}"')

    elapsed = round(time.perf_counter() - t0, 2)
    previews = _find_preview_images(project_dir) if project_dir else []
    built_kinds = []
    if pdf_path and pdf_path.is_file():
        built_kinds.append("PDF")
    if pptx_path and pptx_path.is_file():
        built_kinds.append("PPTX")

    return {
        "ok": True,
        "preset": preset,
        "format": fmt,
        "brief_source": brief_source,
        "elapsed_sec": elapsed,
        "project_dir": str(project_dir) if project_dir else "",
        "output_dir": str(project_dir / "output") if project_dir else "",
        "json_path": str(json_path) if json_path else "",
        "pdf_path": str(pdf_path) if pdf_path and pdf_path.is_file() else "",
        "pptx_path": str(pptx_path) if pptx_path and pptx_path.is_file() else "",
        "previews": previews,
        "cli_equivalent": " && ".join(cli_parts),
        "message": f"{' + '.join(built_kinds) or '발표자료'} 생성 완료 ({elapsed}s · {brief_source} · .spp/UE5 검증 통과)",
    }


def open_target(raw_target: str) -> dict[str, Any]:
    cand = is_allowed_presentation_path(raw_target)
    if cand is None or not cand.exists():
        return {"ok": False, "message": "허용된 발표자료 경로를 찾을 수 없습니다."}
    if cand.is_file() and cand.suffix.lower() not in ALLOWED_OPEN_EXTS:
        return {"ok": False, "message": f"허용되지 않은 파일 형식입니다: {cand.suffix}"}
    if os.name == "nt":
        if cand.is_dir():
            subprocess.Popen(["explorer.exe", str(cand)])
        else:
            os.startfile(str(cand))  # type: ignore[attr-defined]
    return {"ok": True, "opened": str(cand)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", required=True, choices=["status", "generate", "open", "pptx-only", "validate", "spp-portfolio"])
    parser.add_argument("--request-file", default="")
    parser.add_argument("--target", default="")
    parser.add_argument("--json", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--shots-dir", default="")
    parser.add_argument("--spp-dir", default="")
    parser.add_argument("--metadata-dir", default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--author", default="")
    parser.add_argument("--capture-inapp", action="store_true")
    parser.add_argument("--refresh-inapp", action="store_true")
    parser.add_argument("--no-overview", action="store_true")
    args = parser.parse_args()

    if args.action == "status":
        print(json.dumps(get_status(), ensure_ascii=False))
        return

    if args.action == "open":
        print(json.dumps(open_target(args.target), ensure_ascii=False))
        return

    if args.action == "validate":
        jp = Path(args.json)
        if not jp.is_file():
            print(json.dumps({"ok": False, "message": f"JSON not found: {jp}"}, ensure_ascii=False))
            sys.exit(1)
        data = json.loads(jp.read_text(encoding="utf-8"))
        try:
            res = validate_presentation(data, jp.parent, require_spp_uv=True, require_ue5_lit=True)
            print(json.dumps(res, ensure_ascii=False))
        except PresentationValidationError as exc:
            print(json.dumps({"ok": False, "message": str(exc), "errors": exc.errors}, ensure_ascii=False))
            sys.exit(2)
        return

    if args.action == "pptx-only":
        jp = Path(args.json)
        if not jp.is_file():
            print(json.dumps({"ok": False, "message": f"JSON not found: {jp}"}, ensure_ascii=False))
            sys.exit(1)
        out_p = Path(args.out) if args.out else (jp.parent / "output" / f"{jp.parent.name}_Presentation.pptx")
        try:
            res = generate_pptx_from_json(jp, out_p, strict_validate=True)
        except PresentationValidationError as exc:
            print(json.dumps({"ok": False, "message": str(exc), "errors": exc.errors}, ensure_ascii=False))
            sys.exit(2)
        print(json.dumps({"ok": True, "pptx_path": str(res)}, ensure_ascii=False))
        return

    if args.action == "spp-portfolio":
        shots_dir_p = Path(args.shots_dir).expanduser() if args.shots_dir else (USER_HOME / "Desktop" / "Portfolio_Shots")
        out_p = Path(args.out).expanduser() if args.out else (CODEX_DIR / "Substance_Painter_Portfolio" / "Substance_Painter_Portfolio.pptx")
        try:
            res = generate_spp_portfolio_pptx(
                shots_dir_p,
                out_p,
                title=args.title or "Substance 3D Painter · Asset Portfolio",
                subtitle=args.subtitle or "Per-Object PBR Render, In-App Painter, Wireframe, 2D UV & Texture Maps",
                author=args.author or "UE Asset Atlas",
                include_overview=not args.no_overview,
                capture_inapp=args.capture_inapp,
                refresh_inapp=args.refresh_inapp,
                spp_dir=Path(args.spp_dir).expanduser() if args.spp_dir else None,
                metadata_dir=Path(args.metadata_dir).expanduser() if args.metadata_dir else None,
            )
        except Exception as exc:
            print(json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False))
            sys.exit(2)
        print(json.dumps({"ok": True, "pptx_path": str(res)}, ensure_ascii=False))
        return

    if not args.request_file or not Path(args.request_file).is_file():
        print(json.dumps({"ok": False, "message": "요청 파일을 찾을 수 없습니다."}, ensure_ascii=False))
        sys.exit(1)

    req = json.loads(Path(args.request_file).read_text(encoding="utf-8"))
    print(json.dumps(run_generate(req), ensure_ascii=False))


if __name__ == "__main__":
    main()
