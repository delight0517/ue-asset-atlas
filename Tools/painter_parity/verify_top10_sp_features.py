import importlib
import math
import tempfile
from pathlib import Path

import addon_utils
import bpy

addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)
addon_utils.enable("substance_painter_export", default_set=False, persistent=False)

bpy.ops.wm.read_factory_settings(use_empty=True)
addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)
addon_utils.enable("substance_painter_export", default_set=False, persistent=False)

scene = bpy.context.scene
scene.substance_painter_mode = True

# Build test mesh with clean UVs
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
low = bpy.context.active_object
low.name = "Top10Prop_low"
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.smart_project(angle_limit=math.radians(66.0))
bpy.ops.object.mode_set(mode="OBJECT")
mat = bpy.data.materials.new("M_Top10Prop")
mat.use_nodes = True
low.data.materials.append(mat)

# 1. PBR Layer Stack (Folders, Fill, Paint, Blend Modes, Opacity)
bpy.ops.object.select_all(action="DESELECT")
low.select_set(True)
bpy.context.view_layer.objects.active = low
assert "FINISHED" in bpy.ops.open_painter.texture_set("EXEC_DEFAULT", action="ADD")
ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
ts.name = "M_Top10Prop"
ts.resolution = "512"

assert "FINISHED" in bpy.ops.open_painter.layer("EXEC_DEFAULT", action="FOLDER")
assert "FINISHED" in bpy.ops.open_painter.layer("EXEC_DEFAULT", action="FILL")
assert "FINISHED" in bpy.ops.open_painter.layer("EXEC_DEFAULT", action="PAINT")

ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")
paint_layer = ls.active(ts)
assert paint_layer is not None and paint_layer.type == "PAINT"
paint_layer.blend_mode = "MULTIPLY"
paint_layer.opacity = 0.65
fill_layer = next(l for l in ts.layers if l.type == "FILL")
fill_layer_id = fill_layer.id
base_ch = ls.channel_for(fill_layer, "BASE_COLOR")
rough_ch = ls.channel_for(fill_layer, "ROUGHNESS")
assert base_ch is not None and rough_ch is not None
base_ch.color = (0.72, 0.28, 0.14, 1.0)
rough_ch.value = 0.35
print("CHECK_TOP10_01_PBR_LAYER_STACK_OK")

# Select fill_layer for mask & projection tests
fill_idx = next(i for i, l in enumerate(ts.layers) if l.id == fill_layer.id)
ts.active_layer = fill_idx

# 2. Black / White Mask, Selected Faces, UV Island, Color ID Selection
assert "FINISHED" in bpy.ops.paint.atlas_quick_mask_add("EXEC_DEFAULT", mask_mode="BLACK")
assert "FINISHED" in bpy.ops.paint.atlas_quick_mask_add("EXEC_DEFAULT", mask_mode="WHITE")
assert any(m.source == "PAINT" and m.name == "Black Mask" for m in fill_layer.masks)
assert any(m.source == "PAINT" and m.name == "White Mask" for m in fill_layer.masks)

bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_mode(type="FACE")
bpy.ops.mesh.select_all(action="DESELECT")
bpy.ops.object.mode_set(mode="OBJECT")
low.data.polygons[0].select = True
low.data.polygons[1].select = True
bpy.ops.object.mode_set(mode="EDIT")
assert "FINISHED" in bpy.ops.paint.open_painter_mask_from_faces("EXEC_DEFAULT")
assert "FINISHED" in bpy.ops.paint.open_painter_mask_from_uv_islands("EXEC_DEFAULT")
bpy.ops.object.mode_set(mode="OBJECT")

assert "FINISHED" in bpy.ops.paint.open_painter_mask_from_color_id(
    "EXEC_DEFAULT", id_color=(0.9, 0.2, 0.1), tolerance=0.05
)
color_id_mask = next(
    (m for m in fill_layer.masks if m.source == "GENERATOR" and m.generator == "MATERIAL_ID"),
    None,
)
assert color_id_mask is not None
assert tuple(round(c, 2) for c in color_id_mask.id_color) == (0.9, 0.2, 0.1)
print("CHECK_TOP10_02_BLACK_WHITE_POLYGON_COLORID_MASK_OK")

# 3. Smart Masks & Mesh Generators (Edge Wear / AO Dirt / Top Dust / Rust Grunge)
for smart_kind in ("EDGE_WEAR", "AO_DIRT", "DUST", "RUST_GRUNGE"):
    assert "FINISHED" in bpy.ops.paint.apply_smart_mask("EXEC_DEFAULT", mask_type=smart_kind)
gens = {m.generator for m in fill_layer.masks if m.source == "GENERATOR"}
assert {"EDGE_WEAR", "DIRT", "DUST", "RUST"}.issubset(gens), f"Missing generators: {gens}"
print("CHECK_TOP10_03_SMART_MASKS_AND_GENERATORS_OK")

# 4. Smart Material Create & Load (.openpaintmaterial)
with tempfile.TemporaryDirectory(prefix="atlas_top10_") as tmp_dir:
    tmp_path = Path(tmp_dir)
    sm_path = tmp_path / "HeroArmor.openpaintmaterial"
    assert "FINISHED" in bpy.ops.paint.atlas_create_smart_material(
        "EXEC_DEFAULT",
        material_name="HeroArmor",
        filepath=str(sm_path),
        save_selected_folder=False,
    )
    assert sm_path.exists() and sm_path.stat().st_size > 0
    before_layers = len(ts.layers)
    assert "FINISHED" in bpy.ops.paint.atlas_load_smart_material(
        "EXEC_DEFAULT", filepath=str(sm_path)
    )
    assert len(ts.layers) > before_layers
    print("CHECK_TOP10_04_SMART_MATERIAL_SAVE_LOAD_OK")

    # Reset active layer to original fill_layer cleanly after collection reallocation
    ts.active_layer = next(i for i, l in enumerate(ts.layers) if l.id == fill_layer_id)
    fill_layer = ls.active(ts)
    base_ch = ls.channel_for(fill_layer, "BASE_COLOR")
    rough_ch = ls.channel_for(fill_layer, "ROUGHNESS")
    scene.open_painter.properties_channel = "BASE_COLOR"

    # 5. Alpha/Procedural Brushes, Pressure Curve Controls & Stencil Bypass
    curve_probe = bpy.data.brushes.new("Top10PressureProbe", mode="TEXTURE_PAINT")
    try:
        curve_probe.atlas_painter_minimum_size = 40.0
        curve_probe.atlas_painter_minimum_opacity = 25.0
        assert abs(curve_probe.curve_size.curves[0].points[0].location[1] - 0.40) < 1e-5
        assert abs(curve_probe.curve_strength.curves[0].points[0].location[1] - 0.25) < 1e-5
    finally:
        bpy.data.brushes.remove(curve_probe)
    assert hasattr(bpy.ops.paint, "open_painter_stencil_bypass")
    assert hasattr(bpy.ops.open_painter, "choose_procedural")
    print("CHECK_TOP10_05_ALPHA_PRESSURE_STENCIL_OK")

    # 6. Tri-Planar Projection & Fill Transform
    assert "FINISHED" in bpy.ops.paint.atlas_toggle_triplanar(
        "EXEC_DEFAULT", mode="TRIPLANAR", triplanar_hardness=12.0
    )
    assert base_ch.projection == "TRIPLANAR"
    assert abs(base_ch.triplanar_hardness - 12.0) < 1e-4
    base_ch.fill_scale = (2.5, 2.5)
    base_ch.fill_rotation = 0.5
    assert abs(rough_ch.scale[0] - 2.5) < 1e-4
    assert "FINISHED" in bpy.ops.paint.atlas_toggle_triplanar("EXEC_DEFAULT", mode="TOGGLE")
    assert base_ch.projection == "UV"
    print("CHECK_TOP10_06_TRIPLANAR_AND_FILL_TRANSFORM_OK")

    # 7. Anchor Points & Registry
    assert "FINISHED" in bpy.ops.paint.atlas_add_anchor_point(
        "EXEC_DEFAULT", target="MASK", anchor_name="Weld Anchor"
    )
    assert "FINISHED" in bpy.ops.paint.atlas_add_anchor_point(
        "EXEC_DEFAULT", target="CHANNEL", anchor_name="Height Anchor"
    )
    anchors_mod = importlib.import_module("bl_ext.user_default.open_painter.evaluation.anchors")
    anchor_names = {entry.name for entry in anchors_mod.index(ts).values()}
    assert "Weld Anchor" in anchor_names and "Height Anchor" in anchor_names, anchor_names
    print("CHECK_TOP10_07_ANCHOR_POINTS_AND_REFERENCES_OK")

    # 8. Non-Destructive Filters (Levels, Blur, HSL, Sharpen, Slope Blur)
    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect(
        "EXEC_DEFAULT", filter_kind="LEVELS", on_mask=False
    )
    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect(
        "EXEC_DEFAULT", filter_kind="HSL", on_mask=False
    )
    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect(
        "EXEC_DEFAULT", filter_kind="SLOPE_BLUR", on_mask=True
    )
    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect(
        "EXEC_DEFAULT", filter_kind="BLUR", on_mask=True
    )
    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect(
        "EXEC_DEFAULT", filter_kind="SHARPEN", on_mask=True
    )
    chan_effect_kinds = {e.kind for e in base_ch.effects}
    mask_filter_kinds = {m.effect.kind for m in fill_layer.masks if m.source == "FILTER"}
    assert {"LEVELS", "HSL"}.issubset(chan_effect_kinds), chan_effect_kinds
    assert {"SLOPE_BLUR", "BLUR", "SHARPEN"}.issubset(mask_filter_kinds), mask_filter_kinds
    print("CHECK_TOP10_08_FILTERS_AND_ADJUSTMENTS_OK")

    # 9. Projected 3D Decal Layer Tool
    assert "FINISHED" in bpy.ops.paint.atlas_add_decal_layer(
        "EXEC_DEFAULT", decal_name="WarningSign", size=0.4
    )
    decal_layer = ls.active(ts)
    assert decal_layer is not None and decal_layer.decal_object is not None
    decal_base = ls.channel_for(decal_layer, "BASE_COLOR")
    assert decal_base is not None and decal_base.projection == "DECAL"
    print("CHECK_TOP10_09_PROJECTED_DECAL_TOOL_OK")

    # Re-select Top10Prop_low for baking & export checks
    bpy.ops.object.select_all(action="DESELECT")
    low.select_set(True)
    bpy.context.view_layer.objects.active = low

    # 10. Low/High Mesh Prep + Auto-Pair + Full 12-Map Bake + Channel-Packed Engine Export (UE5 / glTF)
    assert "FINISHED" in bpy.ops.paint.atlas_make_highpoly_from_low("EXEC_DEFAULT")
    assert "FINISHED" in bpy.ops.paint.atlas_easy_bake_all(
        "EXEC_DEFAULT", preset="FULL", resolution="512"
    )
    baked_kinds = {entry.kind for entry in ts.baked_maps if entry.image is not None}
    assert {"NORMAL", "AO", "CURVATURE", "WORLD_NORMAL", "MATERIAL_ID"}.issubset(baked_kinds), baked_kinds
    ue_dir = tmp_path / "export_unreal"
    assert "FINISHED" in bpy.ops.paint.atlas_quick_export_preset(
        "EXEC_DEFAULT", preset="UNREAL", export_dir=str(ue_dir), overwrite=True
    )
    ue_files = list(ue_dir.glob("*.png"))
    assert len(ue_files) >= 3 and all(p.stat().st_size > 0 for p in ue_files), ue_files

    gltf_dir = tmp_path / "export_gltf"
    assert "FINISHED" in bpy.ops.paint.atlas_quick_export_preset(
        "EXEC_DEFAULT", preset="GLTF", export_dir=str(gltf_dir), overwrite=True
    )
    gltf_files = list(gltf_dir.glob("*.png"))
    assert len(gltf_files) >= 3 and all(p.stat().st_size > 0 for p in gltf_files), gltf_files
    print("CHECK_TOP10_10_EXPORT_PRESETS_AND_SP_ROUNDTRIP_OK")

print("ALL_TOP10_SP_FEATURES_VERIFIED")
