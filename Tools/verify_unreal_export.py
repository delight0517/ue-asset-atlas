"""Blender -> running Unreal Editor acceptance test.

blender --background --factory-startup --python Tools/verify_unreal_export.py -- <UnrealProjectName>
Needs that project open in Unreal with Python Remote Execution enabled.
"""

import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Integrations" / "Blender"))
import atlas_unreal_export as exporter  # noqa: E402

project = sys.argv[sys.argv.index("--") + 1]
exporter.register()
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()


def add_cube(name, location):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def select(*objects):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[-1]


# Asymmetric mesh (offset from its pivot) with a rotation, to catch axis mistakes.
fixed = add_cube("Fixed Wall", (0, 0, 0))
for vertex in fixed.data.vertices:
    vertex.co.x = vertex.co.x * 2 + 1.0
    vertex.co.y = vertex.co.y + 0.5
fixed.location = (2.0, 3.0, 1.0)
fixed.rotation_euler = (math.radians(20), 0, math.radians(30))
fixed.scale = (1.0, 2.0, 1.0)

floating = add_cube("Floating.001", (-3, 0, 2))
falling = add_cube("낙하", (0, -4, 5))
floor = add_cube("Floor", (0, -4, -0.5))  # static, under the falling cube
floor.scale = (6.0, 4.0, 1.0)


def image(name, color, data=False):
    made = bpy.data.images.new(name, 64, 64, alpha=True)
    if data:
        made.colorspace_settings.name = "Non-Color"
    made.pixels.foreach_set([*color, 1.0] * (64 * 64))
    made.pack()
    return made


def material(obj, name):
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    obj.data.materials.append(made)
    return made.node_tree, made.node_tree.nodes["Principled BSDF"]


def texture(tree, source):
    node = tree.nodes.new("ShaderNodeTexImage")
    node.image = source
    return node


# 1) Every map as its own image: nothing needs baking.
tree, shader = material(fixed, "Wall Paint")
tree.links.new(texture(tree, image("base", (0.8, 0.1, 0.1))).outputs["Color"], shader.inputs["Base Color"])
tree.links.new(texture(tree, image("rough", (0.3, 0.3, 0.3), True)).outputs["Color"], shader.inputs["Roughness"])
bump = tree.nodes.new("ShaderNodeNormalMap")
tree.links.new(texture(tree, image("nrm", (0.5, 0.5, 1.0), True)).outputs["Color"], bump.inputs["Color"])
tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])
split = tree.nodes.new("ShaderNodeSeparateColor")
tree.links.new(texture(tree, image("packed", (0.0, 0.0, 0.9), True)).outputs["Color"], split.inputs[0])
tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
# 2) Colour made by nodes: must arrive as a baked texture.
tree, shader = material(falling, "Noisy")
noise = tree.nodes.new("ShaderNodeTexNoise")
tree.links.new(noise.outputs["Color"], shader.inputs["Base Color"])
# 3) Flat values, two slots on one object.
for index, color in enumerate(((0.1, 0.8, 0.1, 1), (0.1, 0.1, 0.8, 1))):
    tree, shader = material(floating, f"Flat {index}")
    shader.inputs["Base Color"].default_value = color
floating.data.polygons[0].material_index = 1
materials_before = sorted(m.name for m in bpy.data.materials)
images_before = sorted(i.name for i in bpy.data.images)
expected = {}
bpy.context.view_layer.update()
for obj in (fixed, floating, falling):
    points = [obj.matrix_world @ v.co for v in obj.data.vertices]
    points = [(p.x * 100, -p.y * 100, p.z * 100) for p in points]
    expected[obj.name] = [[min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]]

# Two boxes: one generated, one hand-made then linked.
select(fixed)
bpy.ops.atlas.add_collision_box()
extra = add_cube("Cube", (2, 3, 3))
select(extra, fixed)
bpy.ops.atlas.link_collision()
select(floating)
bpy.ops.atlas.add_collision_box()
bpy.ops.atlas.set_body_type(body="NO_GRAVITY")
select(falling)
bpy.ops.atlas.set_body_type(body="PHYSICS")

assert len(exporter.colliders_of(fixed)) == 2
before = sorted(o.name for o in bpy.data.objects)
bpy.context.scene.atlas_ue_project = project
reports = []
send = exporter.send_to_unreal
# A blank, non-partitioned level: the Play check needs every actor loaded and no other floor.
send(
    "import unreal\n"
    "levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)\n"
    "path = '/Game/AtlasQA/Play'\n"
    "levels.load_level(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else levels.new_level(path)\n"
    "print('ATLAS_EXPORT_OK:[]')",
    bpy.context.scene.atlas_ue_engine, project,
)
exporter.send_to_unreal = lambda *args: reports.append(send(*args)) or reports[-1]
bpy.context.scene.atlas_ue_bake_size = "512"
select(floor)
bpy.ops.atlas.add_collision_box()
before = sorted(o.name for o in bpy.data.objects)
select(fixed, floating, falling, floor)
assert bpy.ops.atlas.export_unreal() == {"FINISHED"}
assert sorted(o.name for o in bpy.data.objects) == before, "export left or renamed objects"
assert bpy.ops.atlas.export_unreal() == {"FINISHED"}, "re-export failed"
for report in reports:
    rows = {r["actor"]: r for r in report}
    assert [rows[o.name]["convex"] for o in (fixed, floating, falling)] == [2, 1, 1], rows
    assert not rows[fixed.name]["simulate"] and "STATIC" in rows[fixed.name]["mobility"], rows
    assert rows[floating.name]["simulate"] and not rows[floating.name]["gravity"], rows
    assert rows[falling.name]["simulate"] and rows[falling.name]["gravity"], rows
    wall = rows[fixed.name]["materials"]["AtlasSlot_" + exporter.safe_name("Wall Paint")]
    assert sorted(wall) == ["basecolor", "metallic", "normal", "roughness"], wall
    assert all(v.startswith("T_") for v in wall.values()), wall
    noisy = next(iter(rows[falling.name]["materials"].values()))
    assert noisy["basecolor"].startswith("T_"), noisy
    assert len(rows[floating.name]["materials"]) == 2, rows
assert sorted(m.name for m in bpy.data.materials) == materials_before, "export left materials"
assert sorted(i.name for i in bpy.data.images) == images_before, "export left images"
print("ATLAS_MATERIALS:" + json.dumps({r["actor"]: r["materials"] for r in reports[-1]}, ensure_ascii=True))
print("ATLAS_EXPECTED:" + json.dumps(expected))
print("VERIFY_UNREAL_EXPORT: BLENDER SIDE PASSED")
