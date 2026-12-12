import ast
import importlib
import os
import math
import bpy
import addon_utils

# 1. Enable both add-ons, then replace only the tested source functions without re-registering RNA classes.
addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)

def load_canonical_selector_functions(spm):
    source = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender", "substance_painter_mode.py"))
    source_tree = ast.parse(open(source, encoding="utf-8").read())
    wanted = {
        "_SUBSTANCE_2D_BAKED_MAP_KINDS",
        "_SUBSTANCE_2D_MAP_MODES",
        "_open_painter_baked_2d_image",
        "_apply_substance_view_mode",
    }
    nodes = []
    for node in source_tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in wanted
            for target in node.targets
        ):
            nodes.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in wanted:
            nodes.append(node)
    assert len(nodes) == len(wanted), "Canonical selector functions/constants are missing"
    exec(compile(ast.Module(body=nodes, type_ignores=[]), source, "exec"), spm.__dict__)

load_canonical_selector_functions(importlib.import_module("substance_painter_mode"))

assert hasattr(bpy.types.Scene, "open_painter"), "open_painter missing"
assert hasattr(bpy.types.Scene, "substance_painter_mode"), "substance_painter_mode missing"
curve_probe = bpy.data.brushes.new("AtlasPainterCurveProbe", mode="TEXTURE_PAINT")
try:
    curve_probe.atlas_painter_minimum_size = 37.0
    curve_probe.atlas_painter_minimum_opacity = 23.0
    assert abs(curve_probe.curve_size.curves[0].points[0].location[1] - 0.37) < 1e-5
    assert abs(curve_probe.curve_strength.curves[0].points[0].location[1] - 0.23) < 1e-5
finally:
    bpy.data.brushes.remove(curve_probe)
print("CHECK_1B_BRUSH_PRESSURE_CURVE_CONTROLS_OK")
print("CHECK_1_REGISTER_OK")

# Clear default scene
bpy.ops.wm.read_factory_settings(use_empty=True)
addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)
load_canonical_selector_functions(importlib.import_module("substance_painter_mode"))

scene = bpy.context.scene

def make_uv_cube(name, size=1.0, subdivisions=0, loc=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0))
    bpy.ops.object.mode_set(mode="OBJECT")
    if subdivisions > 0:
        mod = obj.modifiers.new("Sub", "SUBSURF")
        mod.levels = subdivisions
        mod.render_levels = subdivisions
        bpy.ops.object.modifier_apply(modifier=mod.name)
    mat = bpy.data.materials.new(f"{name}_Mat")
    mat.use_nodes = True
    obj.data.materials.append(mat)
    return obj

low = make_uv_cube("TestProp_low", size=1.0)
high = make_uv_cube("TestProp_high", size=1.04, subdivisions=2)

# 2. Create Open Painter Texture Set + Fill & Paint layers + blend/opacity
bpy.ops.object.select_all(action="DESELECT")
low.select_set(True)
bpy.context.view_layer.objects.active = low

bpy.ops.open_painter.texture_set(action="ADD")
ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
ts.name = "M_TestProp"
ts.resolution = "512"

bpy.ops.open_painter.layer(action="FILL")
bpy.ops.open_painter.layer(action="PAINT")
ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")
active_layer = ls.active(ts)
assert active_layer is not None and active_layer.type == "PAINT"
active_layer.blend_mode = "MULTIPLY"
active_layer.opacity = 0.75
assert active_layer.blend_mode == "MULTIPLY"
assert abs(active_layer.opacity - 0.75) < 1e-5
print("CHECK_2_LAYERS_OK")

# 3. Native Open Painter Quick Mask (Y -> U -> I -> Y)
import substance_painter_mode as spm
op_editor = importlib.import_module("bl_ext.user_default.open_painter.ui.editor")
win = bpy.context.window
area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
op_editor.mount(win, area)
assert spm._open_painter_area_registered(area)

with bpy.context.temp_override(window=win, screen=win.screen, area=area):
    ok, msg = spm._op_quick_mask_handle(bpy.context, "Y")
    assert ok, f"QM Y create failed: {msg}"
    assert scene.open_painter.paint_mask is True
    qm_id = scene.open_painter.paint_mask_id
    qm = next(m for m in active_layer.masks if m.id == qm_id)
    assert qm.name == spm._OP_QUICK_MASK_NAME
    assert low.mode == "TEXTURE_PAINT"

    ok, msg = spm._op_quick_mask_handle(bpy.context, "U")
    assert ok and scene.open_painter.paint_mask is False, f"QM U exit failed: {msg}"

    ok, msg = spm._op_quick_mask_handle(bpy.context, "U")
    assert ok and scene.open_painter.paint_mask is True, f"QM U resume failed: {msg}"

    ok, msg = spm._op_quick_mask_handle(bpy.context, "I")
    assert ok and qm.invert is True, f"QM I invert on failed: {msg}"

    ok, msg = spm._op_quick_mask_handle(bpy.context, "I")
    assert ok and qm.invert is False, f"QM I invert off failed: {msg}"

    # Verify brush_bridge.draw RNA safety while painting mask
    class _LayoutStub:
        def __init__(self):
            self.props_checked = 0
            self.props_drawn = []
        def label(self, **kw): pass
        def operator(self, *a, **kw):
            return type("Op", (), {})()
        def template_ID(self, data, prop, **kw):
            assert hasattr(data, prop), f"Missing template_ID prop {prop}"
            self.props_checked += 1
        def prop(self, data, prop, **kw):
            assert hasattr(data, prop), f"Missing RNA prop {prop} on {type(data).__name__}"
            self.props_checked += 1
            self.props_drawn.append((data, prop))
        def box(self): return self
        def row(self, **kw): return self
        def column(self, **kw): return self

    bb = importlib.import_module("bl_ext.user_default.open_painter.painting.brush_bridge")
    stub = _LayoutStub()
    bb.draw(stub, bpy.context)
    assert stub.props_checked >= 10, f"Too few props drawn: {stub.props_checked}"
    drawn = {name for _, name in stub.props_drawn}
    expected_bridge_controls = {
        "atlas_painter_minimum_size",
        "atlas_painter_minimum_opacity",
        "use_flow_pressure",
        "use_locked_size",
        "use_scene_spacing",
        "jitter_unit",
        "hardness",
    }
    assert expected_bridge_controls.issubset(drawn), (
        f"Painter controls missing from bridge: {expected_bridge_controls - drawn}"
    )
    print(f"CHECK_3B_BRUSH_BRIDGE_OK props={stub.props_checked}")

    ok, msg = spm._op_quick_mask_handle(bpy.context, "Y")
    assert ok and scene.open_painter.paint_mask is False, f"QM Y clear failed: {msg}"
    assert not any(m.name == spm._OP_QUICK_MASK_NAME for m in active_layer.masks)

print("CHECK_3_QUICK_MASK_OK")

# 4. Bake settings, custom suffixes, Max Frontal/Rear, Restore Defaults, Bake Viz
custom_low = make_uv_cube("Widget_LP", size=1.0, loc=(5, 0, 0))
custom_high = make_uv_cube("Widget_HP", size=1.02, subdivisions=1, loc=(5, 0, 0))
bpy.ops.object.select_all(action="DESELECT")
custom_low.select_set(True)
bpy.context.view_layer.objects.active = custom_low
bpy.ops.open_painter.texture_set(action="ADD")
ts_custom = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
ts_custom.bake.low_poly_suffix = "_LP"
ts_custom.bake.high_poly_suffix = "_HP"
bpy.ops.open_painter.bake(action="MATCH_SOURCES")
assert len(ts_custom.bake.high_objects) == 1 and ts_custom.bake.high_objects[0].object == custom_high

# Restore defaults check
ts_custom.bake.margin = 4
ts_custom.bake.max_frontal_distance = 0.05
with bpy.context.temp_override(window=win, screen=win.screen, area=area):
    bpy.ops.open_painter.bake_restore_defaults(section="OUTPUT")
    bpy.ops.open_painter.bake_restore_defaults(section="HIGH_POLY")
assert ts_custom.resolution == "1024" and ts_custom.bake.margin == 32
assert abs(ts_custom.bake.max_frontal_distance - 0.01) < 1e-6
assert ts_custom.bake.low_poly_suffix == "_low" and ts_custom.bake.high_poly_suffix == "_high"
assert ts_custom.bake.average_normals is True and ts_custom.bake.ignore_backface is True

# Effective distances test
cb = importlib.import_module("bl_ext.user_default.open_painter.baking.cycles_baker")
pairing = importlib.import_module("bl_ext.user_default.open_painter.baking.pairing")
ts.bake.selected_to_active = True
ts.bake.relative_to_bounds = False
ts.bake.separate_cage_distance = False
ts.bake.max_frontal_distance = 0.04
ts.bake.max_rear_distance = 0.08
bpy.ops.object.select_all(action="DESELECT")
low.select_set(True)
bpy.context.view_layer.objects.active = low
scene.open_painter.active_texture_set = 0
with bpy.context.temp_override(window=win, screen=win.screen, area=area):
    bpy.ops.open_painter.bake(action="MATCH_SOURCES")
parts = pairing.groups(ts)
ext_d, ray_d = cb.effective_projection_distances(ts, parts)
assert abs(ext_d - 0.04) < 1e-6 and abs(ray_d - 0.12) < 1e-6, (ext_d, ray_d)

# Baking Visualization cage overlay + cleanup
bv = importlib.import_module("bl_ext.user_default.open_painter.ui.bake_view")
ts.bake.viz_cage_surface = True
ts.bake.viz_cage_wireframe = True
ts.bake.viz_show_uv_seams = True
bv.sync_bake_visualization(bpy.context, ts)
viz_objs = [o for o in bpy.data.objects if bv._VIZ_CAGE_TAG in o]
assert len(viz_objs) == 1 and any(m.type in {"DISPLACE", "SOLIDIFY"} for m in viz_objs[0].modifiers)
with bpy.context.temp_override(window=win, screen=win.screen, area=area):
    bpy.ops.open_painter.bake_viz_clear()
assert not [o for o in bpy.data.objects if bv._VIZ_CAGE_TAG in o]
print("CHECK_4_BAKE_VIZ_AND_SETTINGS_OK")

# 5. Actual 512px bake (Normal, AO, High-Poly Geometric Height, 3D BVH Bent Normal, Opacity)
ts.resolution = "512"
ts.bake.margin = 16
ts.bake.samples = 4
ts.bake.normal = True
ts.bake.ao = True
ts.bake.curvature = False
ts.bake.height = True
ts.bake.atlas_height_source = "HIGH_POLY"
ts.bake.bent_normal = True
ts.bake.opacity = True
bm = importlib.import_module("bl_ext.user_default.open_painter.baking.bake_manager")
bm.bake_selected(bpy.context, ts)
baked = {m.kind: m.image for m in ts.baked_maps if m.image is not None}
for req_kind in ("NORMAL", "AO", "HEIGHT", "BENT_NORMAL", "OPACITY"):
    assert req_kind in baked, f"Missing baked map {req_kind} in {list(baked.keys())}"
    assert tuple(baked[req_kind].size) == (512, 512), f"Bad size for {req_kind}: {baked[req_kind].size}"
assert baked["BENT_NORMAL"].get("atlas_bent_method") == "3D_BVH_RAYTRACE", "Bent Normal did not use 3D BVH"
assert baked["HEIGHT"].get("atlas_height_method") == "3D_BVH_HIGH_POLY", "Height did not use 3D BVH High-Poly"
print("CHECK_5_ACTUAL_BAKE_OK maps=", sorted(baked.keys()), "methods=", baked["BENT_NORMAL"].get("atlas_bent_method"), baked["HEIGHT"].get("atlas_height_method"))
# Bake the utility mesh maps shown in Painter's mesh-map workflow.
# These are generated from evaluated target geometry and UVs, not selector mocks.
for prop in ("normal", "ao", "curvature", "height", "bent_normal", "opacity"):
    setattr(ts.bake, prop, False)
utility_bake_settings = {
    "position": True,
    "world_normal": True,
    "object_normal": True,
    "material_id": True,
    "object_id": True,
    "uv_island": True,
    "uv_border": True,
    "thickness": True,
    "mean_curvature": True,
    "selection": True,
    "curvature": True,
}
for prop, enabled in utility_bake_settings.items():
    setattr(ts.bake, prop, enabled)
scene.substance_painter_mode = True
bm.bake_selected(bpy.context, ts)
utility_baked = {m.kind: m.image for m in ts.baked_maps if m.image is not None}
expected_utility_maps = {
    "POSITION", "WORLD_NORMAL", "OBJECT_NORMAL", "MATERIAL_ID", "OBJECT_ID",
    "UV_ISLAND", "UV_BORDER", "THICKNESS", "MEAN_CURVATURE", "SELECTION",
}
for kind in expected_utility_maps:
    assert kind in utility_baked, f"Missing actual utility bake {kind}: {sorted(utility_baked)}"
    image = utility_baked[kind]
    assert tuple(image.size) == (512, 512), f"Bad size for {kind}: {image.size}"
    assert image.get("open_painter_mesh_map") == kind, f"{kind} lacks mesh-map provenance"
    assert image.get("open_painter_utility_method") == "EVALUATED_TARGET_UV_V1"
assert "CURVATURE" in utility_baked, f"Missing actual curvature bake: {sorted(utility_baked)}"
assert tuple(utility_baked["CURVATURE"].size) == (512, 512)
print("CHECK_5K_ACTUAL_UTILITY_BAKES_OK", len(expected_utility_maps) + 1, sorted(expected_utility_maps | {"CURVATURE"}))

# 5B. PBR Folder Importer test
import os, tempfile
with tempfile.TemporaryDirectory() as tmpdir:
    for fname, col in (("wood_albedo.png", (0.6, 0.3, 0.1, 1.0)), ("wood_roughness.png", (0.7, 0.7, 0.7, 1.0)), ("wood_normal.png", (0.5, 0.5, 1.0, 1.0)), ("wood_height.png", (0.55, 0.55, 0.55, 1.0))):
        im = bpy.data.images.new(fname, 16, 16)
        im.generated_color = col
        im.filepath_raw = os.path.join(tmpdir, fname)
        im.file_format = "PNG"
        im.save()
        bpy.data.images.remove(im)
    with bpy.context.temp_override(window=win, screen=win.screen, area=area):
        res_pbr = bpy.ops.paint.import_pbr_material_folder(directory=tmpdir, layer_name="WoodPBR")
        assert "FINISHED" in res_pbr
    pbr_layer = ls.active(ts)
    assert pbr_layer is not None and pbr_layer.name == "WoodPBR"
    assert ls.channel_for(pbr_layer, "BASE_COLOR").image is not None
    assert ls.channel_for(pbr_layer, "ROUGHNESS").image is not None
    assert ls.channel_for(pbr_layer, "NORMAL").image is not None
    assert ls.channel_for(pbr_layer, "HEIGHT").image is not None
print("CHECK_5B_PBR_IMPORTER_OK")
pbr_layer_index = next(i for i, layer in enumerate(ts.layers) if layer.id == pbr_layer.id)
ls.remove(ts, pbr_layer_index)  # The importer fixture lived in a TemporaryDirectory; keep it out of export evaluation.

# 5C. Open Painter asset previews and context-specific shelf placement
native_ui = importlib.import_module("bl_ext.user_default.open_painter.ui.native")
painter_mode_probe = type("PainterModeProbe", (), {"substance_painter_mode": True})()
standalone_probe = type("StandaloneProbe", (), {"substance_painter_mode": False})()
painter_mode_probe.open_painter = object()
properties_dock_context = type("PainterPropertiesDockContext", (), {"scene": painter_mode_probe})()
painter_screen_probe = type(
    "PainterScreenProbe",
    (),
    {"areas": [type("PainterPropertiesArea", (), {
        "type": "PROPERTIES",
        "spaces": [type("PainterPropertiesSpace", (), {"type": "PROPERTIES", "context": "PHYSICS"})()],
    })()]},
)()
empty_screen_probe = type("EmptyScreenProbe", (), {"areas": []})()
assert native_ui._painter_properties_dock_available(painter_screen_probe), "Painter Properties dock was not recognized"
assert native_ui.should_show_native_asset_shelf(painter_mode_probe, painter_screen_probe) is True, "3D Asset Shelf should be the material browser beside the Painter layer dock"
assert native_ui.should_show_native_asset_shelf(painter_mode_probe, empty_screen_probe) is False, "Fallback Painter sidebar should replace the Asset Shelf when the integrated dock is missing"
assert native_ui.should_show_native_asset_shelf(standalone_probe) is True, "Standalone Open Painter should retain the native Asset Shelf"
assert native_ui.PROPERTIES_CLASSES[0].poll(properties_dock_context), "Atlas Painter Properties dock is hidden while the Open Painter editor is mounted"
asset_dock_context = type(
    "PainterAssetDockContext",
    (),
    {"scene": painter_mode_probe, "area": type("Painter3DArea", (), {"type": "VIEW_3D"})()},
)()
assert native_ui.OP_PT_native_library.poll(asset_dock_context), "Fallback Assets panel should remain available in the 3D sidebar"
print("CHECK_5C_ONE_CLICK_ASSET_SHELF_AND_LAYER_DOCK_OK")
print("CHECK_5C_CONTEXT_ASSET_SHELF_LAYOUT_OK")
shelf_library = importlib.import_module("bl_ext.user_default.open_painter.ui.shelf_library")
assert shelf_library.current(), "Open Painter asset library is missing or stale"
shelf_manifest = shelf_library.manifest()
assert shelf_manifest and shelf_manifest.get("names"), "Asset Shelf manifest is empty"
with bpy.data.libraries.load(str(shelf_library.library_path()), link=True) as (shelf_from, shelf_to):
    expected_shelf_images = list(shelf_from.images)
    shelf_to.images = expected_shelf_images
shelf_images = [image for image in shelf_to.images if image is not None]
assert len(shelf_images) == len(expected_shelf_images) == len(shelf_manifest["names"])
preview_sizes = [tuple(image.preview.image_size) if image.preview else (0, 0) for image in shelf_images]
assert all(width >= 48 and height >= 48 for width, height in preview_sizes), "Missing or undersized shelf preview"
rich_materials = [
    image for image, size in zip(shelf_images, preview_sizes)
    if image.get("open_painter_asset_category") in {"MATERIALS", "SMART_MATERIALS"}
    and size[0] >= 256 and size[1] >= 256
 ]
assert len(rich_materials) >= 20, f"Expected rendered material thumbnails, got {len(rich_materials)}"
print("CHECK_5C_ASSET_SHELF_PREVIEWS_OK", len(shelf_images), "items", len(rich_materials), "256px material previews")

# Each material application in Painter mode must append a new editable Fill layer,
# including repeated applications of the same asset; it must never overwrite the prior fill.
material_layer_ids = []
layer_count_before_material = len(ts.layers)
previous_ids = {layer.id for layer in ts.layers}
with bpy.context.temp_override(window=win, screen=win.screen, area=area):
    for expected_count in (1, 2):
        material_apply_result = bpy.ops.open_painter.native_asset(
            "EXEC_DEFAULT", entry_key="Fine Wood", apply_now=True
        )
        assert "FINISHED" in material_apply_result
        assert len(ts.layers) == layer_count_before_material + expected_count, (
            f"Fine Wood application {expected_count} did not append exactly one layer"
        )
        added = [layer for layer in ts.layers if layer.id not in previous_ids]
        assert len(added) == 1
        material_layer_ids.extend(layer.id for layer in added)
        previous_ids = {layer.id for layer in ts.layers}
fine_wood_layers = [layer for layer in ts.layers if layer.id in material_layer_ids]
assert len(fine_wood_layers) == 2 and len(set(material_layer_ids)) == 2
assert all(layer.type == "FILL" for layer in fine_wood_layers)
assert all("Fine Wood" in layer.name for layer in fine_wood_layers)
for layer in reversed(fine_wood_layers):
    ls.remove(ts, ls.index_of(ts, layer.id))
print("CHECK_5C_REPEATED_MATERIAL_ADDS_NEW_FILL_LAYERS_OK", len(fine_wood_layers))

# Dropping a material targets the mesh under the cursor, even when that mesh is not selected.
assert "NO_ASSET_DRAG" not in native_ui.VIEW3D_AST_open_painter.bl_options
original_texture_set_id = ts.id
drop_target = make_uv_cube("UnselectedDropTarget", loc=(2.0, 0.0, 0.0))
drop_target.select_set(False)
previous_active_object = bpy.context.view_layer.objects.active
preview_original_mesh = drop_target.data
preview_original_material = bpy.data.materials.new("DropPreviewRestoreProbe")
if len(drop_target.data.materials):
    drop_target.data.materials[0] = preview_original_material
else:
    drop_target.data.materials.append(preview_original_material)
preview_link = bpy.data.objects.new("DropPreviewSharedMeshProbe", preview_original_mesh)
scene.collection.objects.link(preview_link)
layer_count_before_hover_preview = len(ts.layers)
preview_ray_cast = native_ui._native_asset_drop_target


def _preview_ray_cast_probe(_context, event):
    if event.mouse_region_x == 1:
        return drop_target, 0
    raise ValueError("Pointer is off the mesh")


class _DragPreviewContext:
    area = type("Area", (), {"type": "VIEW_3D", "tag_redraw": lambda self: None})()
    region = type("Region", (), {"type": "WINDOW"})()
    workspace = type("Workspace", (), {
        "status_text_set": lambda self, value: setattr(self, "status", value)
    })()


class _DragPreviewOperator:
    _clear_preview = native_ui.OP_OT_native_asset_drag._clear_preview
    _update_preview = native_ui.OP_OT_native_asset_drag._update_preview
    cancel = native_ui.OP_OT_native_asset_drag.cancel


preview_probe = _DragPreviewOperator()
preview_probe._entry_key = native_ui.categories.key(native_ui.entry_for_key("Fine Wood"))
preview_probe._preview_state = None
preview_context = _DragPreviewContext()
native_ui._native_asset_drop_target = _preview_ray_cast_probe
try:
    _DragPreviewOperator._update_preview(
        preview_probe, preview_context, type("Move", (), {"mouse_region_x": 1})()
    )
    assert preview_probe._preview_state is not None, "Hover did not create a material preview"
    preview_material = preview_probe._preview_state["material"]
    preview_material_name = preview_material.name
    preview_shader = next(node for node in preview_material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    assert tuple(round(value, 3) for value in preview_shader.inputs["Base Color"].default_value[:3]) == (0.4, 0.2, 0.08)
    assert preview_link.data == preview_original_mesh
    assert drop_target.data != preview_original_mesh, "Preview changed a mesh shared by another object"
    assert preview_original_mesh.materials[0].name == preview_original_material.name
    assert len(ts.layers) == layer_count_before_hover_preview
    _DragPreviewOperator._update_preview(
        preview_probe, preview_context, type("Move", (), {"mouse_region_x": 0})()
    )
    assert preview_probe._preview_state is None, "Leaving the mesh did not deactivate preview"
    assert drop_target.data == preview_original_mesh
    assert drop_target.material_slots[0].material.name == preview_original_material.name
    assert preview_material_name not in bpy.data.materials
    assert len(ts.layers) == layer_count_before_hover_preview
    _DragPreviewOperator._update_preview(
        preview_probe, preview_context, type("Move", (), {"mouse_region_x": 1})()
    )
    _DragPreviewOperator.cancel(preview_probe, preview_context)
    assert preview_probe._preview_state is None and drop_target.material_slots[0].material.name == preview_original_material.name
    assert len(ts.layers) == layer_count_before_hover_preview
finally:
    native_ui._native_asset_drop_target = preview_ray_cast
def _assert_smart_recipe_preview(recipe_name, source_ids, min_images, require_ao=False, require_noise=False):
    entry = next(e for e in native_ui.catalog() if e[0] == recipe_name and e[1] == "SMART_RECIPE")
    before_images = {image.as_pointer() for image in bpy.data.images}
    state = native_ui._show_native_asset_drop_preview(drop_target, 0, entry)
    assert state is not None, f"{recipe_name} did not create a preview"
    material = state["material"]
    nodes = material.node_tree.nodes
    textures = [node for node in nodes if node.type == "TEX_IMAGE"]
    loaded_sources = {
        node.image.get("open_painter_generated_source")
        for node in textures if node.image is not None
    }
    assert set(source_ids).issubset(loaded_sources), (recipe_name, loaded_sources)
    assert len(textures) >= min_images, (recipe_name, len(textures))
    assert any(node.type == "VALTORGB" for node in nodes), recipe_name
    if require_ao:
        assert any(node.type == "AMBIENT_OCCLUSION" for node in nodes), recipe_name
    if require_noise:
        assert any(node.type == "TEX_NOISE" for node in nodes), recipe_name
    shader = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    assert all(shader.inputs[channel].is_linked for channel in ("Base Color", "Roughness", "Normal")), recipe_name
    temporary_image_names = [image.name for image in state["preview_images"]]
    native_ui._clear_native_asset_drop_preview(state)
    assert drop_target.material_slots[0].material.name == preview_original_material.name
    assert all(bpy.data.images.get(name) is None for name in temporary_image_names)
    assert not [image for image in bpy.data.images if image.as_pointer() not in before_images]
    assert len(ts.layers) == layer_count_before_hover_preview


_assert_smart_recipe_preview(
    "Clean Brushed Steel", {"brushed_relief_v2", "abrasion_mask_v2"}, 2
)
_assert_smart_recipe_preview(
    "Worn Brushed Steel", {"brushed_relief_v2", "abrasion_mask_v2"}, 2,
    require_ao=True, require_noise=True,
)
_assert_smart_recipe_preview(
    "Old Brass", {"brass_tarnish", "rust_relief_v2"}, 2
)
print("CHECK_5C_SMART_RECIPE_LAYERS_MASKS_AND_CLEANUP_OK")

bpy.data.objects.remove(preview_link, do_unlink=True)
print("CHECK_5C_HOVER_PREVIEW_ENTER_LEAVE_CANCEL_RESTORE_OK")

baked_curv = bpy.data.images.new("__OP_Bake_UnselectedDropTarget_CURVATURE", width=16, height=16)
baked_ao = bpy.data.images.new("__OP_Bake_UnselectedDropTarget_AO", width=16, height=16)
try:
    worn_entry = next(e for e in native_ui.catalog() if e[0] == "Worn Brushed Steel" and e[1] == "SMART_RECIPE")
    baked_state = native_ui._show_native_asset_drop_preview(drop_target, 0, worn_entry)
    assert baked_state is not None, "Baked-map hover preview did not create material"
    baked_nodes = baked_state["material"].node_tree.nodes
    sampled_names = {
        node.image.name for node in baked_nodes
        if node.type == "TEX_IMAGE" and node.image is not None
    }
    assert baked_curv.name in sampled_names and baked_ao.name in sampled_names, sampled_names
    assert not any(node.type == "AMBIENT_OCCLUSION" for node in baked_nodes), "Expected baked AO image to replace AO node"
    native_ui._clear_native_asset_drop_preview(baked_state)
    assert bpy.data.images.get(baked_curv.name) is not None and bpy.data.images.get(baked_ao.name) is not None
finally:
    for img in (baked_curv, baked_ao):
        if bpy.data.images.get(img.name) is not None:
            bpy.data.images.remove(img)
print("CHECK_5D_BAKED_MAP_HOVER_PREVIEW_OK")

drop_texture_set = native_ui._ensure_asset_drop_texture_set(scene, drop_target, 0)
assert not drop_target.select_get(), "Asset drop must not select the target mesh"
assert bpy.context.view_layer.objects.active == previous_active_object, "Asset drop must not replace Blender's active object"
assert any(ref.object == drop_target and ref.slot_index == 0 for ref in drop_texture_set.assignments)
with bpy.context.temp_override(
    window=win, screen=win.screen, area=area, object=drop_target, active_object=drop_target
):
    dropped_material_result = bpy.ops.open_painter.native_asset(
        "EXEC_DEFAULT", entry_key="Fine Wood", apply_now=True
    )
assert "FINISHED" in dropped_material_result
assert scene.open_painter.texture_sets[scene.open_painter.active_texture_set].id == drop_texture_set.id
assert len(drop_texture_set.layers) == 1 and drop_texture_set.layers[0].name == "Fine Wood"
assert drop_texture_set.layers[0].type == "FILL"
drop_set_index = next(i for i, item in enumerate(scene.open_painter.texture_sets) if item.id == drop_texture_set.id)
importlib.import_module("bl_ext.user_default.open_painter.core.texture_set_manager").remove(scene, drop_set_index)
original_texture_set_index = next(i for i, item in enumerate(scene.open_painter.texture_sets) if item.id == original_texture_set_id)
scene.open_painter.active_texture_set = original_texture_set_index
ts = scene.open_painter.texture_sets[original_texture_set_index]
assert scene.open_painter.texture_sets[scene.open_painter.active_texture_set].id == original_texture_set_id
bpy.data.objects.remove(drop_target, do_unlink=True)
print("CHECK_5C_UNSELECTED_MESH_ASSET_DROP_TARGET_OK")

# 5E. One-click Selected UV Island mask action on active layer
assert scene.substance_painter_mode is True
bpy.context.view_layer.objects.active = low
low.select_set(True)
if not len(ts.layers):
    ls.add(ts, "FILL")
uv_mask_before_ids = {m.id for m in ls.active(ts).masks}
prev_mode = low.mode
try:
    if prev_mode != "EDIT":
        bpy.ops.object.mode_set(mode="EDIT")
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, object=low, active_object=low):
        uv_island_result = bpy.ops.paint.open_painter_mask_from_uv_islands("EXEC_DEFAULT")
    assert "FINISHED" in uv_island_result, uv_island_result
    active_uv_layer = ls.active(ts)
    added_uv_masks = [m for m in active_uv_layer.masks if m.id not in uv_mask_before_ids]
    assert len(added_uv_masks) == 1, len(added_uv_masks)
    assert added_uv_masks[0].source == "MESH" and added_uv_masks[0].mesh.kind == "UV_ISLAND"
    assert added_uv_masks[0].mesh.island == -1 and added_uv_masks[0].mesh.object == low
    rm_idx = next(i for i, m in enumerate(active_uv_layer.masks) if m.id == added_uv_masks[0].id)
    active_uv_layer.masks.remove(rm_idx)
finally:
    if low.mode != prev_mode:
        bpy.ops.object.mode_set(mode=prev_mode)
print("CHECK_5E_SELECTED_UV_ISLAND_MASK_OK")

# 5D. Export every installed destination preset to disposable task-owned folders
from pathlib import Path
export_plan = importlib.import_module("bl_ext.user_default.open_painter.export.plan")
export_presets = ("BLENDER", "UNREAL", "UNITY", "CUSTOM", "GODOT", "GLTF", "UNITY_URP", "UNITY_HDRP")
expected_export_labels = {
    "UNREAL": {"BaseColor", "Normal", "ORM"},
    "UNITY": {"BaseColor", "Normal", "MetallicSmoothness", "Occlusion"},
    "CUSTOM": {"Custom"},
    "GODOT": {"BaseColorOpacity", "Normal", "ORM", "Emission"},
    "GLTF": {"BaseColorOpacity", "Normal", "OcclusionRoughnessMetallic", "Emissive"},
    "UNITY_URP": {"BaseMap", "Normal", "MetallicGlossMap", "OcclusionMap", "EmissionMap"},
    "UNITY_HDRP": {"BaseColorMap", "NormalMap", "MaskMap", "EmissiveColorMap"},
}
saved_export = {
    key: getattr(ts.export, key)
    for key in ("preset", "file_format", "bit_depth", "follow_target")
}
task_root = Path(__file__).resolve().parents[2]
temp_parent = task_root / "work" / "open-painter-fork"
old_tempdir = tempfile.tempdir
total_exported = 0
try:
    ts.export.follow_target = False
    # The exporter and its transaction use TemporaryDirectory internally.
    # Keep every transient file under the BBS-reserved acceptance root.
    tempfile.tempdir = str(temp_parent)
    with tempfile.TemporaryDirectory(prefix="atlas-export-preset-acceptance-", dir=str(temp_parent)) as export_root:
        for index, preset in enumerate(export_presets):
            ts.export.preset = preset
            ts.export.file_format = "TIFF" if index == 0 else "PNG"
            ts.export.bit_depth = "16" if index == 0 else "8"
            output_dir = Path(export_root) / preset
            output_dir.mkdir()
            plan = export_plan.resolve(
                bpy.context, contents="TEXTURES", scope="ACTIVE", directory=output_dir
            )
            assert plan.ready and len(plan.sets) == 1, f"{preset}: export plan not ready: {plan.problems}"
            output_set = plan.sets[0]
            labels = {output.label for output in output_set.outputs}
            if preset in expected_export_labels:
                assert labels == expected_export_labels[preset], f"{preset}: wrong channels {labels}"
            else:
                expected_blender_labels = {"BaseColor", "Normal", "Height", "Emission", "Opacity", "Roughness", "AO", "Metallic"}
                assert labels == expected_blender_labels, f"BLENDER: wrong channels {labels}"
            assert all(output.size == 512 for output in output_set.outputs)
            assert all(output.file_format == ts.export.file_format for output in output_set.outputs)
            written = export_plan.execute(bpy.context, plan)
            expected_paths = {path.resolve() for path in plan.files}
            assert {Path(path).resolve() for path in written} == expected_paths, f"{preset}: plan/write path mismatch"
            for path in plan.files:
                assert path.is_file() and path.stat().st_size > 64, f"{preset}: missing/empty {path.name}"
                with path.open("rb") as stream:
                    header = stream.read(26)
                if ts.export.file_format == "PNG":
                    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"{preset}: invalid PNG {path.name}"
                    assert header[24] == int(output_set.bit_depth), f"{preset}: wrong PNG bit depth {header[24]}"
                else:
                    assert header[:4] == b"II*\x00", f"{preset}: invalid TIFF {path.name}"
                    import struct
                    tiff = path.read_bytes()
                    count = struct.unpack_from("<H", tiff, 8)[0]
                    bits_entry = next(struct.unpack_from("<HHII", tiff, 10 + index * 12)
                                      for index in range(count)
                                      if struct.unpack_from("<H", tiff, 10 + index * 12)[0] == 258)
                    tiff_bits = struct.unpack_from("<4H", tiff, bits_entry[3])
                    assert tiff_bits == (int(output_set.bit_depth),) * 4, f"{preset}: wrong TIFF bit depth {tiff_bits}"
                loaded = bpy.data.images.load(str(path), check_existing=False)
                try:
                    assert tuple(loaded.size) == (512, 512), f"{preset}: wrong dimensions {path.name}: {loaded.size}"
                finally:
                    bpy.data.images.remove(loaded)
            total_exported += len(written)
finally:
    tempfile.tempdir = old_tempdir
    for key, value in saved_export.items():
        setattr(ts.export, key, value)

print("CHECK_5D_EXPORT_PRESETS_E2E_OK", len(export_presets), "presets", total_exported, "files")

# 5E. Substance Mode's ordinary Blender 2D picker resolves baked Height and Bent Normal maps.
bpy.ops.object.select_all(action="DESELECT")
low.select_set(True)
bpy.context.view_layer.objects.active = low
scene.open_painter.active_texture_set = 0
height_bake = next(entry for entry in ts.baked_maps if entry.kind == "HEIGHT" and entry.image)
bent_bake = next(entry for entry in ts.baked_maps if entry.kind == "BENT_NORMAL" and entry.image)
scene.substance_2d_channel = "HEIGHT"
assert height_bake.image.name in scene.substance_view_status, (
    "2D Height selector did not resolve the active Open Painter baked Height image: "
    + scene.substance_view_status
)
height_areas = [
    area for area in bpy.context.window.screen.areas
    if area.type == "IMAGE_EDITOR" and not spm._open_painter_area_registered(area)
]
assert not height_areas or all(area.spaces.active.image == height_bake.image for area in height_areas), (
    "Ordinary Blender Image Editors did not display the selected baked Height image"
)
scene.substance_2d_channel = "BENT_NORMAL"
assert bent_bake.image.name in scene.substance_view_status, (
    "2D Bent Normal selector did not resolve the active Open Painter baked image: "
    + scene.substance_view_status
)
scene.substance_2d_channel = "ACTIVE"
print("CHECK_5E_BAKED_2D_MAP_SELECTION_OK", height_bake.image.name, bent_bake.image.name)

# 5F. Ordinary Substance Mode's 3D selector previews the active Open Painter texture set's baked maps.
scene.substance_painter_mode = True
scene.open_painter.active_texture_set = 0
target_material = ts.material if ts.material is not None else low.active_material
base_color_snapshot = importlib.import_module(
    "bl_ext.user_default.open_painter.evaluation.composite_snapshot"
).request(scene, ts, "BASE_COLOR")
scene.substance_view_mode = "BASE_COLOR"
assert "Open Painter Base Color preview" in scene.substance_view_status, (
    "Substance Mode 3D Base Color did not use the active Open Painter layer composite: "
    + scene.substance_view_status
)
base_preview_images = [
    node.image for node in target_material.node_tree.nodes
    if node.type == "TEX_IMAGE" and node.get(spm._PREVIEW_MARKER)
]
assert base_color_snapshot in base_preview_images, (
    "Substance Mode 3D Base Color preview did not display the active layer composite"
)
snapshot_request = importlib.import_module(
    "bl_ext.user_default.open_painter.evaluation.composite_snapshot"
).request
open_painter_channel_views = {
    "METALLIC": "METALLIC",
    "ROUGHNESS": "ROUGHNESS",
    "NORMAL": "NORMAL",
    "MASK": "OPACITY",
    "EMISSIVE": "EMISSION",
}
for view_mode, channel in open_painter_channel_views.items():
    expected_snapshot = snapshot_request(scene, ts, channel)
    assert expected_snapshot is not None, (
        f"Open Painter did not provide a {channel} layer composite"
    )
    scene.substance_view_mode = view_mode
    assert f"Open Painter {channel.title()} preview" in scene.substance_view_status, (
        f"3D {view_mode} did not use its Open Painter composite: {scene.substance_view_status}"
    )
    preview_images = [
        node.image for node in target_material.node_tree.nodes
        if node.type == "TEX_IMAGE" and node.get(spm._PREVIEW_MARKER)
    ]
    assert expected_snapshot in preview_images, (
        f"3D {view_mode} preview did not display its Open Painter {channel} composite"
    )
print("CHECK_5J_OPEN_PAINTER_CHANNEL_COMPOSITES_OK", len(open_painter_channel_views))
scene.substance_view_mode = "MATERIAL"
for view_mode, baked_image in (("HEIGHT", height_bake.image), ("BENT_NORMAL", bent_bake.image), ("OPACITY", baked["OPACITY"]), ("AO", baked["AO"])):
    scene.substance_view_mode = view_mode
    assert baked_image.name in scene.substance_view_status, (
        f"Substance Mode 3D {view_mode} selector did not resolve the active baked map: "
        + scene.substance_view_status
    )
    preview_images = [
        node.image for node in target_material.node_tree.nodes
        if node.type == "TEX_IMAGE" and node.get(spm._PREVIEW_MARKER)
    ]
    assert baked_image in preview_images, (
        f"Substance Mode 3D {view_mode} preview did not display its baked image"
    )
# Exercise the screenshot's combined Normal + Height + Mesh view in the ordinary Substance Mode viewport.
snapshot_request = importlib.import_module(
    "bl_ext.user_default.open_painter.evaluation.composite_snapshot"
).request
normal_snapshot = snapshot_request(scene, ts, "NORMAL")
height_snapshot = snapshot_request(scene, ts, "HEIGHT")
scene.substance_view_mode = "NORMAL_HEIGHT_MESH"
assert "Open Painter Normal + Height + Mesh preview" in scene.substance_view_status, (
    "Combined 3D preview did not use the active Open Painter texture set: "
    + scene.substance_view_status
)
combined_preview_nodes = [
    node for node in target_material.node_tree.nodes if node.get(spm._PREVIEW_MARKER)
]
combined_preview_images = {
    node.image for node in combined_preview_nodes
    if node.type == "TEX_IMAGE" and node.image is not None
}
assert {normal_snapshot, height_snapshot, baked["AO"]}.issubset(combined_preview_images), (
    "Combined preview omitted Normal, Height, or baked AO images"
)
assert any(node.type == "NORMAL_MAP" for node in combined_preview_nodes), (
    "Combined preview did not decode the tangent-space Normal map"
)
assert any(node.type == "BUMP" for node in combined_preview_nodes), (
    "Combined preview did not apply its Height map"
)
assert any(node.type == "MIX_RGB" for node in combined_preview_nodes), (
    "Combined preview did not multiply the baked AO mesh map"
)
print("CHECK_5G_NORMAL_HEIGHT_MESH_PREVIEW_OK")

scene.substance_view_mode = "MATERIAL"
assert not any(node.get(spm._PREVIEW_MARKER) for node in target_material.node_tree.nodes), (
    "Returning to Material did not restore the original material graph"
)
scene.substance_painter_mode = False
# 5H. Every Substance 2D map selector channel resolves a real image.
map_items = bpy.types.Scene.bl_rna.properties["substance_2d_channel"].enum_items
map_item_ids = {item.identifier for item in map_items}
expected_map_ids = {
    "BASE_COLOR", "METALLIC", "ROUGHNESS", "NORMAL", "HEIGHT",
    "BENT_NORMAL", "AO", "CURVATURE", "POSITION", "THICKNESS",
    "ID", "OPACITY", "EMISSIVE",
}
assert expected_map_ids.issubset(map_item_ids), f"Missing 2D map entries: {expected_map_ids - map_item_ids}"
map_material = bpy.data.materials.new("Atlas2DMapSelection_Test")
map_material.use_nodes = True
map_nodes = map_material.node_tree.nodes
map_links = map_material.node_tree.links
map_bsdf = next(node for node in map_nodes if node.type == "BSDF_PRINCIPLED")
map_test_images = {}

def make_map_image(channel):
    image = bpy.data.images.new(f"Atlas2D_{channel}_Test", 16, 16, alpha=False)
    map_test_images[channel] = image
    texture = map_nodes.new("ShaderNodeTexImage")
    texture.name = f"Atlas2D_{channel}_Source"
    texture.image = image
    return texture

for channel, socket_name in (
    ("BASE_COLOR", "Base Color"),
    ("METALLIC", "Metallic"),
    ("ROUGHNESS", "Roughness"),
    ("EMISSIVE", "Emission Color"),
):
    texture = make_map_image(channel)
    map_links.new(texture.outputs["Color"], map_bsdf.inputs[socket_name])
normal_texture = make_map_image("NORMAL")
normal_node = map_nodes.new("ShaderNodeNormalMap")
map_links.new(normal_texture.outputs["Color"], normal_node.inputs["Color"])
map_links.new(normal_node.outputs["Normal"], map_bsdf.inputs["Normal"])
for channel in ("CURVATURE", "POSITION", "THICKNESS", "ID", "MASK", "AO"):
    make_map_image(channel)

old_material_index = low.active_material_index
low.data.materials.append(map_material)
low.active_material_index = len(low.data.materials) - 1
map_expectations = {
    "BASE_COLOR": map_test_images["BASE_COLOR"],
    "METALLIC": map_test_images["METALLIC"],
    "ROUGHNESS": map_test_images["ROUGHNESS"],
    "NORMAL": map_test_images["NORMAL"],
    "HEIGHT": height_bake.image,
    "BENT_NORMAL": bent_bake.image,
    "AO": baked["AO"],
    "CURVATURE": utility_baked["CURVATURE"],
    "POSITION": utility_baked["POSITION"],
    "THICKNESS": utility_baked["THICKNESS"],
    "ID": utility_baked["MATERIAL_ID"],
    "OPACITY": baked["OPACITY"],
    "EMISSIVE": map_test_images["EMISSIVE"],
}
try:
    for channel, expected_image in map_expectations.items():
        scene.substance_2d_channel = channel
        assert expected_image.name in scene.substance_view_status, (
            f"2D {channel} map selector did not resolve the expected image "
            f"{expected_image.name}: {scene.substance_view_status}"
        )

    # 5I. The full 3D selector resolves each exposed material or mesh-map channel.
    view_items = bpy.types.Scene.bl_rna.properties["substance_view_mode"].enum_items
    expected_view_ids = {
        "MATERIAL", "BASE_COLOR", "METALLIC", "ROUGHNESS", "NORMAL", "HEIGHT",
        "NORMAL_HEIGHT_MESH", "MASK", "MESH_MAP", "AO", "CURVATURE", "POSITION",
        "THICKNESS", "ID", "BENT_NORMAL", "OPACITY", "EMISSIVE",
    }
    view_item_ids = {item.identifier for item in view_items}
    assert expected_view_ids.issubset(view_item_ids), (
        f"Missing 3D channel entries: {expected_view_ids - view_item_ids}"
    )
    height_texture = make_map_image("HEIGHT")
    height_bump = map_nodes.new("ShaderNodeBump")
    map_links.new(height_texture.outputs["Color"], height_bump.inputs["Height"])
    expected_view_images = {
        "BASE_COLOR": map_test_images["BASE_COLOR"],
        "METALLIC": map_test_images["METALLIC"],
        "ROUGHNESS": map_test_images["ROUGHNESS"],
        "NORMAL": map_test_images["NORMAL"],
        "HEIGHT": map_test_images["HEIGHT"],
        "MASK": map_test_images["MASK"],
        "MESH_MAP": map_test_images["AO"],
        "AO": map_test_images["AO"],
        "CURVATURE": map_test_images["CURVATURE"],
        "POSITION": map_test_images["POSITION"],
        "THICKNESS": map_test_images["THICKNESS"],
        "ID": map_test_images["ID"],
        "EMISSIVE": map_test_images["EMISSIVE"],
    }
    scene.substance_painter_mode = False
    expected_target_materials = []
    for target_mat in low.data.materials:
        if target_mat is not None and target_mat not in expected_target_materials:
            expected_target_materials.append(target_mat)
    expected_target_count = len(expected_target_materials)
    for view_mode, expected_image in expected_view_images.items():
        payload = spm._resolve_substance_preview_payload(map_material, view_mode, low)
        assert payload is not None, f"3D {view_mode} selector did not resolve an image payload"
        resolved_image = (
            payload[1]
            if payload[0] == "IMAGE"
            else spm._preview_image_from_socket(payload[1])
            if payload[0] == "SOCKET"
            else None
        )
        assert resolved_image == expected_image, (
            f"3D {view_mode} selector resolved the wrong image: {resolved_image}"
        )
        scene.substance_view_mode = view_mode
        spm._apply_substance_view_mode(bpy.context)
        status_counts = scene.substance_view_status.rsplit(": ", 1)[-1].split(" ", 1)[0].split("/")
        assert len(status_counts) == 2, (
            f"3D {view_mode} preview did not report an applied target: {scene.substance_view_status}"
        )
        applied_count, reported_target_count = (int(value) for value in status_counts)
        assert 1 <= applied_count <= reported_target_count == expected_target_count, (
            f"3D {view_mode} preview target count is wrong: {scene.substance_view_status}"
        )
    scene.substance_view_mode = "MATERIAL"
    spm._apply_substance_view_mode(bpy.context)
    assert scene.substance_view_status == "Showing material"
    print("CHECK_5I_ALL_3D_CHANNELS_OK", len(expected_view_images), len(expected_view_ids))

    # Resolve actual Open Painter bakes in the 3D preview, including Material ID
    # through the Substance ID selector's canonical alias list.
    scene.substance_painter_mode = True
    actual_baked_previews = {
        "HEIGHT": height_bake.image,
        "BENT_NORMAL": bent_bake.image,
        "OPACITY": baked["OPACITY"],
        "AO": baked["AO"],
        "CURVATURE": utility_baked["CURVATURE"],
        "POSITION": utility_baked["POSITION"],
        "THICKNESS": utility_baked["THICKNESS"],
        "ID": utility_baked["MATERIAL_ID"],
    }
    for view_mode, expected_image in actual_baked_previews.items():
        scene.substance_view_mode = view_mode
        spm._apply_substance_view_mode(bpy.context)
        assert expected_image.name in scene.substance_view_status, (
            f"Open Painter {view_mode} preview did not resolve its actual bake: "
            f"{scene.substance_view_status}"
        )
        preview_images = [
            node.image for node in target_material.node_tree.nodes
            if node.type == "TEX_IMAGE" and node.get(spm._PREVIEW_MARKER)
        ]
        assert expected_image in preview_images, (
            f"Open Painter {view_mode} preview graph omitted {expected_image.name}"
        )
    scene.substance_painter_mode = False
    scene.substance_view_mode = "MATERIAL"
    spm._apply_substance_view_mode(bpy.context)
    print("CHECK_5L_OPEN_PAINTER_ACTUAL_BAKE_PREVIEWS_OK", len(actual_baked_previews))
finally:
    scene.substance_2d_channel = "ACTIVE"
    low.data.materials.pop(index=len(low.data.materials) - 1)
    low.active_material_index = min(old_material_index, max(0, len(low.data.materials) - 1))
    bpy.data.materials.remove(map_material)
    for image in map_test_images.values():
        if image.users == 0:
            bpy.data.images.remove(image)
print("CHECK_5H_ALL_2D_MAP_CHANNELS_OK", len(map_expectations))
print("CHECK_5F_SUBSTANCE_3D_BAKED_MAP_SELECTION_OK", height_bake.image.name, bent_bake.image.name)

# 6. Keymaps audit + clean unregister
kc = bpy.context.window_manager.keyconfigs.addon
km3d = kc.keymaps.get("3D View")
kmimg = kc.keymaps.get("Image")
assert km3d is not None and kmimg is not None
assert any(kmi.idname == "paint.open_painter_stencil_bypass" and kmi.type == "N" for kmi in km3d.keymap_items)
assert any(kmi.idname == "paint.open_painter_stencil_bypass" and kmi.type == "N" for kmi in kmimg.keymap_items)
expected_keys = {"F1", "F2", "F3", "F4", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "F", "M", "L", "C", "B", "X", "Y", "U", "I", "LEFT_BRACKET", "RIGHT_BRACKET", "F8"}
found_3d = {kmi.type for kmi in km3d.keymap_items if kmi.idname.startswith("paint.")}
missing_3d = expected_keys - found_3d
assert not missing_3d, f"Missing 3D keymaps: {missing_3d}"
# 6A. Painter N temporarily removes and restores the current stencil texture.
stencil_brush = scene.tool_settings.image_paint.brush
if stencil_brush is None:
    stencil_brush = bb.ensure_brush(bpy.context)
previous_stencil = stencil_brush.mask_texture
stencil_fixture = bpy.data.textures.new("AtlasStencilBypassFixture", type="IMAGE")
stencil_brush.mask_texture = stencil_fixture
assert spm._disable_stencil_temporarily(stencil_brush)
assert stencil_brush.mask_texture is None, "N bypass did not temporarily remove the stencil"
assert spm._restore_stencil_temporarily(stencil_brush)
assert stencil_brush.mask_texture == stencil_fixture, "Stencil was not restored after N release"
replacement_stencil = bpy.data.textures.new("AtlasStencilBypassReplacement", type="IMAGE")
assert spm._disable_stencil_temporarily(stencil_brush)
stencil_brush.mask_texture = replacement_stencil
assert not spm._restore_stencil_temporarily(stencil_brush)
assert stencil_brush.mask_texture == replacement_stencil, "Restore overwrote a user stencil change"
stencil_brush.mask_texture = previous_stencil
bpy.data.textures.remove(stencil_fixture)
bpy.data.textures.remove(replacement_stencil)
print("CHECK_6A_STENCIL_BYPASS_RESTORE_OK")

stencil_bindings = {
    (kmi.type, kmi.key_modifier, bool(kmi.shift), kmi.properties.action)
    for kmi in km3d.keymap_items
    if kmi.idname == "paint.open_painter_shortcut" and kmi.key_modifier == "S"
}
expected_stencil_bindings = {
    ("LEFTMOUSE", "S", False, "STENCIL_ROTATE"),
    ("LEFTMOUSE", "S", True, "STENCIL_ROTATE"),
    ("MIDDLEMOUSE", "S", False, "STENCIL_PAN"),
    ("RIGHTMOUSE", "S", False, "STENCIL_SCALE"),
}
assert stencil_bindings == expected_stencil_bindings, f"Bad S+mouse stencil bindings: {stencil_bindings}"
# Painter Alt+Shift+LMB snaps orbit in 90-degree increments.
snap_bindings = [
    kmi
    for kmi in km3d.keymap_items
    if kmi.idname == "paint.open_painter_camera_snap"
]
assert len(snap_bindings) == 1
assert snap_bindings[0].type == "LEFTMOUSE" and snap_bindings[0].alt and snap_bindings[0].shift
assert not any(
    kmi.idname == "paint.open_painter_camera_snap"
    for kmi in kmimg.keymap_items
), "Camera snap should only exist in 3D View"
from mathutils import Quaternion
identity_rotation = Quaternion()
region_3d = area.spaces.active.region_3d
window_region = next(region for region in area.regions if region.type == "WINDOW")
quarter_turn = spm._painter_camera_snap_rotation(
    identity_rotation, window_region.width * 0.25, 0, window_region.width, window_region.height
)
assert abs(quarter_turn.angle - math.pi / 2.0) < 1e-5
assert abs(quarter_turn.axis.z - 1.0) < 1e-5
quarter_pitch = spm._painter_camera_snap_rotation(
    identity_rotation, 0, -window_region.height * 0.25, window_region.width, window_region.height
)
assert abs(quarter_pitch.angle - math.pi / 2.0) < 1e-5
assert abs(quarter_pitch.axis.x - 1.0) < 1e-5
restored_rotation = spm._painter_camera_snap_rotation(
    identity_rotation, 0, 0, window_region.width, window_region.height
)
assert abs(restored_rotation.dot(identity_rotation)) > 0.99999
print("CHECK_6F_PAINTER_CAMERA_SNAP_OK")

# Painter Alt+mouse camera controls are confined to the mounted Open Painter 3D view.
camera_bindings = {
    (kmi.type, bool(kmi.alt), bool(kmi.shift), kmi.properties.action)
    for kmi in km3d.keymap_items
    if kmi.idname == "paint.open_painter_camera_control"
}
expected_camera_bindings = {
    ("LEFTMOUSE", True, False, "CAMERA_ORBIT"),
    ("MIDDLEMOUSE", True, False, "CAMERA_PAN"),
    ("RIGHTMOUSE", True, False, "CAMERA_ZOOM"),
}
assert camera_bindings == expected_camera_bindings, f"Unexpected Painter camera bindings: {camera_bindings}"
assert not any(
    kmi.idname == "paint.open_painter_camera_control"
    for kmi in kmimg.keymap_items
), "Painter camera bindings should only exist in 3D View"
assert all(hasattr(bpy.ops.view3d, name) for name in ("rotate", "move", "zoom"))
print("CHECK_6E_PAINTER_CAMERA_BINDINGS_OK")

# Painter Shift+RMB rotates the Open Painter 3D viewport environment.
environment_bindings = [
    kmi
    for kmi in km3d.keymap_items
    if kmi.idname == "paint.open_painter_environment_rotate"
]
assert len(environment_bindings) == 1
assert environment_bindings[0].type == "RIGHTMOUSE" and environment_bindings[0].shift
assert not any(
    kmi.idname == "paint.open_painter_environment_rotate"
    for kmi in kmimg.keymap_items
), "Environment rotation should be limited to the 3D viewport"
environment_shading = area.spaces.active.shading
saved_environment_rotation = environment_shading.studiolight_rotate_z
try:
    environment_start = 0.25
    environment_shading.studiolight_rotate_z = environment_start
    spm._apply_open_painter_environment_rotation(environment_shading, environment_start, 90)
    assert abs(environment_shading.studiolight_rotate_z - 1.8207963267948966) < 1e-5
    spm._apply_open_painter_environment_rotation(environment_shading, environment_start, 0)
    assert abs(environment_shading.studiolight_rotate_z - environment_start) < 1e-5
finally:
    environment_shading.studiolight_rotate_z = saved_environment_rotation
print("CHECK_6D_PAINTER_ENVIRONMENT_ROTATION_OK")

# Painter L toggles the last axis selected in the top brush/symmetry bar.
for keymap in (km3d, kmimg):
    assert any(
        kmi.idname == "paint.open_painter_symmetry_axis"
        and kmi.type == "L"
        and kmi.properties.action == "TOGGLE_ACTIVE"
        for kmi in keymap.keymap_items
    ), f"Missing Painter L symmetry binding in {keymap.name}"

symmetry_settings = scene.tool_settings.image_paint
saved_symmetry = (
    symmetry_settings.use_symmetry_x,
    symmetry_settings.use_symmetry_y,
    symmetry_settings.use_symmetry_z,
    spm._OPEN_PAINTER_SYMMETRY_AXIS,
)
try:
    symmetry_settings.use_symmetry_x = False
    symmetry_settings.use_symmetry_y = False
    symmetry_settings.use_symmetry_z = False
    axis, enabled = spm._toggle_open_painter_symmetry(bpy.context, "Y")
    assert axis == "Y" and enabled and symmetry_settings.use_symmetry_y
    axis, enabled = spm._toggle_open_painter_symmetry(bpy.context)
    assert axis == "Y" and not enabled and not symmetry_settings.use_symmetry_y
    axis, enabled = spm._toggle_open_painter_symmetry(bpy.context, "Z")
    assert axis == "Z" and enabled and symmetry_settings.use_symmetry_z
finally:
    symmetry_settings.use_symmetry_x, symmetry_settings.use_symmetry_y, symmetry_settings.use_symmetry_z = saved_symmetry[:3]
    spm._OPEN_PAINTER_SYMMETRY_AXIS = saved_symmetry[3]
print("CHECK_6C_PAINTER_SYMMETRY_TOGGLE_OK")

# Painter Ctrl-drag brush parameter gestures in both Open Painter editors.
expected_adjust_bindings = {
    ("RIGHTMOUSE", True, "SIZE_HARDNESS"),
    ("LEFTMOUSE", True, "FLOW_ROTATION"),
}
for keymap in (km3d, kmimg):
    actual_adjust_bindings = {
        (kmi.type, bool(kmi.ctrl), kmi.properties.action)
        for kmi in keymap.keymap_items
        if kmi.idname == "paint.open_painter_brush_adjust"
    }
    assert actual_adjust_bindings == expected_adjust_bindings, (
        f"Bad Ctrl-drag brush bindings in {keymap.name}: {actual_adjust_bindings}"
    )

adjust_brush = scene.tool_settings.image_paint.brush or bb.ensure_brush(bpy.context)
adjust_slot = adjust_brush.texture_slot
saved_adjust_values = (
    adjust_brush.size,
    adjust_brush.hardness,
    adjust_brush.flow,
    adjust_slot.angle,
)
try:
    adjust_brush.size = 100
    adjust_brush.hardness = 0.5
    adjust_brush.flow = 0.4
    adjust_slot.angle = 0.0
    size_start = {"size": 100.0, "hardness": 0.5}
    spm._apply_open_painter_brush_drag(adjust_brush, "SIZE_HARDNESS", size_start, 240, -60)
    assert adjust_brush.size == 200
    assert abs(adjust_brush.hardness - 0.75) < 1e-6
    flow_start = {"flow": 0.4, "angle": 0.0}
    spm._apply_open_painter_brush_drag(adjust_brush, "FLOW_ROTATION", flow_start, 150, 90)
    assert abs(adjust_brush.flow - 0.9) < 1e-6
    assert abs(adjust_slot.angle - 4.71238898038469) < 1e-6
finally:
    adjust_brush.size, adjust_brush.hardness, adjust_brush.flow, adjust_slot.angle = saved_adjust_values
print("CHECK_6B_PAINTER_BRUSH_GESTURES_OK")


addon_utils.disable("substance_painter_mode", default_set=False)
addon_utils.disable("bl_ext.user_default.open_painter", default_set=False)
remaining = [kmi.idname for kmi in km3d.keymap_items if kmi.idname.startswith("paint.") and "painter" in kmi.idname]
remaining += [kmi.idname for kmi in kmimg.keymap_items if kmi.idname == "paint.open_painter_stencil_bypass"]
assert not remaining, f"Leftover keymaps after unregister: {remaining}"
print("CHECK_6_KEYMAPS_AND_UNREGISTER_OK")
print("ALL_PARITY_CHECKS_PASSED")
