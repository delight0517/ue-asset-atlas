"""Headless check of atlas_spp_batch_match on the real desktop .spp files.

blender --background --factory-startup --python Tools/painter_parity/verify_spp_batch_match.py

Uses the installed substance_painter_export add-on and the real person.spp export. The other .spp files
get stand-in textures in a temp folder, so Painter is never started.
"""
import json
import os
import shutil
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "Integrations", "Blender"))
sys.path.append(os.path.join(os.environ["APPDATA"], "Blender Foundation", "Blender", "5.2", "scripts", "addons"))

import atlas_spp_batch_match as batch_match  # noqa: E402
import substance_painter_export as exporter  # noqa: E402

DESK = os.path.join(os.path.expanduser("~"), "Desktop")
NAMES = ["person", "floor_", "objectset2", "object_set_book", "wall_room", "window_break"]
SPPS = [os.path.join(DESK, f"{n}.spp") for n in NAMES]
failures = []


def check(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


exporter.register()
batch_match.register()
batch_match._take_over_spp_drop()
handler = next(c for c in bpy.types.FileHandler.__subclasses__()
               if c.__name__ == "FILEHANDLER_FH_substance_painter" and c.is_registered)
check(".spp" not in handler.bl_file_extensions, "old single-file handler no longer claims .spp")

found = {n: batch_match.read_spp_names(p) for n, p in zip(NAMES, SPPS)}
for name, info in found.items():
    print("NAMES", name, info["objects"], os.path.basename(info["mesh_path"]))
    check(bool(info["objects"]), f"{name}.spp yields object names")

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def make(name, data=None, collection=None):
    if data is None:
        bpy.ops.mesh.primitive_cube_add()
        data = bpy.context.object.data
        bpy.data.objects.remove(bpy.context.object)
        shared = bpy.data.materials.get("Material") or bpy.data.materials.new("Material")
        data.materials.append(shared)
    obj = bpy.data.objects.new(name, data)
    (collection or bpy.context.scene.collection).objects.link(obj)
    return obj


mask = make("SM_GasMask")
linked = make("MaskLinkedCopy", data=mask.data)
suffixed = make("SM_GasMask.001")
library = bpy.data.collections.new("Props")  # Only reachable through a collection instance.
inside = make("Cube.004", collection=library)
empty = bpy.data.objects.new("PropsInstance", None)
empty.instance_type, empty.instance_collection = "COLLECTION", library
scene.collection.objects.link(empty)
others = {n: make(n) for n in ("Cube.003", "Cube.006", "Cube.015", "SM_IndustrialProps_01")}
bystander = make("Cube.099")
mesh_count = len(bpy.data.meshes)

# Stand-in exports for every .spp without a fresh one.
temp = tempfile.mkdtemp(prefix="atlas_spp_")
image = bpy.data.images.new("stand_in", 8, 8)
image.filepath_raw, image.file_format = os.path.join(temp, "stand_in_BaseColor.png"), "PNG"
image.save()
bpy.data.images.remove(image)
real_find = batch_match.find_manifest


def fake_find(spp, bridge_dir):
    manifest, fresh = real_find(spp, bridge_dir)
    if fresh:
        print("REAL export used for", os.path.basename(spp), manifest)
        return manifest, fresh
    path = os.path.join(temp, os.path.basename(spp) + ".json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"spp_path": spp, "texture_sets": [
            {"name": "Set", "channels": {"base_color": os.path.join(temp, "stand_in_BaseColor.png")}}]}, handle)
    print("STAND-IN export for", os.path.basename(spp))
    return path, True


batch_match.find_manifest = fake_find
# The real multi-file drop: one operator call with directory + files.
result = bpy.ops.import_scene.atlas_spp_batch(directory=DESK, files=[{"name": f"{n}.spp"} for n in NAMES])
check(result == {"FINISHED"}, "multi-file operator finished")
report = bpy.data.texts[batch_match.REPORT_NAME].as_string()
print(report)


def textured(obj, stem):
    mat = obj.material_slots[0].material if obj.material_slots else None
    return bool(mat and mat.name.startswith(stem + "__")
                and any(n.type == "TEX_IMAGE" and n.image for n in mat.node_tree.nodes))


check(textured(mask, "person"), "SM_GasMask <- person.spp")
check(textured(linked, "person"), "Alt+D copy textured")
check(textured(suffixed, "person"), ".001 copy textured")
check(textured(inside, "wall_room"), "object inside instanced collection textured")
check(textured(others["Cube.003"], "floor_"), "Cube.003 <- floor_.spp")
check(textured(others["Cube.006"], "window_break"), "Cube.006 <- window_break.spp")
check(textured(others["Cube.015"], "objectset2"), "Cube.015 <- objectset2.spp")
check(textured(others["SM_IndustrialProps_01"], "object_set_book"), "IndustrialProps <- object_set_book.spp")
check(bystander.material_slots[0].material.name == "Material", "unrelated Cube.099 untouched")
check(len(bpy.data.meshes) == mesh_count, "no mesh imported")

before = len(bpy.data.materials)
bpy.ops.import_scene.atlas_spp_batch(filepath=SPPS[0])
check(len(bpy.data.materials) == before and textured(mask, "person"), "second drop reuses materials")

# Two files claiming one object, and a file with nothing to match.
copy = os.path.join(temp, "person_copy.spp")
shutil.copyfile(SPPS[0], copy)
del mask["sp_project_path"], linked["sp_project_path"], suffixed["sp_project_path"]
bpy.ops.import_scene.atlas_spp_batch(directory=temp, files=[{"name": "person_copy.spp"}])
bpy.data.objects.remove(others["Cube.003"])
for o in (mask, linked, suffixed):
    del o["sp_project_path"]
_plan, ambiguous, _errors = batch_match.plan_matches([SPPS[0], copy])
check(any("SM_GasMask" in line for line in ambiguous), "two claimants are reported, not applied")
bpy.ops.import_scene.atlas_spp_batch(filepath=SPPS[1])
check("floor_.spp" in bpy.data.texts[batch_match.REPORT_NAME].as_string().split("확인 필요")[1],
      "unmatched .spp is listed")

# The real Painter export of person.spp (may be older than the .spp) through the real material builder.
manifest, fresh = real_find(SPPS[0], exporter._bridge_dir())
print("REAL manifest", manifest, "fresh", fresh)
if manifest:
    # The real mesh the .spp was painted on, placed twice (Alt+D) like in a level.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=found["person"]["mesh_path"])
    mask = next(o for o in bpy.data.objects if o.type == "MESH")
    linked = mask.copy()
    bpy.context.scene.collection.objects.link(linked)
    print("REAL mesh", mask.name, [s.material.name if s.material else None for s in mask.material_slots])
    plan, _ambiguous, _errors = batch_match.plan_matches([SPPS[0]])
    applied, problems = batch_match.apply_manifest(SPPS[0], plan[SPPS[0]]["meshes"], manifest)
    mats = [s.material for s in linked.material_slots]
    images = [n.image for m in mats if m and m.node_tree for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image]
    print("REAL applied", applied)
    for n in images:
        _ = n.pixels[0]
    print("REAL images", [os.path.basename(i.filepath) for i in images], problems, [m.name for m in mats])
    check(len(images) >= 3 and all(i.has_data for i in images), "real person export textures load")
# The Painter path with a stand-in Live Link: Painter closed, two .spp need a new export.
calls, launches = [], []


def fake_link(payload, timeout=0):
    calls.append((payload["action"], os.path.basename(payload["spp_path"])))
    if payload["action"] == "open_spp":
        return True, {}
    path = os.path.join(payload["export_dir"], "sp_roundtrip_manifest.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"spp_path": payload["spp_path"], "texture_sets": [
            {"name": "Set", "channels": {"base_color": os.path.join(temp, "stand_in_BaseColor.png")}}]}, handle)
    return True, {"manifest_path": path}


exporter._send_live_link_request = fake_link
exporter._painter_process_state = lambda exe="": False
exporter.resolve_painter_exe = lambda saved="": "painter.exe"
exporter._bridge_dir = lambda override="": os.path.join(temp, "bridge")
batch_match.subprocess.Popen = lambda args: launches.append(args)
batch_match.find_manifest = lambda spp, bridge: ("", False)
for name in ("Cube.003", "Cube.004"):
    make(name)
bpy.ops.import_scene.atlas_spp_batch(directory=DESK, files=[{"name": "floor_.spp"}, {"name": "wall_room.spp"}])
print("REAL link calls", calls, launches)
check(launches == [["painter.exe"]] and calls == [
    ("export_to_blender", "floor_.spp"), ("open_spp", "wall_room.spp"), ("export_to_blender", "wall_room.spp")],
    "Painter is launched once and files are opened in turn")
check(textured(bpy.data.objects["Cube.004"], "wall_room"), "exported textures applied after Painter")

# Painter already running with the user's own project: never close it.
calls.clear()
exporter._painter_process_state = lambda exe="": True


def busy_link(payload, timeout=0):
    calls.append(payload["action"])
    return False, {"error": "Painter has a different project. Requested 'x', open project 'mine.spp'."}


exporter._send_live_link_request = busy_link
bpy.ops.import_scene.atlas_spp_batch(directory=DESK, files=[{"name": "floor_.spp"}, {"name": "wall_room.spp"}])
check(calls == ["export_to_blender", "export_to_blender"], "a running Painter project is never closed")
shutil.rmtree(temp, ignore_errors=True)
print("RESULT", "OK" if not failures else f"{len(failures)} FAILED")
sys.exit(1 if failures else 0)
