"""Headless acceptance for Send to Painter's pre-send checks and combined-set export.

    blender --background --factory-startup --python-exit-code 1 --python verify_send_preflight.py -- <work dir>

Painter itself and Atlas's baker are not run: the baker is replaced by a stand-in operator
and Painter's returned maps by small PNGs.
"""

import json
import os
import re
import sys
from types import SimpleNamespace

import bpy
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "Integrations", "Blender"))
import substance_painter_export as bridge  # noqa: E402

WORK = os.path.abspath(sys.argv[sys.argv.index("--") + 1])


def quad(name, offset_u, materials):
    """Two quads side by side, one per material, with UVs that do not overlap."""
    mesh = bpy.data.meshes.new(name)
    verts = [(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), (1, 1, 0), (2, 1, 0)]
    mesh.from_pydata(verts, [], [(0, 1, 4, 3), (1, 2, 5, 4)])
    uv = mesh.uv_layers.new(name="UVMap")
    corners = [(0, 0), (0.4, 0), (0.4, 0.4), (0, 0.4)]
    for polygon in mesh.polygons:
        for k, loop in enumerate(polygon.loop_indices):
            u, v = corners[k]
            uv.uv[loop].vector = (u + polygon.index * offset_u, v)
    for material in materials:
        mesh.materials.append(material)
    for polygon in mesh.polygons:
        polygon.material_index = polygon.index
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def select_only(*objects):
    for obj in bpy.context.scene.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.context.view_layer.update()


def fbx_objects(path):
    before = set(bpy.data.objects)
    mats = set(bpy.data.materials)
    bpy.ops.import_scene.fbx(filepath=path)
    bpy.context.view_layer.update()
    found = []
    for obj in set(bpy.data.objects) - before:
        points = [obj.matrix_world @ v.co for v in obj.data.vertices]
        matrix = obj.matrix_world.to_3x3()
        normal = (matrix.inverted_safe().transposed() @ obj.data.polygons[0].normal).normalized()
        found.append({
            # The import renames clashes with the originals still in this scene: drop ".001".
            "name": re.sub(r"\.\d{3}$", "", obj.name),
            "materials": [re.sub(r"\.\d{3}$", "", m.name) for m in obj.data.materials],
            "min": Vector([min(p[i] for p in points) for i in range(3)]),
            "max": Vector([max(p[i] for p in points) for i in range(3)]),
            "normal": normal,
        })
        bpy.data.objects.remove(obj)
    for material in set(bpy.data.materials) - mats:
        bpy.data.materials.remove(material)
    return sorted(found, key=lambda o: o["name"])


def send(**kwargs):
    result = bpy.ops.export_scene.substance_painter(
        "EXEC_DEFAULT", launch_painter=False, export_dir_override=WORK, **kwargs
    )
    assert "FINISHED" in result, result


def names():
    return (
        sorted(o.name for o in bpy.data.objects),
        sorted(m.name for m in bpy.data.meshes),
        sorted(m.name for m in bpy.data.materials),
    )


def main():
    os.makedirs(WORK, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.utils.register_class(bridge.EXPORT_OT_substance_painter)
    metal = bpy.data.materials.new("Metal_Frame")
    wood = bpy.data.materials.new("Painted_Wood")

    obj = quad("Preflight", 0.5, [metal, wood])
    select_only(obj)
    assert bridge._transform_issues(bpy.context, [obj]) == []
    assert bridge._bake_issues(bpy.context, [obj]) == []
    assert not bridge._materials_overlap_in_uv([obj])
    overlapping = quad("Overlap", 0.0, [metal, wood])
    bpy.context.view_layer.update()
    assert bridge._materials_overlap_in_uv([overlapping])
    bpy.data.objects.remove(overlapping)
    bpy.data.meshes.remove(bpy.data.meshes["Overlap"])
    print("CHECK_UV_OVERLAP_OK")

    obj.scale = (-2.0, 1.0, 1.0)
    bpy.context.view_layer.update()
    assert "음수 스케일" in bridge._transform_issues(bpy.context, [obj])[0]
    obj.scale = (2.0, 1.0, 1.0)
    obj.rotation_euler = (0.0, 0.0, 1.5707963)
    bpy.context.view_layer.update()
    message = bridge._transform_issues(bpy.context, [obj])[0]
    assert "스케일 2.000" in message and "회전 90.0" in message, message
    print("CHECK_TRANSFORM_DETECTION_OK")

    fbx = os.path.join(WORK, "Preflight.fbx")
    for scale in ((2.0, 1.0, 1.0), (-2.0, 1.0, 1.0)):
        obj.scale = scale
        select_only(obj)
        before = names(), [tuple(v.co) for v in obj.data.vertices], tuple(obj.scale)
        world = [obj.matrix_world @ v.co for v in obj.data.vertices]
        normal = (obj.matrix_world.to_3x3().inverted().transposed() @ obj.data.polygons[0].normal).normalized()
        send(preflight_action="FIX")
        after = names(), [tuple(v.co) for v in obj.data.vertices], tuple(obj.scale)
        assert before == after, (before, after)
        [exported] = fbx_objects(fbx)
        assert exported["name"] == "Preflight", exported
        for axis in range(3):
            assert abs(exported["min"][axis] - min(p[axis] for p in world)) < 1e-3, (scale, exported)
            assert abs(exported["max"][axis] - max(p[axis] for p in world)) < 1e-3, (scale, exported)
        assert exported["normal"].dot(normal) > 0.99, (scale, exported["normal"], normal)
    print("CHECK_APPLY_ON_COPY_OK")

    obj.scale = (1.0, 1.0, 1.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    select_only(obj)
    before = names()
    send(material_layout="PARTS")
    assert names() == before
    parts = fbx_objects(fbx)
    assert [p["name"] for p in parts] == ["Metal_Frame", "Painted_Wood"], parts
    assert all(p["materials"] == ["Preflight"] for p in parts), parts
    with open(os.path.join(WORK, "bridge_session.json"), encoding="utf-8") as stream:
        assert json.load(stream)["material_slots"] == ["Preflight"]
    state = bridge._read_send_state(WORK)
    assert state["merged_sets"] == {"preflight": ["Metal_Frame", "Painted_Wood"]}, state
    assert state["layouts"] == {"Preflight": "PARTS"}, state
    print("CHECK_PARTS_EXPORT_OK")

    tex_dir = os.path.join(WORK, "textures_from_painter", "Preflight")
    os.makedirs(tex_dir, exist_ok=True)
    png = os.path.join(tex_dir, "Preflight_BaseColor.png")
    image = bpy.data.images.new("tmp", 8, 8)
    image.filepath_raw, image.file_format = png, "PNG"
    image.save()
    bpy.data.images.remove(image)
    manifest = os.path.join(tex_dir, "sp_roundtrip_manifest.json")
    with open(manifest, "w", encoding="utf-8") as stream:
        json.dump({"texture_sets": [{"name": "Preflight", "channels": {"base_color": png}}]}, stream)
    ok, text = bridge._import_painter_object_into_scene("", tex_dir, "Preflight")
    assert ok, text
    assert [o.name for o in bpy.context.scene.objects] == ["Preflight"]
    assert [m.name for m in obj.data.materials] == ["Metal_Frame", "Painted_Wood"]
    for material in obj.data.materials:
        bsdf = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        assert bsdf.inputs["Base Color"].is_linked, material.name
    print("CHECK_PARTS_ROUND_TRIP_OK")

    # A dropped .spp needs no selected target: its manifest links the source FBX and baked maps.
    spp_dir = os.path.join(WORK, "spp_drop_case")
    os.makedirs(spp_dir, exist_ok=True)
    spp_path = os.path.join(spp_dir, "Preflight.spp")
    with open(spp_path, "wb") as stream:
        stream.write(b"synthetic spp identity")
    spp_manifest = os.path.join(spp_dir, "sp_roundtrip_manifest.json")
    with open(spp_manifest, "w", encoding="utf-8") as stream:
        json.dump({
            "spp_path": spp_path,
            "mesh_path": fbx,
            "object_name": "PreflightFromSPP",
            "export_dir": tex_dir,
            "texture_sets": [{"name": "SyntheticNoExistingSet", "channels": {"base_color": png}}],
        }, stream)
    assert bridge._find_matching_spp_manifest(spp_path, spp_dir) == spp_manifest
    before_drop = set(bpy.context.scene.objects)
    ok, message = bridge._import_spp_manifest_to_scene(spp_path, spp_manifest, tex_dir)
    assert ok, message
    imported = [obj for obj in bpy.context.scene.objects if obj not in before_drop and obj.type == "MESH"]
    assert imported, f"{message}; before={[o.name for o in before_drop]}, after={[o.name for o in bpy.context.scene.objects]}"
    assert all(any(mat and mat.node_tree for mat in obj.data.materials) for obj in imported), imported
    assert bridge.FILEHANDLER_FH_substance_painter.poll_drop(
        SimpleNamespace(area=SimpleNamespace(type="VIEW_3D"), active_object=None)
    ), "dropping .spp must not require a selected mesh"
    wrong_spp = os.path.join(spp_dir, "OtherProject.spp")
    with open(wrong_spp, "wb") as stream:
        stream.write(b"different project")
    ok, message = bridge._import_spp_manifest_to_scene(wrong_spp, spp_manifest, tex_dir)
    assert not ok and "different project" in message, message
    print("CHECK_SPP_DROP_IMPORT_WITHOUT_SELECTION_AND_PROJECT_GUARD_OK")

    select_only(obj)  # importing the FBX above deselected it
    send(material_layout="SETS")
    assert bridge._read_send_state(WORK)["merged_sets"] == {}
    print("CHECK_SETS_EXPORT_CLEARS_MERGE_OK")

    high = quad("Preflight_high", 0.5, [metal, wood])
    select_only(obj)
    [(target, message)] = bridge._bake_issues(bpy.context, [obj])
    assert target == obj and "Preflight_high" in message, message
    high.hide_set(True)
    high.scale = (3.0, 3.0, 3.0)
    bpy.context.view_layer.update()
    send(preflight_action="FIX")
    assert high.name == "Preflight_high" and high.hide_get() and tuple(high.scale) == (3.0, 3.0, 3.0)
    [exported] = fbx_objects(os.path.join(WORK, "Preflight_high.fbx"))
    assert exported["name"] == "Preflight_high" and abs(exported["max"].x - 6.0) < 1e-3, exported
    print("CHECK_BAKE_DETECTION_AND_HIGH_OK")

    # Stand-in for Atlas's baker, so the "bake then send" path is exercised.
    baked = []

    class FakeBake(bpy.types.Operator):
        bl_idname = "paint.atlas_easy_bake_all"
        bl_label = "fake bake"
        preset: bpy.props.StringProperty()
        resolution: bpy.props.StringProperty()

        def execute(self, context):
            baked.append(context.active_object.name)
            return {"FINISHED"}

    bpy.utils.register_class(FakeBake)
    bpy.types.Scene.open_painter = bpy.props.StringProperty()
    try:
        # The stand-in bakes nothing, so the check still fails and nothing may be sent.
        select_only(obj)
        os.remove(fbx)
        try:
            send(preflight_action="FIX")
        except (RuntimeError, AssertionError) as exc:
            assert "베이크" in str(exc), exc
        else:
            raise AssertionError("an unfinished bake must cancel the send")
        assert baked == ["Preflight"] and not os.path.exists(fbx)
        send(preflight_action="AS_IS")
        assert baked == ["Preflight"] and os.path.exists(fbx)
    finally:
        del bpy.types.Scene.open_painter
        bpy.utils.unregister_class(FakeBake)
    print("CHECK_BAKE_FAILURE_BLOCKS_SEND_OK")
    check_dialog(obj)
    print("CHECK_DIALOG_DECISIONS_OK")
    print("ALL_SEND_PREFLIGHT_CHECKS_PASSED")


def check_dialog(obj):
    """A background Blender cannot open the dialog, so run invoke/draw on stand-ins."""
    labels, props = [], []

    class Layout:
        def label(self, text="", **_):
            labels.append(text)

        def prop(self, _data, name, **_):
            props.append(name)

        def box(self):
            return self

        def separator(self):
            pass

    operator = SimpleNamespace(launch_painter=False, export_dir_override=WORK, execute=lambda _c: "SENT")
    window_manager = SimpleNamespace(invoke_props_dialog=lambda *_a, **_k: "ASKED")
    context = SimpleNamespace(
        window_manager=window_manager, view_layer=bpy.context.view_layer, scene=bpy.context.scene,
        selected_objects=[obj], active_object=obj,
    )
    invoke = bridge.EXPORT_OT_substance_painter.invoke
    obj.scale = (2.0, 1.0, 1.0)
    assert invoke(operator, context, None) == "ASKED"
    assert operator.preflight_action == "FIX" and operator.material_layout == "SETS", vars(operator)
    operator.layout = Layout()
    bridge.EXPORT_OT_substance_painter.draw(operator, context)
    assert "적용(apply) / 베이크(bake)해서 보내시겠습니까?" in labels, labels
    assert props == ["preflight_action", "material_layout"], props
    obj.scale = (1.0, 1.0, 1.0)
    bpy.data.objects.remove(bpy.data.objects["Preflight_high"])
    obj.data.materials[1] = obj.data.materials[0]
    assert invoke(operator, context, None) == "SENT", "nothing to decide: no dialog"


main()
