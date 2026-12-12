"""Headless check: blender --background --factory-startup --python Tools/blender_uv_tools_test.py"""
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Integrations" / "Blender"))
import uv_seam_autobake as addon  # noqa: E402


def uvs(mesh, name=None):
    layer = mesh.uv_layers[name] if name else mesh.uv_layers.active
    return [tuple(round(v, 5) for v in loop.uv) for loop in layer.data]


def select_only(*objs):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def textured_material(name, rgba):
    image = bpy.data.images.new(name, 64, 64, alpha=True)
    image.generated_color = rgba
    image.pack()
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    mat.node_tree.links.new(node.outputs["Color"], addon._principled(mat).inputs["Base Color"])
    return mat


def pixel(image, u, v):
    w, h = image.size
    i = (int(v * (h - 1)) * w + int(u * (w - 1))) * 4
    return tuple(image.pixels[i:i + 3])


def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if not hasattr(bpy.types.Scene, "seam_autobake_settings"):
        addon.register()
    bpy.context.scene.seam_autobake_settings.atlas_size = "1024"


# --- selected faces -> new texture ---
empty_scene()
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object
cube.data.materials.append(textured_material("src_red", (1.0, 0.0, 0.0, 1.0)))
before = uvs(cube.data)
for vert in cube.data.vertices:
    vert.select = False
for edge in cube.data.edges:
    edge.select = False
for poly in cube.data.polygons:
    poly.select = False
bpy.ops.object.mode_set(mode="EDIT")
bpy.context.tool_settings.mesh_select_mode = (False, False, True)
bpy.ops.object.mode_set(mode="OBJECT")
for index in (0, 1):
    poly = cube.data.polygons[index]
    poly.select = True
    for vi in poly.vertices:
        cube.data.vertices[vi].select = True
    for key in poly.edge_keys:
        next(e for e in cube.data.edges if e.key == key).select = True
bpy.ops.object.mode_set(mode="EDIT")
assert bpy.ops.mesh.faces_to_new_texture() == {"FINISHED"}
assert cube.mode == "EDIT"
bpy.ops.object.mode_set(mode="OBJECT")
mesh = cube.data
assert [p.material_index for p in mesh.polygons] == [1, 1, 0, 0, 0, 0], [p.material_index for p in mesh.polygons]
after = uvs(mesh)
for poly in mesh.polygons:
    same = all(before[i] == after[i] for i in poly.loop_indices)
    assert same == (poly.index > 1), (poly.index, same)
assert addon.SNAPSHOT_UV_NAME not in mesh.uv_layers
assert [o.name for o in bpy.data.objects] == [cube.name] and len(bpy.data.meshes) == 1
new_image = addon._principled(mesh.materials[1]).inputs["Base Color"].links[0].from_node.image
points = [after[i] for i in mesh.polygons[0].loop_indices]
center = (sum(u for u, _ in points) / 4, sum(v for _, v in points) / 4)
color = pixel(new_image, *center)
assert color[0] > 0.9 and color[1] < 0.1, color
assert new_image.packed_file is not None
print("PASS faces_to_new_texture", color)

# --- roughness and normal maps follow the faces to the new UV layout ---
empty_scene()
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object
full = textured_material("src_full", (0.0, 1.0, 0.0, 1.0))
nodes, links = full.node_tree.nodes, full.node_tree.links
bsdf = addon._principled(full)
for name, rgba, socket in (("r", (0.25, 0.25, 0.25, 1.0), "Roughness"), ("n", (0.5, 0.5, 1.0, 1.0), "Normal")):
    image = bpy.data.images.new(name, 64, 64, alpha=True)
    image.colorspace_settings.name = "Non-Color"
    image.generated_color = rgba
    image.pack()
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    if socket == "Normal":
        normal = nodes.new("ShaderNodeNormalMap")
        links.new(texture.outputs["Color"], normal.inputs["Color"])
        links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
    else:
        links.new(texture.outputs["Color"], bsdf.inputs[socket])
cube.data.materials.append(full)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
assert bpy.ops.mesh.faces_to_new_texture() == {"FINISHED"}
bpy.ops.object.mode_set(mode="OBJECT")
new = addon._principled(cube.data.materials[1])
points = [tuple(cube.data.uv_layers.active.data[i].uv) for i in cube.data.polygons[0].loop_indices]
center = (sum(u for u, _ in points) / 4, sum(v for _, v in points) / 4)
rough = pixel(new.inputs["Roughness"].links[0].from_node.image, *center)
flat = pixel(new.inputs["Normal"].links[0].from_node.inputs["Color"].links[0].from_node.image, *center)
assert abs(rough[0] - 0.25) < 0.02, rough
assert abs(flat[0] - 0.5) < 0.02 and abs(flat[1] - 0.5) < 0.02 and flat[2] > 0.98, flat
assert len(bpy.data.materials) == 2, list(bpy.data.materials.keys())
print("PASS roughness_normal_follow", rough, flat)

# --- two objects -> one UV square ---
empty_scene()
bpy.ops.mesh.primitive_cube_add()
a = bpy.context.object
bpy.ops.mesh.primitive_cube_add(location=(5, 0, 0))
b = bpy.context.object
b.scale = (2.0, 2.0, 2.0)
b.data.materials.append(textured_material("src_blue", (0.0, 0.0, 1.0, 1.0)))
b_old = uvs(b.data)
b_verts = [tuple(v.co) for v in b.data.vertices]
select_only(a, b)
assert bpy.ops.object.unwrap_selected_together() == {"FINISHED"}


def face_boxes(mesh):
    boxes = []
    for poly in mesh.polygons:
        points = [mesh.uv_layers.active.data[i].uv for i in poly.loop_indices]
        xs, ys = [p.x for p in points], [p.y for p in points]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return boxes


boxes = face_boxes(a.data) + face_boxes(b.data)
assert all(x0 >= -1e-4 and y0 >= -1e-4 and x1 <= 1.0001 and y1 <= 1.0001 for x0, y0, x1, y1 in boxes)
for i, p in enumerate(boxes):
    for q in boxes[i + 1:]:
        overlap = min(p[2], q[2]) - max(p[0], q[0]) > 1e-4 and min(p[3], q[3]) - max(p[1], q[1]) > 1e-4
        assert not overlap, (p, q)
size_a = face_boxes(a.data)[0][2] - face_boxes(a.data)[0][0]
size_b = face_boxes(b.data)[0][2] - face_boxes(b.data)[0][0]
assert abs(size_b / size_a - 2.0) < 0.05, size_b / size_a
assert b.data.uv_layers.active.name == addon.SHARED_UV_NAME
assert uvs(b.data, "UVMap") == b_old
assert tuple(b.scale) == (2.0, 2.0, 2.0) and [tuple(v.co) for v in b.data.vertices] == b_verts
assert len(bpy.data.meshes) == 2 and a.select_get() and b.select_get()
print("PASS unwrap_selected_together", round(size_b / size_a, 3))
print("ALL_PASS")
