"""Self-closing GUI check of the ASSETS panel with real (simulated) mouse events.

blender.exe --factory-startup --no-window-focus --enable-event-simulate \
    --window-geometry 0 0 1900 1100 --python <this file> -- <dir with ucupaint> <output dir>

The Atlas add-ons always come from this checkout. Writes painter_assets.log and PNGs.
"""
import os
import sys
import traceback

import addon_utils
import bpy

bpy.context.preferences.view.show_splash = False

UCUPAINT, OUT = sys.argv[sys.argv.index("--") + 1:][:2]
REPO = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender"))
sys.path.insert(0, UCUPAINT)
sys.path.insert(0, REPO)
LOG = open(os.path.join(OUT, "painter_assets.log"), "w", encoding="utf-8")
FAILED = []


def say(*values):
    print(*values, file=LOG, flush=True)


def check(condition, message):
    say("PASS" if condition else "FAIL", message)
    if not condition:
        FAILED.append(message)


def window():
    return bpy.context.window_manager.windows[0]


def region_of(area):
    return next(r for r in area.regions if r.type == "WINDOW")


def view_area():
    return max((a for a in window().screen.areas if a.type == "VIEW_3D"),
               key=lambda a: a.width * a.height)


def in_area(area):
    return bpy.context.temp_override(window=window(), area=area, region=region_of(area))


def shot(name):
    with bpy.context.temp_override(window=window()):
        bpy.ops.screen.screenshot(filepath=os.path.join(OUT, name))


def model():
    return bpy.data.objects["Monkey"]


def yp():
    return ams.yp_node_of(model().active_material).node_tree.yp


def names():
    return [layer.name for layer in yp().layers]


def event(kind, value, at, **modifiers):
    window().event_simulate(type=kind, value=value, x=int(at[0]), y=int(at[1]), **modifiers)


def middle(widget, area):
    region = region_of(area)
    return region.x + widget.x + widget.w / 2, region.y + widget.y + widget.h / 2


def tile(kind, key):
    area = assets.panel_area(window().screen)
    region = region_of(area)
    with in_area(area):
        items = assets.build(bpy.context, region.width, region.height,
                             bpy.context.preferences.system.ui_scale)
    widget = next((w for w in items if w.action == ("asset", kind, key)), None)
    check(widget is not None, f"tile {kind}:{key} is visible")
    return middle(widget, area)


def row_point(name, part):
    """A point inside the named layer row; part 0 is its bottom edge, 1 its top."""
    area = apl.dock_area(window().screen)
    region = region_of(area)
    index = names().index(name)
    _, row_y, row_h = next(r for r in apl._state["rows"] if r[0] == index)
    return region.x + region.width * 0.6, region.y + row_y + row_h * part


def dock_point(part):
    area = apl.dock_area(window().screen)
    region = region_of(area)
    return region.x + region.width * 0.5, region.y + region.height * part


def view_point(fx=0.5, fy=0.5):
    region = region_of(view_area())
    return region.x + region.width * fx, region.y + region.height * fy


def drag(start, end):
    """One event batch per tick, like a hand moving the mouse."""
    middle_point = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    yield lambda: (event("MOUSEMOVE", "NOTHING", start), event("LEFTMOUSE", "PRESS", start))
    yield lambda: event("MOUSEMOVE", "NOTHING", middle_point)
    yield lambda: event("MOUSEMOVE", "NOTHING", end)
    yield lambda: event("LEFTMOUSE", "RELEASE", end)


def key(kind, at, **modifiers):
    event("MOUSEMOVE", "NOTHING", at)
    event(kind, "PRESS", at, **modifiers)
    event(kind, "RELEASE", at, **modifiers)


def mask_pixels():
    layer = yp().layers[yp().active_layer_index]
    source = ams._uc("common").get_mask_source(layer.masks[0])
    values = [0.0] * len(source.image.pixels)
    source.image.pixels.foreach_get(values)
    return values[0::4]


def scenario():
    global ams, apl, assets
    addon_utils.enable("ucupaint", default_set=True)
    import substance_painter_mode
    substance_painter_mode.register()
    import atlas_material_studio
    ams = atlas_material_studio
    ams.register()
    import atlas_painter_assets
    import atlas_painter_layers
    apl, assets = atlas_painter_layers, atlas_painter_assets
    say("modules from", os.path.dirname(assets.__file__))
    for item in list(bpy.data.objects):
        if item.type == "MESH":
            bpy.data.objects.remove(item)
    with in_area(view_area()):
        bpy.ops.mesh.primitive_monkey_add()
        bpy.context.active_object.name = "Monkey"
        bpy.ops.object.shade_smooth()
    blue = bpy.data.materials.new("My Blue")
    blue.use_nodes = True
    blue.use_fake_user = True
    bsdf = next(n for n in blue.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.02, 0.12, 0.8, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.2
    yield 2.0
    with in_area(view_area()):
        # The add-on picks the screen by whether Open Painter is installed; the user's is plain.
        apl.open_painter_installed = lambda: True
        bpy.ops.ams.painter_screen()
    yield 12.0
    check(apl.dock_area(window().screen) is not None, "layer stack dock opened")
    check(assets.panel_area(window().screen) is not None, "ASSETS panel opened")
    with in_area(view_area()):
        bpy.ops.view3d.view_axis(type="FRONT")
        bpy.ops.view3d.view_selected()
    yield 3.0
    preview = assets._preview_pixels(blue)
    check(preview is not None, "Blender rendered the file material ball")
    shot("01_assets_panel.png")

    for step in drag(tile("LIB", "gold"), dock_point(0.5)):
        step()
        yield 0.4
    yield 1.5
    check(names()[0].startswith("Gold"), f"gold dropped on the empty stack: {names()}")
    check(model().active_material.name.startswith("Monkey"), "object got a layered material")

    for step in drag(tile("LIB", "wood"), view_point()):
        step()
        yield 0.4
    yield 1.5
    check(names()[0].startswith("Walnut"), f"wood dropped on the model: {names()}")

    gold = next(n for n in names() if n.startswith("Gold"))
    steps = list(drag(tile("LIB", "rust"), row_point(gold, 0.8)))
    for index, step in enumerate(steps):
        step()
        yield 0.5
        if index == 2:
            check(apl._state["drop"] is not None, "insert line shown while dragging over rows")
            shot("02_dragging.png")
    yield 1.5
    order = names()
    check(order.index(next(n for n in order if n.startswith("Rusty"))) == order.index(gold) - 1,
          f"rust inserted just above gold: {order}")

    count = len(names())
    for step in drag(tile("LIB", "copper"), view_point(0.03, 0.04)):
        step()
        yield 0.4
    check(len(names()) == count, "drop on empty 3D space adds nothing")

    steps = list(drag(tile("LIB", "copper"), view_point()))[:3]
    for step in steps:
        step()
        yield 0.4
    key("ESC", view_point())
    event("LEFTMOUSE", "RELEASE", view_point())
    yield 0.6
    check(len(names()) == count and assets._state["drag"] is None, "Esc cancels a drag")

    for step in drag(tile("MAT", "My Blue"), view_point()):
        step()
        yield 0.4
    yield 1.5
    check(names()[0].startswith("My Blue"), f"file material dropped on the model: {names()}")
    check(bpy.data.materials.get("My Blue") is blue and ams.yp_node_of(blue) is None,
          "the dragged material itself is untouched")
    shot("03_materials_applied.png")

    # Black mask on the top layer, then paint white on it with the mouse in the 3D view.
    with in_area(view_area()):
        bpy.ops.ams.add_mask(kind="BLACK")
    yield 2.0
    check(model().mode == "TEXTURE_PAINT", "adding the mask starts painting on it")
    check(max(mask_pixels()) < 0.01, "new mask is black")
    shot("04_black_mask.png")
    start, end = view_point(0.40, 0.55), view_point(0.60, 0.55)
    for step in drag(start, end):
        step()
        yield 0.4
    yield 1.5
    painted = sum(1 for v in mask_pixels() if v > 0.5)
    check(painted > 0, f"white stroke reveals the layer ({painted} mask pixels)")
    shot("05_mask_painted.png")

    scene = bpy.context.scene
    check(scene.substance_painter_mode, "Painter screen switches the Painter keys on")

    def brush():
        return scene.tool_settings.image_paint.brush

    def size():
        unified = scene.tool_settings.image_paint.unified_paint_settings
        return unified.size if unified.use_unified_size else brush().size

    def rotation():
        view = view_area().spaces.active.region_3d
        return tuple(round(v, 3) for v in view.view_rotation)

    def location():
        view = view_area().spaces.active.region_3d
        return tuple(round(v, 3) for v in view.view_location)

    def distance():
        return round(view_area().spaces.active.region_3d.view_distance, 3)

    def press(label, kind, value, expect, at=None, **modifiers):
        before = value()
        key(kind, at or view_point(), **modifiers)
        yield 0.6
        check(expect(before, value()), f"{label}: {before} -> {value()}")

    changed = (lambda a, b: a != b)
    color = (lambda: round(brush().color[0], 2))
    yield from press("X flips mask white/black", "X", color, changed)
    yield from press("X flips back", "X", color, changed)
    yield from press("[ smaller brush", "LEFT_BRACKET", size, lambda a, b: b < a)
    yield from press("] larger brush", "RIGHT_BRACKET", size, lambda a, b: b > a)
    yield from press("4 polygon fill", "FOUR", lambda: scene.atlas_polygon_fill_active,
                     lambda a, b: b and not a)
    yield from press("1 paint", "ONE", lambda: scene.atlas_polygon_fill_active,
                     lambda a, b: a and not b)
    check(not model().data.use_paint_mask, "1 does not toggle Blender's face mask selection")
    yield from press("2 eraser paints black on a mask", "TWO", color, lambda a, b: b == 0.0)
    yield from press("1 paints white again", "ONE", color, lambda a, b: b == 1.0)
    yield from press("C next channel", "C", lambda: scene.substance_view_mode, changed)
    yield from press("M material view", "M", lambda: scene.substance_view_mode,
                     lambda a, b: b == "MATERIAL")

    for label, button, value in (("Alt+left orbit", "LEFTMOUSE", rotation),
                                 ("Alt+middle pan", "MIDDLEMOUSE", location),
                                 ("Alt+right zoom", "RIGHTMOUSE", distance),
                                 ("Ctrl+right brush size", "RIGHTMOUSE", size)):
        modifiers = {"ctrl": True} if label.startswith("Ctrl") else {"alt": True}
        before = value()
        start, end = view_point(0.4, 0.5), view_point(0.55, 0.62)
        event("MOUSEMOVE", "NOTHING", start)
        event(button, "PRESS", start, **modifiers)
        yield 0.4
        event("MOUSEMOVE", "NOTHING", end, **modifiers)
        yield 0.4
        event(button, "RELEASE", end, **modifiers)
        yield 0.6
        check(value() != before, f"{label}: {before} -> {value()}")
    yield from press("F frames the model", "F", lambda: (location(), distance()), changed)

    # Layer stack keys, with the pointer over the stack.
    over_stack = dock_point(0.1)
    count = len(names())
    yield from press("Ctrl+D duplicates", "D", lambda: len(names()),
                     lambda a, b: b == a + 1, over_stack, ctrl=True)
    yield from press("Delete removes", "DEL", lambda: len(names()),
                     lambda a, b: b == a - 1, over_stack)
    yield from press("Ctrl+Z undoes", "Z", lambda: len(names()),
                     lambda a, b: b == a + 1, view_point(), ctrl=True)
    yield from press("Ctrl+Y redoes", "Y", lambda: len(names()),
                     lambda a, b: b == a - 1, view_point(), ctrl=True)
    check(len(names()) == count, f"stack back to {count} layers: {names()}")
    yield from press("Ctrl+G groups", "G", lambda: len(names()),
                     lambda a, b: b == a + 1, over_stack, ctrl=True)
    shot("06_after_keys.png")


def run():
    steps = scenario()

    def tick():
        try:
            return next(steps)
        except StopIteration:
            say("FAILED", len(FAILED), FAILED)
        except Exception:
            say(traceback.format_exc())
            try:
                shot("zz_error.png")
            except Exception:
                pass
        LOG.close()
        os._exit(1 if FAILED else 0)

    bpy.app.timers.register(tick, first_interval=2.0)


run()
