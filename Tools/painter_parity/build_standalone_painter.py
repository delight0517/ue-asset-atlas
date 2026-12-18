"""Build a reproducible, source-included Blender add-on archive."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "Integrations" / "Blender"
PACKAGE = "atlas_painter_mode"

INIT = '''bl_info = {
    "name": "Atlas Painter Mode",
    "author": "UE Asset Atlas contributors",
    "version": (1, 0, 0),
    "blender": (5, 2, 0),
    "location": "3D View > Seam & Painter",
    "description": "Painter-style workflows for Blender",
    "category": "Paint",
}
from . import substance_painter_mode

def register():
    substance_painter_mode.register()

def unregister():
    substance_painter_mode.unregister()
'''

REQUIRED = ("substance_painter_mode.py", "atlas_face_fill.py")
# Helper modules that only exist in some working copies. Each is packaged when
# present; a missing one is an error only if the main module refers to it.
OPTIONAL = ("atlas_texture_set_resolution.py",)
PERSONAL_PATH_MARKERS = ("\\Users\\", "/Users/", "\\Desktop\\", "AppData\\Local\\Programs")


def select_sources():
    main = (SOURCE / REQUIRED[0]).read_text(encoding="utf-8")
    names = list(REQUIRED)
    for name in OPTIONAL:
        if (SOURCE / name).is_file():
            names.append(name)
        elif name[:-3] in main:
            raise FileNotFoundError(f"{name} is referenced by {REQUIRED[0]} but missing; commit it before packaging")
    return names


def check_public(name, source):
    """Refuse to package lines that still carry a developer's local path."""
    for number, line in enumerate(source.split("\n"), 1):
        if any(marker in line for marker in PERSONAL_PATH_MARKERS):
            raise ValueError(f"{name}:{number} still contains a local user path; remove it before packaging")


def build(output):
    names = select_sources()
    modules = ", ".join(name[:-3] for name in names[1:])
    files = {f"{PACKAGE}/__init__.py": INIT.encode()}
    hashes = {}
    for name in names:
        raw = (SOURCE / name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        source = raw.decode("utf-8").replace("\r\n", "\n")
        if name == "substance_painter_mode.py":
            start = source.index("try:\n    import atlas_face_fill")
            end = source.index("_addon_keymaps = []", start)
            source = (source[:start] + f"from . import {modules}\n\n"
                      + source[end:])
            # The source currently uses these Blender properties without importing them.
            original = "from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, StringProperty"
            if original not in source:
                raise ValueError("Blender property import changed; review the packaging patch")
            source = source.replace(original, original + ", IntProperty, PointerProperty", 1)
            # Omit the developer workstation fallback from public distributions.
            source = "\n".join(line for line in source.split("\n")
                               if not (line.strip().startswith('r"') and
                                       "Desktop" in line and "ue_asset_atlas.exe" in line))
        check_public(name, source)
        compile(source, name, "exec")
        files[f"{PACKAGE}/{name}"] = source.encode("utf-8")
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
