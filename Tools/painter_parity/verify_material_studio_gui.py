"""Self-closing GUI check: painting a mask on real colors, mask thumbnails, "+" menu.

blender --factory-startup --window-geometry 0 0 1700 1150 --python verify_material_studio_gui.py \
    -- <addons dir with ucupaint> <screenshot dir> [dir with a newer substance_painter_mode.py]
"""

import os
import sys
import traceback

import addon_utils
import bpy

bpy.context.preferences.view.show_splash = False  # must run before the window draws

ADDONS, OUT =sys.argv[sys.argv.index("--") + 1:][:2]
EXTRA = sys.argv[sys.argv.index("--") + 3:]
sys.path.insert(0, ADDONS)
sys.path.insert(0, os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender")))
# The studio module must come from this checkout, the painter add-on may come from EXTRA.
import atlas_material_studio as ams  # noqa: E402

sys.path[0:0] = EXTRA


def view():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == "VIEW_3D")
    return window, area


def region(area, kind):
    return next(r for r in area.regions if r.type == kind)


def in_view(window, area):
    return bpy.context.temp_override(window=window, area=area, region=region(area, "WINDOW"))


def shot(name):
    with bpy.context.temp_override(window=view()[0]):
        bpy.ops.screen.screenshot(filepath=os.path.join(OUT, name))
    print("SHOT", name)


def setup():
    bpy.context.preferences.view.ui_scale = 0.75
    addon_utils.enable("ucupaint", default_set=True)
    try:
        import substance_painter_mode
        substance_painter_mode.register()
    except Exception:
        traceback.print_exc()
    # Scripts cannot switch sidebar tabs, so show the studio in the default "Item" tab.
    for cls in ams.CLASSES:
        if issubclass(cls, bpy.types.Panel):
            cls.bl_category = "Item"
    for name in ("VIEW3D_PT_item_transform", "VIEW3D_PT_transform"):
        panel = getattr(bpy.types, name, None)
        if panel is not None:
            bpy.utils.unregister_class(panel)
    ams.register()
    for obj in list(bpy.data.objects):
        if obj.type == "MESH":
            bpy.data.objects.remove(obj)


def build():
    window, area = view()
    area.spaces.active.show_region_ui = True
    with in_view(window, area):
        scene = bpy.context.scene
        bpy.ops.mesh.primitive_cube_add(location=(30, 0, 0))
        scene.ams_color = (0.05, 0.35, 0.08)
        bpy.ops.ams.color_layer(target="NEW")
        moss = bpy.context.active_object.active_material
        moss.name = "이끼"
        bpy.ops.mesh.primitive_cube_add()
        obj = bpy.context.active_object
        scene.ams_color = (0.7, 0.18, 0.08)
        bpy.ops.ams.color_layer(target="NEW")
        obj.active_material.name = "벽돌"
        scene.ams_stack_source = moss
        bpy.ops.ams.stack_material(mix_name="이끼 낀 벽돌")
        yp = ams.yp_node_of(obj.active_material).node_tree.yp
        index = next(i for i, layer in enumerate(yp.layers) if layer.name == "이끼")
        bpy.ops.ams.paint(layer_index=index, mask_index=0)
        bpy.ops.view3d.view_selected()


def stroke():
    window, area = view()
    main = region(area, "WINDOW")
    ams._brush_color(bpy.context, (1.0, 1.0, 1.0))
    paint = bpy.context.tool_settings.image_paint
    for owner in (paint.brush, getattr(paint, "unified_paint_settings", None)):
        if owner is not None:
            owner.size = 90
    cx, cy = main.width // 2, main.height // 2
    spots = [(cx - 60 + i * 5, cy - 40 + i * 4) for i in range(24)]
    points = [{
        "name": "", "mouse": spot, "mouse_event": spot,
        "pressure": 1.0, "size": 90, "time": float(i), "is_start": i == 0,
        "location": (0, 0, 0), "x_tilt": 0.0, "y_tilt": 0.0,
    } for i, spot in enumerate(spots)]
    with in_view(window, area):
        image, _uv = ams._paint_target(bpy.context)
        before = ams.thumb_pixels(image).copy()
        options = {}
        if "override_location" in bpy.ops.paint.image_paint.get_rna_type().properties:
            options["override_location"] = True
        print("REGION", main.width, main.height, "options", options)
        print("RESULT", bpy.ops.paint.image_paint(stroke=points, **options))
        changed = int((abs(ams.thumb_pixels(image) - before) > 0.05).sum())
        print("STROKE thumbnail values changed:", changed, "dirty:", image.is_dirty)
        print("SHADING", area.spaces.active.shading.type, "MODE", bpy.context.mode)


def painted():
    shot("ms_paint.png")
    bpy.utils.unregister_class(ams.AMS_PT_material)  # bring the layer list on screen


def layers():
    shot("ms_masks.png")
    window, area = view()
    with in_view(window, area):
        bpy.ops.ams.effect_layer(kind="NOISE")


def effect():
    shot("ms_effect.png")
    window, area = view()
    for other in window.screen.areas:  # the "+ 믹스" button in the material tab
        if other.type == "PROPERTIES":
            other.spaces.active.context = "MATERIAL"
    with in_view(window, area):
        window.cursor_warp(window.width // 2, int(window.height * 0.7))
        bpy.ops.wm.call_menu(name="AMS_MT_mixed")


def menu():
    shot("ms_menu.png")


STEPS = [setup, build, stroke, painted, layers, effect, menu]


def run():
    try:
        STEPS.pop(0)()
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(1)
    sys.stdout.flush()
    if STEPS:
        return 4.0
    print("MATERIAL_STUDIO_GUI_OK")
    sys.stdout.flush()
    os._exit(0)


bpy.app.timers.register(run, first_interval=2.0, persistent=True)
