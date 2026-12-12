"""Unreal Engine 5 Stylized Painterly Importer & Master Material Builder.

Imports a Blender-exported stylized painterly bundle (FBX + _BC/_N/_M textures +
stylized_shader_manifest.json) into UE5, builds the lightweight Master Material
/Game/AtlasStylized/M_Atlas_StylizedPainterly (with Voronoi-baked painterly normals
and Fresnel x EdgeNoise Masked Opacity Breakup), creates a Material Instance, and
assigns it to the imported StaticMesh.
"""

from __future__ import annotations

import json
import os


MASTER_MATERIAL_PATH = "/Game/AtlasStylized"
MASTER_MATERIAL_NAME_LIT = "M_Atlas_StylizedPainterly"
MASTER_MATERIAL_NAME_UNLIT = "M_Atlas_StylizedPainterly_Unlit"


def load_manifest(manifest_path: str) -> dict:
    """Load and validate stylized_shader_manifest.json."""
    with open(manifest_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("schema") != "atlas.stylized.painterly.v1":
        raise ValueError(f"Unsupported manifest schema: {data.get('schema')}")
    return data


def ensure_master_material(lighting_mode: str = "LIT"):
    """Create or return Lit or Unlit Master Material in /Game/AtlasStylized/."""
    import unreal

    is_unlit = str(lighting_mode).upper() == "UNLIT"
    mat_name = MASTER_MATERIAL_NAME_UNLIT if is_unlit else MASTER_MATERIAL_NAME_LIT
    full_path = f"{MASTER_MATERIAL_PATH}/{mat_name}"
    if unreal.EditorAssetLibrary.does_asset_exist(full_path):
        return unreal.EditorAssetLibrary.load_asset(full_path)

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    mat_factory = unreal.MaterialFactoryNew()
    mat = asset_tools.create_asset(
        mat_name, MASTER_MATERIAL_PATH, unreal.Material, mat_factory
    )
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    mat.set_editor_property(
        "shading_model",
        unreal.MaterialShadingModel.MSM_UNLIT if is_unlit else unreal.MaterialShadingModel.MSM_DEFAULT_LIT,
    )
    mat.set_editor_property("two_sided", True)

    mel = unreal.MaterialEditingLibrary

    # Base Color (_BC) * AO (_M.B)
    tex_bc = mel.create_material_expression(
        mat, unreal.MaterialExpressionTextureSampleParameter2D, -520, -220
    )
    tex_bc.set_editor_property("parameter_name", "BaseColorMap")

    tex_m = mel.create_material_expression(
        mat, unreal.MaterialExpressionTextureSampleParameter2D, -520, 260
    )
    tex_m.set_editor_property("parameter_name", "PackedMaskMap")
    tex_m.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)

    ao_lerp = mel.create_material_expression(mat, unreal.MaterialExpressionLinearInterpolate, -220, -140)
    ao_lerp.set_editor_property("const_a", 0.55)
    ao_lerp.set_editor_property("const_b", 1.0)
    mel.connect_material_expressions(tex_m, "B", ao_lerp, "Alpha")

    bc_mult = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -40, -200)
    mel.connect_material_expressions(tex_bc, "RGB", bc_mult, "A")
    mel.connect_material_expressions(ao_lerp, "", bc_mult, "B")

    if is_unlit:
        mel.connect_material_property(bc_mult, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    else:
        mel.connect_material_property(bc_mult, "", unreal.MaterialProperty.MP_BASE_COLOR)

        # Painterly Normal (_N) for real-time UE5 lighting
        tex_n = mel.create_material_expression(
            mat, unreal.MaterialExpressionTextureSampleParameter2D, -520, 20
        )
        tex_n.set_editor_property("parameter_name", "NormalMap")
        tex_n.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(tex_n, "RGB", unreal.MaterialProperty.MP_NORMAL)

        # Matte Roughness
        rough_param = mel.create_material_expression(
            mat, unreal.MaterialExpressionScalarParameter, -220, 40
        )
        rough_param.set_editor_property("parameter_name", "Roughness")
        rough_param.set_editor_property("default_value", 0.85)
        mel.connect_material_property(rough_param, "", unreal.MaterialProperty.MP_ROUGHNESS)

    # Edge Breakup: 1.0 - (Fresnel * EdgeNoise_G) -> OpacityMask
    fresnel_exp = mel.create_material_expression(
        mat, unreal.MaterialExpressionScalarParameter, -760, 440
    )
    fresnel_exp.set_editor_property("parameter_name", "EdgeFresnelExponent")
    fresnel_exp.set_editor_property("default_value", 3.2)

    fresnel = mel.create_material_expression(mat, unreal.MaterialExpressionFresnel, -520, 480)
    fresnel.set_editor_property("base_reflect_fraction", 0.0)
    mel.connect_material_expressions(fresnel_exp, "", fresnel, "ExponentIn")

    edge_mult = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -300, 380)
    mel.connect_material_expressions(fresnel, "", edge_mult, "A")
    mel.connect_material_expressions(tex_m, "G", edge_mult, "B")

    edge_inv = mel.create_material_expression(mat, unreal.MaterialExpressionOneMinus, -140, 380)
    mel.connect_material_expressions(edge_mult, "", edge_inv, "")

    edge_thresh = mel.create_material_expression(
        mat, unreal.MaterialExpressionScalarParameter, -300, 540
    )
    edge_thresh.set_editor_property("parameter_name", "EdgeBreakupThreshold")
    edge_thresh.set_editor_property("default_value", 0.55)

    # Shift mask around threshold so Masked clip (0.333) matches Blender threshold
    mask_bias = mel.create_material_expression(mat, unreal.MaterialExpressionSubtract, 20, 420)
    mel.connect_material_expressions(edge_inv, "", mask_bias, "A")
    mel.connect_material_expressions(edge_thresh, "", mask_bias, "B")

    mask_add = mel.create_material_expression(mat, unreal.MaterialExpressionAdd, 160, 420)
    mask_add.set_editor_property("const_b", 0.5)
    mel.connect_material_expressions(mask_bias, "", mask_add, "A")
    mel.connect_material_property(mask_add, "", unreal.MaterialProperty.MP_OPACITY_MASK)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_asset(full_path)
    return mat


def _import_asset_file(source_file: str, dest_path: str, asset_name: str, is_mesh: bool = False):
    import unreal

    task = unreal.AssetImportTask()
    task.filename = source_file
    task.destination_path = dest_path
    task.destination_name = asset_name
    task.replace_existing = True
    task.automated = True
    task.save = True
    if is_mesh:
        opts = unreal.FbxImportUI()
        opts.import_mesh = True
        opts.import_textures = False
        opts.import_materials = False
        opts.import_as_skeletal = False
        opts.static_mesh_import_data.combine_meshes = True
        task.options = opts
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    imported = task.get_editor_property("imported_object_paths")
    return imported[0] if imported else None


def import_stylized_bundle(
    manifest_path: str,
    dest_root: str = "/Game/AtlasStylized",
    lighting_mode: str | None = None,
) -> dict:
    """Import FBX + _BC/_N/_M textures + build Master Material (Lit or Unlit) & Material Instance in UE5."""
    import unreal

    manifest = load_manifest(manifest_path)
    asset_name = manifest["asset_name"]
    dest_dir = f"{dest_root}/{asset_name}"
    mode = lighting_mode or manifest.get("unreal_material", {}).get("lighting_mode", "LIT")
    master_mat = ensure_master_material(mode)

    tex_cfg = manifest.get("textures", {})
    bc_asset = _import_asset_file(tex_cfg["base_color"], dest_dir, f"T_{asset_name}_BC")
    n_asset = _import_asset_file(tex_cfg["normal"], dest_dir, f"T_{asset_name}_N")
    m_asset = _import_asset_file(tex_cfg["packed_mask"], dest_dir, f"T_{asset_name}_M")

    for path_str, is_normal, srgb in (
        (n_asset, True, False),
        (m_asset, False, False),
    ):
        if path_str:
            tex = unreal.EditorAssetLibrary.load_asset(path_str)
            if tex is not None:
                tex.set_editor_property("srgb", srgb)
                if is_normal:
                    tex.set_editor_property(
                        "compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP
                    )
                unreal.EditorAssetLibrary.save_asset(path_str)

    # Create MaterialInstanceConstant
    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    mi_name = f"MI_{asset_name}"
    mi_path = f"{dest_dir}/{mi_name}"
    if unreal.EditorAssetLibrary.does_asset_exist(mi_path):
        mi = unreal.EditorAssetLibrary.load_asset(mi_path)
    else:
        mi_factory = unreal.MaterialInstanceConstantFactoryNew()
        mi = asset_tools.create_asset(mi_name, dest_dir, unreal.MaterialInstanceConstant, mi_factory)

    mel = unreal.MaterialEditingLibrary
    mel.set_material_instance_parent(mi, master_mat)
    if bc_asset:
        mel.set_material_instance_texture_parameter_value(
            mi, "BaseColorMap", unreal.EditorAssetLibrary.load_asset(bc_asset)
        )
    if n_asset:
        mel.set_material_instance_texture_parameter_value(
            mi, "NormalMap", unreal.EditorAssetLibrary.load_asset(n_asset)
        )
    if m_asset:
        mel.set_material_instance_texture_parameter_value(
            mi, "PackedMaskMap", unreal.EditorAssetLibrary.load_asset(m_asset)
        )

    ue_cfg = manifest.get("unreal_material", {})
    mel.set_material_instance_scalar_parameter_value(
        mi, "EdgeBreakupThreshold", float(ue_cfg.get("edge_breakup_threshold", 0.55))
    )
    mel.set_material_instance_scalar_parameter_value(
        mi, "EdgeFresnelExponent", float(ue_cfg.get("edge_fresnel_exponent", 3.2))
    )
    mel.update_material_instance(mi)
    unreal.EditorAssetLibrary.save_asset(mi_path)

    mesh_asset = None
    fbx_path = manifest.get("fbx_path", "")
    if fbx_path and os.path.exists(fbx_path):
        mesh_asset = _import_asset_file(fbx_path, dest_dir, f"SM_{asset_name}", is_mesh=True)
        if mesh_asset:
            sm = unreal.EditorAssetLibrary.load_asset(mesh_asset)
            if sm is not None:
                sm.set_material(0, mi)
                unreal.EditorAssetLibrary.save_asset(mesh_asset)

    return {
        "master_material": master_mat.get_path_name(),
        "lighting_mode": mode,
        "material_instance": mi_path,
        "static_mesh": mesh_asset,
        "textures": {"BC": bc_asset, "N": n_asset, "M": m_asset},
    }
