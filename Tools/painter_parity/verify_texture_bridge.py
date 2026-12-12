"""Headless acceptance for the texture bridge, run with Blender's --background --factory-startup.

    blender --background --factory-startup --python verify_texture_bridge.py -- <work dir>

Builds a two-slot test mesh, plays the part of Substance Painter (writes the maps and the
manifest with the plugin's own file-name rules), imports them back twice, then exports the
Unreal GLB and checks its material graph. Leaves <work dir>/unreal/AtlasBridgeTest.glb.
"""

import ast
import json
import os
import re
import struct
import sys

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "Integrations", "Blender"))
import substance_painter_export as bridge  # noqa: E402

WORK = sys.argv[sys.argv.index("--") + 1]
PAINTER_PLUGIN = os.path.join(ROOT, "Integrations", "SubstancePainter", "blender_live_link.py")


def load_painter_functions():
    """The plugin imports substance_painter at module level, so pull only its pure parts."""
    with open(PAINTER_PLUGIN, encoding="utf-8") as stream:
        tree = ast.parse(stream.read())
    wanted = {"_RGB", "_GRAY", "TEXTURE_MAPS", "BAKED_MAPS", "_set_key", "_output_map", "_sort_exported_files"}
    body = [
        node for node in tree.body
        if (isinstance(node, ast.FunctionDef) and node.name in wanted)
        or (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in wanted)
    ]
    scope = {"os": os, "re": re}
    exec(compile(ast.Module(body=body, type_ignores=[]), PAINTER_PLUGIN, "exec"), scope)
    return scope


def write_png(path, rgb):
    image = bpy.data.images.new("tmp", 64, 64, alpha=True)
    image.pixels.foreach_set([*rgb, 1.0] * (64 * 64))
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


def make_test_mesh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.active_object
    obj.name = "AtlasBridgeTest"
    # A material name that used to be misread as the Metallic channel.
    for name in ("Metal_Frame", "Painted_Wood"):
        obj.data.materials.append(bpy.data.materials.new(name))
    for polygon in obj.data.polygons:
        polygon.material_index = polygon.index % 2
    return obj


def main():
    os.makedirs(WORK, exist_ok=True)
    painter = load_painter_functions()
    for stem, channel in (
        ("Metal_Frame_Roughness", "roughness"),
        ("Metal_Frame_BaseColor", "base_color"),
        ("Color_Box_Normal", "normal"),
        ("Crate_mixed_ao", "ao"),
    ):
        assert bridge._classify_channel(stem) == channel, (stem, bridge._classify_channel(stem))
    print("CHECK_CHANNEL_NAMES_OK")

    bpy.utils.register_class(bridge.EXPORT_OT_atlas_unreal_glb)
    obj = make_test_mesh()

    colors = {
        "BaseColor": (0.7, 0.2, 0.1), "Roughness": (0.4, 0.4, 0.4), "Metallic": (1.0, 1.0, 1.0),
        "Normal": (0.5, 0.5, 1.0), "AO": (0.9, 0.9, 0.9), "Height": (0.5, 0.5, 0.5),
        "Emissive": (0.0, 0.2, 0.0), "mesh_AO": (0.8, 0.8, 0.8),
    }
    tex_dir = os.path.join(WORK, "textures_from_painter")
    os.makedirs(tex_dir, exist_ok=True)
    texture_sets = []
    for material in obj.data.materials:
        files = []
        for suffix, rgb in colors.items():
            files.append(os.path.join(tex_dir, f"{material.name}_{suffix}.png"))
            write_png(files[-1], rgb)
        channels, mesh_maps = painter["_sort_exported_files"](files)
        assert len(channels) == 7 and list(mesh_maps) == ["AO"], (channels, mesh_maps)
        texture_sets.append({"name": material.name, "channels": channels, "mesh_maps": mesh_maps})
    print("CHECK_PAINTER_FILE_SORTING_OK")

    manifest = os.path.join(tex_dir, "sp_roundtrip_manifest.json")
    with open(manifest, "w", encoding="utf-8") as stream:
        json.dump(
            {"normal_format": "OpenGL", "normal_includes_height": True, "texture_sets": texture_sets}, stream
        )

    for _round in range(2):
        ok, message = bridge._import_painter_object_into_scene("", tex_dir, "AtlasBridgeTest")
        assert ok, message
    assert [o.name for o in bpy.context.scene.objects] == ["AtlasBridgeTest"]
    assert [m.name for m in obj.data.materials] == ["Metal_Frame", "Painted_Wood"]
    for material in obj.data.materials:
        nodes = material.node_tree.nodes
        bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
        for socket in ("Base Color", "Metallic", "Roughness", "Normal", "Emission Color"):
            assert bsdf.inputs[socket].is_linked, (material.name, socket)
        assert not any(n.type == "BUMP" for n in nodes), "height must not be applied twice"
        for node in (n for n in nodes if n.type == "TEX_IMAGE"):
            expected = "sRGB" if re.search(r"_(BaseColor|Emissive)", node.image.name) else "Non-Color"
            assert node.image.colorspace_settings.name == expected, node.image.name
    print("CHECK_PAINTER_TO_BLENDER_OK")

    before = {m.name: len(m.node_tree.nodes) for m in obj.data.materials}
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    assert "FINISHED" in bpy.ops.export_scene.atlas_unreal_glb(export_dir_override=WORK)
    assert {m.name: len(m.node_tree.nodes) for m in obj.data.materials} == before
    assert not [m.name for m in bpy.data.materials if "~atlas" in m.name]

    glb = os.path.join(WORK, "unreal", "AtlasBridgeTest.glb")
    with open(glb, "rb") as stream:
        data = stream.read()
    gltf = json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]])
    assert sorted(m["name"] for m in gltf["materials"]) == ["Metal_Frame", "Painted_Wood"]
    for material in gltf["materials"]:
        pbr = material["pbrMetallicRoughness"]
        assert "baseColorTexture" in pbr and "metallicRoughnessTexture" in pbr, material
        assert "normalTexture" in material and "occlusionTexture" in material, material
        assert "emissiveTexture" in material, material
    print("CHECK_BLENDER_TO_GLB_OK", glb)
    print("ALL_TEXTURE_BRIDGE_CHECKS_PASSED")


main()
