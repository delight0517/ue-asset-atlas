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

def build(output):
    names = ("substance_painter_mode.py", "atlas_face_fill.py", "atlas_texture_set_resolution.py")
    files = {f"{PACKAGE}/__init__.py": INIT.encode()}
    hashes = {}
    for name in names:
        raw = (SOURCE / name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        source = raw.decode("utf-8").replace("\r\n", "\n")
        if name == "substance_painter_mode.py":
            start = source.index("try:\n    import atlas_face_fill")
            end = source.index("_addon_keymaps = []", start)
            source = (source[:start] + "from . import atlas_face_fill, atlas_texture_set_resolution\n\n"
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
