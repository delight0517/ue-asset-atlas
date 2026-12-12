"""Painter detection, version choice and overwrite-on-re-export check.

Run:  blender --background --factory-startup --python verify_painter_detect.py -- <scratch_dir> [--launch]
--launch also opens the detected Substance Painter with the exported FBX.
"""
import os
import subprocess
import sys
import time

import addon_utils
import bpy

args = sys.argv[sys.argv.index("--") + 1 :]
out_dir = os.path.abspath(args[0])
addon_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Integrations", "Blender")
sys.path.insert(0, os.path.abspath(addon_dir))
for name in [n for n in sys.modules if n == "substance_painter_export"]:
    del sys.modules[name]

addon_utils.enable("substance_painter_export", default_set=True, persistent=False)
sp = sys.modules["substance_painter_export"]
assert os.path.dirname(sp.__file__) == os.path.abspath(addon_dir), sp.__file__

installs = sp.find_painter_installs()
for item in installs:
    print("FOUND", item["label"], "->", item["exe"])
assert installs, "no Substance Painter detected"
assert sp.resolve_painter_exe("") == installs[0]["exe"]
assert sp.resolve_painter_exe(r"C:\missing\Painter.exe") == installs[0]["exe"]

prefs = bpy.context.preferences.addons["substance_painter_export"].preferences
assert prefs.export_dir.rstrip("\\/") == sp.DEFAULT_EXPORT_DIR, prefs.export_dir

cube = bpy.data.objects["Cube"]
bpy.ops.object.select_all(action="DESELECT")
cube.select_set(True)
bpy.context.view_layer.objects.active = cube


def snapshot():
    return sorted(os.path.relpath(os.path.join(r, f), out_dir) for r, _d, files in os.walk(out_dir) for f in files)


assert bpy.ops.export_scene.substance_painter(export_dir_override=out_dir, launch_painter=False) == {"FINISHED"}
first = snapshot()
assert bpy.ops.export_scene.substance_painter(export_dir_override=out_dir, launch_painter=False) == {"FINISHED"}
assert snapshot() == first, (first, snapshot())
print("OVERWRITE OK", first)

# Version list shown by the picker when two or more installs exist.
real = sp.find_painter_installs
sp.find_painter_installs = lambda: real() + [{"exe": sys.executable, "version": "1.0.0", "label": "fake 1.0.0"}]
labels = [item[1] for item in sp._painter_enum_items(None, None)]
assert len(labels) == len(installs) + 1, labels
print("PICKER OK", labels)
sp.find_painter_installs = real

if "--launch" in args:
    prefs.use_live_link = False
    result = bpy.ops.export_scene.substance_painter(export_dir_override=out_dir)
    print("LAUNCH", result)
    # Stay alive so Painter's startup can be observed from this process tree.
    time.sleep(30)
    listing = subprocess.run(["tasklist", "/v", "/fo", "csv"], capture_output=True, text=True, errors="replace").stdout
    running = [line for line in listing.splitlines() if "painter" in line.lower()]
    print("PROCESS", running)
    assert running, "Substance Painter is not running 30s after launch"

print("VERIFY_PAINTER_DETECT_OK")
