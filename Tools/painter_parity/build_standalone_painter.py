"""Build a reproducible, source-included Blender add-on archive.

The public build ships under its own product name: Adobe's "Substance Painter" name is
only used where the add-on talks to the real application (Send to / Import from
Substance 3D Painter). The developer's own installs keep their original labels.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "Integrations" / "Blender"
PAINTER_SOURCE = ROOT / "Integrations" / "SubstancePainter"
PACKAGE = "atlas_painter_mode"

INIT = '''bl_info = {
    "name": "Atlas Painter Mode",
    "author": "UE Asset Atlas contributors",
    "version": (1, 0, 0),
    "blender": (5, 2, 0),
    "location": "3D View > Seam & Painter",
    "description": "Painter-style texture painting, baking and a Substance 3D Painter round-trip bridge",
    "category": "Paint",
}
from . import substance_painter_mode, substance_painter_export

def register():
    substance_painter_mode.register()
    substance_painter_export.register()

def unregister():
    substance_painter_export.unregister()
    substance_painter_mode.unregister()
'''

REQUIRED = ("substance_painter_mode.py", "atlas_face_fill.py", "substance_painter_export.py")
# Helper modules that only exist in some working copies. Each is packaged when
# present; a missing one is an error only if the main module refers to it.
OPTIONAL = ("atlas_texture_set_resolution.py",)
# Imported by substance_painter_mode.py through its sibling-import block.
SIBLING_IMPORTS = ("atlas_face_fill",) + tuple(name[:-3] for name in OPTIONAL)
# Plugin that runs inside Substance 3D Painter for the round trip (MIT).
PAINTER_PLUGIN = ("blender_live_link.py",)
PERSONAL_PATH_MARKERS = ("\\Users\\", "/Users/", "\\Desktop\\", "AppData\\Local\\Programs")

# (old, new) label changes for the public build, applied in order. Each must match.
MODE_RENAMES = (
    ("블렌더 → 섭페 내보내기", "Blender → Substance 3D Painter 보내기"),
    ("섭페 → 블렌더 가져오기", "Substance 3D Painter → Blender 가져오기"),
    ("Blender ↔ Substance Painter 무손실 연동", "Blender ↔ Substance 3D Painter 무손실 연동"),
    ("Low/High Bake & SP Bridge", "Low/High Bake & Substance 3D Painter Link"),
    ("섭페(Substance Painter) 모드", "Painter 모드"),
    ("Substance Painter Shortcut", "Painter Mode Shortcut"),
    ("Substance Mode (All-in-One)", "Painter Mode (All-in-One)"),
    ("Substance Painter Dock", "Atlas Painter Dock"),
    ("Substance Painter Mode", "Atlas Painter Mode"),
    ("Substance Painter-style", "Painter-style"),
    ("(Substance Style)", "(Painter Style)"),
    ('"SP Mode ON"', '"Painter Mode ON"'),
    ('"Substance Painter"', '"Atlas Painter"'),  # workspace name
    ("섭페", "Painter"),
)
BRIDGE_RENAMES = (
    ("섭페와 동일한 방식의", "Painter식"),
    ("섭페", "Substance 3D Painter"),
    ("addons.get(__name__)", "addons.get(__package__)"),
    ("bl_idname = __name__", "bl_idname = __package__"),
)


def select_sources():
    main = (SOURCE / REQUIRED[0]).read_text(encoding="utf-8")
    names = list(REQUIRED)
    for name in OPTIONAL:
        if (SOURCE / name).is_file():
            names.append(name)
        elif name[:-3] in main:
            raise FileNotFoundError(f"{name} is referenced by {REQUIRED[0]} but missing; commit it before packaging")
    return names


def strip_local_paths(source):
    """Drop list entries that only name a file on the developer's own PC."""
    return "\n".join(line for line in source.split("\n")
                     if not (line.strip().startswith('r"') and line.rstrip().endswith('",')
                             and any(marker in line for marker in PERSONAL_PATH_MARKERS)))


def check_public(name, source):
    """Refuse to package lines that still carry a developer's local path."""
    for number, line in enumerate(source.split("\n"), 1):
        if any(marker in line for marker in PERSONAL_PATH_MARKERS):
            raise ValueError(f"{name}:{number} still contains a local user path; remove it before packaging")


def apply_renames(name, source, renames):
    for old, new in renames:
        if old not in source:
            raise ValueError(f"{name}: label '{old}' not found; review the public rename table")
        source = source.replace(old, new)
    return source


def build(output):
    names = select_sources()
    siblings = ", ".join(n for n in SIBLING_IMPORTS if f"{n}.py" in names)
    files = {f"{PACKAGE}/__init__.py": INIT.encode()}
    hashes = {}
    for name in names:
        raw = (SOURCE / name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        source = raw.decode("utf-8").replace("\r\n", "\n")
        if name == "substance_painter_mode.py":
            start = source.index("try:\n    import atlas_face_fill")
            end = source.index("_addon_keymaps = []", start)
            source = source[:start] + f"from . import {siblings}\n\n" + source[end:]
            # The source currently uses these Blender properties without importing them.
            original = "from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, StringProperty"
            if original not in source:
                raise ValueError("Blender property import changed; review the packaging patch")
            source = source.replace(original, original + ", IntProperty, PointerProperty", 1)
            source = apply_renames(name, source, MODE_RENAMES)
        elif name == "substance_painter_export.py":
            source = apply_renames(name, source, BRIDGE_RENAMES)
        source = strip_local_paths(source)
        check_public(name, source)
        compile(source, name, "exec")
        files[f"{PACKAGE}/{name}"] = source.encode("utf-8")
    for name in PAINTER_PLUGIN:
        raw = (PAINTER_SOURCE / name).read_bytes()
        hashes[f"painter_plugin/{name}"] = hashlib.sha256(raw).hexdigest()
        source = strip_local_paths(raw.decode("utf-8").replace("\r\n", "\n"))
        check_public(name, source)
        compile(source, name, "exec")
        files[f"{PACKAGE}/painter_plugin/{name}"] = source.encode("utf-8")
    files[f"{PACKAGE}/LICENSE-GPL-3.0.txt"] = (ROOT / "docs/licenses/painter-GPL-3.0.txt").read_bytes()
    files[f"{PACKAGE}/LICENSE-MIT.txt"] = (ROOT / "LICENSE").read_bytes()
    files[f"{PACKAGE}/README.md"] = (ROOT / "docs/standalone-painter-release.md").read_bytes()
    files[f"{PACKAGE}/source-hashes.json"] = json.dumps(hashes, indent=2).encode()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 16, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    print(hashlib.sha256(output.read_bytes()).hexdigest(), output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    build(parser.parse_args().output)
