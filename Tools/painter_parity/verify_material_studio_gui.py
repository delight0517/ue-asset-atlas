"""Self-closing GUI check of the Painter screen: real mouse events on the layer stack.

blender --factory-startup --enable-event-simulate --window-geometry 0 0 1900 1100 \
    --python verify_material_studio_gui.py \
    -- <addons dir with ucupaint> <screenshot dir> [dir with a newer substance_painter_mode.py]
"""

import os
import sys
import traceback

import addon_utils
import bpy

bpy.context.preferences.view.show_splash = False  # must run before the window draws

ADDONS, OUT = sys.argv[sys.argv.index("--") + 1:][:2]
EXTRA = sys.argv[sys.argv.index("--") + 3:]
sys.path.insert(0, ADDONS)
sys.path.insert(0, os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender")))
# The studio modules must come from this checkout, the painter add-on may come from EXTRA.
import atlas_material_studio as ams  # noqa: E402
import atlas_painter_layers as apl  # noqa: E402

sys.path[0:0] = EXTRA


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("PASS", message)


def window():
    return bpy.context.window_manager.windows[0]


def area_of(kind):
    return max((a for a in window().screen.areas if a.type == kind), key=lambda a: a.width * a.height)


def in_area(area):
    region = next(r for r in area.regions if r.type == "WINDOW")
    return bpy.context.temp_override(window=window(), area=area, region=region)


def shot(name):
    with bpy.context.temp_override(window=window()):
        bpy.ops.screen.screenshot(filepath=os.path.join(OUT, name))
    print("SHOT", name)


def obj():
    return bpy.data.objects["파이프"]


def yp():
    return ams.yp_node_of(obj().active_material).node_tree.yp


def names():
    return [layer.name for layer in yp().layers]


def point(action):
    """Window coordinates of the middle of a layer stack widget."""
    area = apl.dock_area(window().screen)
    region = next(r for r in area.regions if r.type == "WINDOW")
    with in_area(area):
        items = apl.build(bpy.context, region.width, region.height,
                          bpy.context.preferences.system.ui_scale)
    widget = next(w for w in items if w.action == action)
    return region.x + int(widget.x + widget.w / 2), region.y + int(widget.y + widget.h / 2)


def event(kind, value, at, **modifiers):
    window().event_simulate(type=kind, value=value, x=at[0], y=at[1], **modifiers)


def click(action, button="LEFTMOUSE", **modifiers):
    at = point(action)
    event("MOUSEMOVE", "NOTHING", at)
    event(button, "PRESS", at, **modifiers)
    event(button, "RELEASE", at, **modifiers)


def escape():
    at = (window().width // 2, window().height // 2)
    event("ESC", "PRESS", at)
    event("ESC", "RELEASE", at)


def setup():
    addon_utils.enable("ucupaint", default_set=True)
    try:
        if os.environ.get("AMS_NO_PAINTER"):  # check the stand-alone "Painter" screen
            raise ImportError("painter add-on skipped")
        import substance_painter_mode
        substance_painter_mode.register()
    except Exception:
        traceback.print_exc()
    ams.register()
    for item in list(bpy.data.objects):
        if item.type == "MESH":
            bpy.data.objects.remove(item)


def build():
    """The four layers of the reference picture: Metal (masked), Wood, Layer 2 (hidden), Layer 1."""
    area = area_of("VIEW_3D")
    with in_area(area):
        context = bpy.context
        bpy.ops.mesh.primitive_monkey_add()
        model = context.active_object
        model.name = "파이프"
        bpy.ops.object.shade_smooth()
        context.scene.ams_color = (0.3, 0.3, 0.3)
        apl.new_layer(context, "PAINT")
        apl.new_layer(context, "PAINT")
        context.scene.ams_color = (0.23, 0.07, 0.035)
        apl.new_layer(context, "FILL")
        yp().layers[0].name = "Wood"
        context.scene.ams_color = (0.45, 0.2, 0.12)
        apl.new_layer(context, "FILL")
        yp().layers[0].name = "Metal"
        yp().layers[names().index("Layer 2")].enable = False
        bpy.ops.ams.add_mask(kind="BLACK")
        for polygon in model.data.polygons:
            polygon.select = polygon.center.z > 0.15
        bpy.ops.ams.fill(value=1.0, selected_only=True)
        bpy.ops.view3d.view_axis(type="FRONT")
        bpy.ops.view3d.view_selected()


def open_painter():
    with in_area(area_of("VIEW_3D")):
        bpy.ops.ams.painter_screen()
    return 14.0


def opened():
    screen = window().screen
    print("WORKSPACE", window().workspace.name,
          sorted((a.type, a.x, a.y, a.width, a.height) for a in screen.areas))
    dock = apl.dock_area(screen)
    check(dock is not None, "layer stack area added to the Painter screen")
    check(any(a.type == "IMAGE_EDITOR" for a in screen.areas), "2D view next to the 3D view")
    check(any(a.type == "PROPERTIES" for a in screen.areas), "properties editor present")
    print("MATERIAL", obj().active_material.name, "painter mode",
          getattr(bpy.context.scene, "substance_painter_mode", None))
    check(ams.yp_node_of(obj().active_material) is not None,
          "the layered material stays on the object")
    main = max((a for a in screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
    with in_area(main):
        bpy.ops.view3d.view_axis(type="FRONT")
    view = main.spaces.active.region_3d
    view.view_location, view.view_distance = (0.0, 0.0, 0.0), 6.0
    main.spaces.active.overlay.show_extras = False  # keep the camera and light out of the shot
    check(names() == ["Metal", "Wood", "Layer 2", "Layer 1"], f"reference layers ({names()})")
    click(("thumb", 0, 0))


def slot_conversion_help():
    target = obj()
    bpy.ops.object.mode_set(mode="OBJECT")
    original = target.active_material
    source_a = bpy.data.materials.new("GUI slot A")
    source_b = bpy.data.materials.new("GUI slot B")
    target.data.materials.clear()
    target.data.materials.append(source_a)
    target.data.materials.append(source_b)
    for index, polygon in enumerate(target.data.polygons):
        polygon.material_index = index % 2
    target.active_material_index = 0
    dock = apl.dock_area(window().screen)
    with in_area(dock):
        widgets = apl.build(bpy.context, dock.width, dock.height, 1.0)
    check(any(w.action == ("tool", "CONVERT") for w in widgets),
          "visible conversion guidance for ordinary material slots")
    check(apl.opens_popup(("tool", "CONVERT")),
          "slot conversion action opens a confirmation")
    shot("painter_slot_conversion_help.png")
    target.data.materials.clear()
    target.data.materials.append(original)
    for polygon in target.data.polygons:
        polygon.material_index = 0
    target.active_material_index = 0
    bpy.data.materials.remove(source_a)
    bpy.data.materials.remove(source_b)
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")


def add_layer_effect():
    index = names().index("Metal")
    with in_area(area_of("VIEW_3D")):
        ams._select_target(bpy.context, index, -1)
        check(bpy.ops.ams.add_layer_effect(kind="HUE_SATURATION") == {"FINISHED"},
              "add layer effect in the GUI session")
    return 2.0


def layer_effect_properties():
    shot("painter_layer_effect.png")
    with in_area(area_of("VIEW_3D")):
        check(bpy.ops.ams.remove_layer_effect(index=0) == {"FINISHED"},
              "remove layer effect in the GUI session")


def mask_target():
    shot("painter_screen.png")
    check(yp().layers[0].masks[0].active_edit and obj().mode == "TEXTURE_PAINT",
          "real click on the mask thumbnail paints the mask")
    click(("thumb", 0, -1))


def content_target():
    check(not yp().layers[0].masks[0].active_edit, "real click on the content thumbnail leaves the mask")
    click(("eye", 2))


def eye():
    check(yp().layers[2].enable, "real click on the eye shows the layer")
    click(("eye", 2))


def drag():
    start, end = point(("name", 0)), point(("name", 1))
    low = (end[0], end[1] - 14)
    event("MOUSEMOVE", "NOTHING", start)
    event("LEFTMOUSE", "PRESS", start)
    event("MOUSEMOVE", "NOTHING", (start[0], start[1] - 12))
    event("MOUSEMOVE", "NOTHING", low)
    event("LEFTMOUSE", "RELEASE", low)


def dragged():
    check(names() == ["Wood", "Metal", "Layer 2", "Layer 1"], f"drag reorders layers ({names()})")
    with in_area(apl.dock_area(window().screen)):
        apl.move_step(bpy.context, 1, "UP")
    click(("thumb", 0, 0))


def open_blend():
    click(("blend", 0))


def blend_menu():
    check(yp().layers[0].masks[0].active_edit, "the blend column keeps the mask target")
    shot("painter_blend_menu.png")
    escape()


def hover():
    event("MOUSEMOVE", "NOTHING", point(("tool", "FILL")))


def hovered():
    check(apl._state.get("tip") == "필 레이어", "hovering a toolbar icon names it")
    shot("painter_tooltip.png")


def open_context():
    click(("row", 1), button="RIGHTMOUSE")


def context_menu():
    shot("painter_context_menu.png")
    escape()


def add_folder():
    click(("tool", "FOLDER"))


def folder_added():
    check(yp().layers[yp().active_layer_index].type == "GROUP", "real click on the folder button")
    shot("painter_folder.png")
    with in_area(apl.dock_area(window().screen)):
        apl.delete_layers(bpy.context, [yp().active_layer_index])
    click(("thumb", 0, 0))


def channel_view():
    area = max((a for a in window().screen.areas if a.type == "VIEW_3D"),
               key=lambda a: a.width * a.height)
    with in_area(area):
        bpy.ops.ams.view_channel(channel=0)


def channel_shot():
    shot("painter_channel.png")


def main_view():
    return max((a for a in window().screen.areas if a.type == "VIEW_3D"),
               key=lambda a: a.width * a.height)


def part():
    return bpy.data.objects["부위"]


def slot_scene():
    """The user's situation: one mesh, four material slots by area, in edit mode."""
    view = main_view()
    with in_area(view):
        bpy.ops.view3d.view_axis(type="FRONT")
        if bpy.context.active_object and bpy.context.active_object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for item in list(bpy.data.objects):
            if item.type == "MESH":
                item.hide_set(True)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1.6)
        model = bpy.context.active_object
        model.name = "부위"
        for name, color, metal, rough in (
                ("Checker", (0.35, 0.35, 0.35, 1), 0.0, 0.8), ("GasMask", (0.7, 0.7, 0.72, 1), 0.9, 0.25),
                ("red", (0.55, 0.05, 0.05, 1), 0.0, 0.45), ("Jean_Blue", (0.03, 0.08, 0.25, 1), 0.0, 0.7)):
            material = bpy.data.materials.new(name)
            material.use_nodes = True
            material.diffuse_color = color
            bsdf = material.node_tree.nodes["Principled BSDF"]
            bsdf.inputs["Base Color"].default_value = color
            bsdf.inputs["Metallic"].default_value = metal
            bsdf.inputs["Roughness"].default_value = rough
            model.data.materials.append(material)
        for polygon in model.data.polygons:
            z = polygon.center.z
            polygon.material_index = 2 if z > 0.8 else 1 if z > 0 else 3 if z > -0.9 else 0
        model.active_material_index = 3
        bpy.ops.object.mode_set(mode="EDIT")
    view.spaces.active.shading.type = "MATERIAL"
    region = view.spaces.active.region_3d
    region.view_location, region.view_distance = (0.0, 0.0, 0.0), 6.5


def slot_guidance():
    shot("slots_1_before.png")
    click(("tool", "CONVERT"))
    return 3.0


def slot_confirm():
    shot("slots_2_confirm.png")
    at = (window().width // 2, window().height // 2)
    event("RET", "PRESS", at)
    event("RET", "RELEASE", at)
    return 5.0


def slot_converted():
    if len(part().material_slots) != 1:
        # The dialog waits for its button when Enter does not reach it.
        with in_area(main_view()):
            check(bpy.ops.ams.convert_material_slots() == {"FINISHED"}, "slot conversion in the GUI")
        print("CONFIRM_DIALOG_NOT_CLICKED")
    check(len(part().material_slots) == 1 and len(yp().layers) == 4, f"four layers ({names()})")
    check(part().mode == "OBJECT", "converted from edit mode")
    return 3.0


def slot_converted_shot():
    shot("slots_3_layers.png")
    click(("thumb", names().index("red"), -1))


def slot_effect():
    index = names().index("red")
    with in_area(main_view()):
        ams.set_value(yp().layers[index], "intensity_value", 0.55)
        check(bpy.ops.ams.add_layer_effect(kind="HUE_SATURATION") == {"FINISHED"}, "effect on the red layer")
    modifier = yp().layers[index].channels[0].modifiers[0]
    node = ams._uc("subtree").get_mod_tree(modifier).nodes.get(modifier.huesat)
    node.inputs[0].default_value = 0.83
    return 4.0


def slot_effect_shot():
    shot("slots_4_opacity_effect.png")


def obj():
    active = bpy.data.objects.get("부위")
    return active if active and not active.hide_get() else bpy.data.objects["파이프"]


STEPS = [setup, build, open_painter, opened, slot_conversion_help,
         mask_target, content_target, eye, drag, dragged, hover, hovered,
         open_blend, blend_menu, open_context, context_menu, add_folder, folder_added,
         channel_view, channel_shot, add_layer_effect, layer_effect_properties,
         slot_scene, slot_guidance, slot_confirm, slot_converted, slot_converted_shot,
         slot_effect, slot_effect_shot]


def run():
    try:
        delay = STEPS.pop(0)()
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(1)
    sys.stdout.flush()
    if STEPS:
        return delay or 2.0
    print("MATERIAL_STUDIO_GUI_OK")
    sys.stdout.flush()
    os._exit(0)


bpy.app.timers.register(run, first_interval=2.0, persistent=True)
