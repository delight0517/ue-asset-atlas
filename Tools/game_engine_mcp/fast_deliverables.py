"""Atlas fast-deliverables helpers: cut re-render time and image-token waste.

Born from a Vanity graduation PSD/PDF session (372 steps, ~27M cached-context
tokens, 17x assemble + 21x build/render cycles, 60-130 s waits each).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def _sig(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def render_psd_cached(psd_path: str, out_dir: str, scale: float = 1.0) -> dict[str, Any]:
    """Composite a PSD to PNG once; reuse when file is unchanged (no re-render wait)."""
    from psd_tools import PSDImage

    src = Path(psd_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    png = out / f"{src.stem}.png"
    meta = out / f"{src.stem}.sig.json"
    sig = _sig(src) + f"|{scale}"
    if png.is_file() and meta.is_file() and json.loads(meta.read_text("utf-8")).get("sig") == sig:
        return {"ok": True, "cached": True, "png": str(png)}
    img = PSDImage.open(src).composite().convert("RGB")
    if scale != 1.0:
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    img.save(png)
    meta.write_text(json.dumps({"sig": sig}), "utf-8")
    return {"ok": True, "cached": False, "png": str(png), "size": img.size}


def contact_sheet(images: list[str], out_path: str, cols: int = 6, thumb_w: int = 320) -> dict[str, Any]:
    """One small sheet to view instead of N full images (saves vision tokens)."""
    from PIL import Image

    thumbs = []
    for p in images:
        im = Image.open(p).convert("RGB")
        thumbs.append(im.resize((thumb_w, max(1, int(im.height * thumb_w / im.width)))))
    rows = (len(thumbs) + cols - 1) // cols
    th = max(t.height for t in thumbs)
    sheet = Image.new("RGB", (cols * thumb_w, rows * th), (30, 30, 30))
    for i, t in enumerate(thumbs):
        sheet.paste(t, ((i % cols) * thumb_w, (i // cols) * th))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=80) if out_path.lower().endswith(".jpg") else sheet.save(out_path)
    return {"ok": True, "sheet": out_path, "count": len(thumbs), "size": sheet.size}


def images_to_pdf(images: list[str], pdf_path: str, resolution: float = 150.0) -> dict[str, Any]:
    from PIL import Image

    ims = [Image.open(p).convert("RGB") for p in images]
    ims[0].save(pdf_path, save_all=True, append_images=ims[1:], resolution=resolution)
    return {"ok": True, "pdf": pdf_path, "pages": len(ims), "bytes": Path(pdf_path).stat().st_size}


def run_py_safe(code: str, timeout: int = 300, tail: int = 4000) -> dict[str, Any]:
    """Run Python from a temp file: avoids cmd/PowerShell quoting + pipe failures."""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(code)
        name = f.name
    try:
        p = subprocess.run([sys.executable, name], capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return {"ok": p.returncode == 0, "code": p.returncode, "stdout": p.stdout[-tail:], "stderr": p.stderr[-tail:]}
    finally:
        Path(name).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Recipe runner: the AI's "memory" of which PSD groups to turn on per page.
# ---------------------------------------------------------------------------
def _export_psd_pages(args: tuple) -> list[dict[str, Any]]:
    from psd_tools import PSDImage

    psd_path, pages, out_dir, overlay_name, force = args
    src = Path(psd_path)
    base_sig = _sig(src)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    todo, res = [], []
    for pg in pages:
        png = out / f"{pg['id']}.png"
        meta = out / f"{pg['id']}.sig"
        sig = base_sig + hashlib.sha1(json.dumps(pg, sort_keys=True).encode()).hexdigest()[:8]
        if not force and png.is_file() and meta.is_file() and meta.read_text() == sig:
            res.append({"id": pg["id"], "png": str(png), "cached": True})
        else:
            todo.append((pg, png, meta, sig))
    if todo:
        psd = PSDImage.open(src)  # open once per PSD
        top = {g.name: g for g in psd if g.is_group()}
        for pg, png, meta, sig in todo:
            show = set(pg["show"])
            for name, g in top.items():
                g.visible = name in show or (pg.get("overlay", True) and name == overlay_name)
            for grp, child in (pg.get("sub") or {}).items():  # pick one sub-folder
                for s in top[grp]:
                    if s.is_group():
                        s.visible = s.name == child
            psd.composite(force=True).convert("RGB").save(png)
            meta.write_text(sig)
            res.append({"id": pg["id"], "png": str(png), "cached": False})
    return res


def run_export_recipe(recipe_path: str, force: bool = False, pdf: bool = True) -> dict[str, Any]:
    """Read recipe JSON -> render pages (PSDs in parallel, unchanged pages cached) -> contact sheet + PDF."""
    from concurrent.futures import ProcessPoolExecutor

    rec = json.loads(Path(recipe_path).read_text("utf-8"))
    out_dir = rec["out_dir"]
    jobs = []
    for psd in rec["psds"]:
        jobs.append((str(Path(rec["psd_dir"]) / psd["file"]), psd["pages"], out_dir, rec.get("overlay_group", "overall overlay"), force))
    results: dict[str, str] = {}
    cached = 0
    with ProcessPoolExecutor(max_workers=len(jobs)) as ex:
        for r in ex.map(_export_psd_pages, jobs):
            for x in r:
                results[x["id"]] = x["png"]
                cached += x["cached"]
    order = [i for i in rec["pdf_order"] if i in results]
    info: dict[str, Any] = {"ok": True, "pages": len(results), "cached": cached, "rendered": len(results) - cached}
    if pdf and order:
        info["pdf"] = images_to_pdf([results[i] for i in order], rec["pdf_path"], rec.get("pdf_dpi", 150.0))
        info["sheet"] = contact_sheet([results[i] for i in order], str(Path(out_dir) / "_contact.jpg"), 6, 320)
    return info
