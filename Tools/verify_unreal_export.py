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
exporter.send_to_unreal = lambda *args: reports.append(send(*args)) or reports[-1]
select(fixed, floating, falling)
assert bpy.ops.atlas.export_unreal() == {"FINISHED"}
assert sorted(o.name for o in bpy.data.objects) == before, "export left or renamed objects"
assert bpy.ops.atlas.export_unreal() == {"FINISHED"}, "re-export failed"
for report in reports:
    rows = {r["actor"]: r for r in report}
    assert [rows[o.name]["convex"] for o in (fixed, floating, falling)] == [2, 1, 1], rows
    assert not rows[fixed.name]["simulate"] and "STATIC" in rows[fixed.name]["mobility"], rows
    assert rows[floating.name]["simulate"] and not rows[floating.name]["gravity"], rows
    assert rows[falling.name]["simulate"] and rows[falling.name]["gravity"], rows
print("ATLAS_EXPECTED:" + json.dumps(expected))
print("VERIFY_UNREAL_EXPORT: BLENDER SIDE PASSED")
