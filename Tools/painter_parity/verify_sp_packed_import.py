"""Headless check: Substance 3D Painter packed exports wire onto a Principled BSDF.

Run: blender --background --factory-startup --python Tools/painter_parity/verify_sp_packed_import.py
(or any Python with the `bpy` module).
"""
import os
import sys
import tempfile

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "Integrations", "Blender"))
import substance_painter_export as spe  # noqa: E402


def write_png(folder, name):
    img = bpy.data.images.new(name, 4, 4, alpha=True)
    path = os.path.join(folder, name + ".png")
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    return path


def source_of(bsdf, socket):
    link = bsdf.inputs[socket].links[0] if bsdf.inputs[socket].is_linked else None
    return (link.from_node.bl_idname, link.from_socket.name) if link else None


def bsdf_of(mat):
    return next(n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")


def check(cond, label):
    print(("OK   " if cond else "FAIL ") + label)
    return cond


ok = True
with tempfile.TemporaryDirectory() as tmp:
    ue = os.path.join(tmp, "ue"); os.mkdir(ue)
    for n in ("Crate_Wood_BaseColor", "Crate_Wood_OcclusionRoughnessMetallic", "Crate_Wood_Normal_DirectX"):
        write_png(ue, n)
    maps = spe._find_pbr_maps([ue])
    ok &= check(set(maps) == {"base_color", "orm", "normal"}, f"UE packed preset classified {sorted(maps)}")
    mat = bpy.data.materials.new("ue")
    spe._apply_pbr_to_material(mat, maps)
    b = bsdf_of(mat)
    ok &= check(source_of(b, "Roughness") == ("ShaderNodeSeparateColor", "Green"), "ORM green -> Roughness")
    ok &= check(source_of(b, "Metallic") == ("ShaderNodeSeparateColor", "Blue"), "ORM blue -> Metallic")
    ok &= check(source_of(b, "Base Color") == ("ShaderNodeMix", "Result"), "ORM red AO multiplies Base Color")
    ok &= check('"DirectX"' in mat["atlas_pbr_maps"], "Normal_DirectX name sets DirectX")
    ok &= check(spe._normal_format_from_name("a_Normal_DirectX_toGL.png", "DirectX") == "OpenGL",
                "converted _toGL copy is not flipped twice")

    unity = os.path.join(tmp, "unity"); os.mkdir(unity)
    for n in ("Crate_Wood_BaseMap", "Crate_Wood_MetallicSmoothness", "Crate_Wood_Normal"):
        write_png(unity, n)
    maps = spe._find_pbr_maps([unity])
    ok &= check(set(maps) == {"base_color", "metallic_smoothness", "normal"}, f"Unity preset classified {sorted(maps)}")
    mat = bpy.data.materials.new("unity")
    spe._apply_pbr_to_material(mat, maps)
    b = bsdf_of(mat)
    ok &= check(source_of(b, "Metallic") == ("ShaderNodeSeparateColor", "Red"), "MetallicSmoothness red -> Metallic")
    ok &= check(source_of(b, "Roughness") == ("ShaderNodeMath", "Value"), "1 - smoothness alpha -> Roughness")

    split = os.path.join(tmp, "split"); os.mkdir(split)
    for n in ("Crate_Wood_BaseColor", "Crate_Wood_Roughness", "Crate_Wood_Metallic", "Crate_Wood_ORM"):
        write_png(split, n)
    maps = spe._find_pbr_maps([split])
    mat = bpy.data.materials.new("split")
    spe._apply_pbr_to_material(mat, maps)
    b = bsdf_of(mat)
    ok &= check(source_of(b, "Roughness") == ("ShaderNodeTexImage", "Color"), "separate Roughness wins over packed")

    mat = bpy.data.materials.new("gltf")
    spe._apply_pbr_to_material(mat, spe._find_pbr_maps([ue]), for_gltf=True)
    groups = [n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeGroup"]
    ok &= check(bool(groups) and groups[0].inputs["Occlusion"].is_linked, "glTF build routes packed AO to Occlusion")

print("SP_PACKED_IMPORT_OK" if ok else "SP_PACKED_IMPORT_FAILED")
sys.exit(0 if ok else 1)
