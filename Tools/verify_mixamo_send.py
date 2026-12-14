"""Headless check of the Mixamo send chain without opening Painter.

Runs the installed Painter plug-in with stand-in Painter modules on a mesh + base colors
that Painter exported earlier, runs the real Blender step, then re-imports the result.

    blender -b --factory-startup --python Tools/verify_mixamo_send.py -- \
        <painter_export_dir> [installed_python_dir]

<painter_export_dir> holds atlas_painter_mesh.fbx (or any FBX) and *_BaseColor.png.
"""

import glob
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
source = args[0]
installed = args[1] if len(args) > 1 else ""
repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
plugin = (os.path.join(installed, "startup", "atlas_mixamo_send.py") if installed
          else os.path.join(repo, "Integrations", "SubstancePainter", "atlas_mixamo_send.py"))

meshes = glob.glob(os.path.join(source, "atlas_painter_mesh.fbx")) or glob.glob(os.path.join(source, "*.fbx"))
colors = {os.path.basename(p)[:-len("_BaseColor.png")]: p for p in glob.glob(os.path.join(source, "*_BaseColor.png"))}


class _Success:
    status, message = "ok", ""

    def __init__(self, textures=None):
        self.textures = textures or {}


def _export_mesh(path, _option):
    shutil.copyfile(meshes[0], path)
    return _Success()


def _export_textures(config):
    out = {}
    for entry in config["exportList"]:
        name = entry["rootPath"]
        target = os.path.join(config["exportPath"], f"{name}_BaseColor.png")
        shutil.copyfile(colors[name], target)
        out[(name, "")] = [target]
    return _Success(out)


class _Set:
    def __init__(self, name):
        self.name = name

    def get_stack(self):
        return types.SimpleNamespace(all_channels=lambda: {"BaseColor"})


stubs = {
    "export": {"export_mesh": _export_mesh, "export_project_textures": _export_textures,
               "ExportStatus": types.SimpleNamespace(Success="ok"),
               "MeshExportOption": types.SimpleNamespace(BaseMesh=0)},
    "logging": {"info": print, "error": print},
    "project": {"file_path": lambda: os.path.join(source, "verify_character.spp")},
    "textureset": {"all_texture_sets": lambda: [_Set(n) for n in colors],
                   "ChannelType": types.SimpleNamespace(BaseColor="BaseColor")},
    "ui": {},
}
sys.modules["substance_painter"] = types.ModuleType("substance_painter")
for name, members in stubs.items():
    module = types.ModuleType(f"substance_painter.{name}")
    module.__dict__.update(members)
    sys.modules[module.__name__] = module
    setattr(sys.modules["substance_painter"], name, module)
qt = types.ModuleType("PySide6")
qt.QtCore = types.SimpleNamespace()
qt.QtGui = types.SimpleNamespace(QAction=object)
qt.QtWidgets = types.SimpleNamespace(QWidget=object)
sys.modules["PySide6"] = qt

spec = importlib.util.spec_from_file_location("atlas_mixamo_send", plugin)
send = importlib.util.module_from_spec(spec)
spec.loader.exec_module(send)

job, warnings = send._export_job("auto")
job_path = os.path.join(job["out_dir"], "mixamo_job.json")
with open(job_path, "w", encoding="utf-8") as f:
    json.dump(job, f, ensure_ascii=False, indent=2)
script = send._find_bridge_script()
run = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python", script, "--", "--job", job_path],
                     capture_output=True, text=True, encoding="utf-8", errors="replace")
with open(job["report"], encoding="utf-8") as f:
    report = json.load(f)
print("REPORT", json.dumps({**report, "painter_warnings": warnings, "script": script}, ensure_ascii=True))
assert report["ok"], (report, run.stdout[-2000:])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=report["fbx"])
found = [o for o in bpy.data.objects if o.type == "MESH"]
assert len(found) == 1, found
points = [found[0].matrix_world @ v.co for v in found[0].data.vertices]
low = min(p.z for p in points)
height = max(p.z for p in points) - low
assert abs(low) < 0.01, f"feet at {low}"
assert abs(height - report["height_m"]) < 0.02, f"height {height} != {report['height_m']}"
images = [i for i in bpy.data.images if i.size[0]]
assert len(images) >= report["textured_materials"], "textures not embedded"
print("REIMPORT height", round(height, 3), "images", len(images))

# Auto front: a character handed over turned by 90/180/270 degrees must come back facing front.
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(repo, "Integrations", "Blender"))
import atlas_mixamo_bridge as bridge

for turn in (90, 180, 270):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj, _ = bridge._single_mesh(bridge._import_mesh(job["mesh"]))
    bridge._turn(obj, turn)
    notes: list = []
    back = bridge._auto_turn(obj, notes)
    assert (turn + back) % 360 == report["rotated_deg"] and not notes, (turn, back, notes)
    print("AUTO_FRONT turned", turn, "corrected by", back % 360)

# The add-on's import button.
bpy.ops.wm.read_factory_settings(use_empty=True)
bridge.register()
assert bpy.ops.atlas.mixamo_import(filepath=report["fbx"]) == {"FINISHED"}
assert any(o.type == "MESH" for o in bpy.data.objects)
bridge.unregister()
print("ADDON_IMPORT ok")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=report["fbx"])

# Front / side pictures so a person can see which way it faces.
scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.color_type = "TEXTURE"
scene.render.resolution_x = scene.render.resolution_y = 700
camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(camera)
scene.camera = camera
camera.data.type = "ORTHO"
camera.data.ortho_scale = max(height, max(p.x for p in points) - min(p.x for p in points)) * 1.1
for view, position, rotation in (
    ("front", Vector((0, -10, height / 2)), (1.5708, 0, 0)),
    ("side", Vector((10, 0, height / 2)), (1.5708, 0, 1.5708)),
):
    camera.location, camera.rotation_euler = position, rotation
    scene.render.filepath = os.path.join(job["out_dir"], f"preview_{view}.png")
    bpy.ops.render.render(write_still=True)
print("PREVIEWS", job["out_dir"])
print("VERIFY_OK")
