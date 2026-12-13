"""Self-closing GUI check: change a fill layer's color with real (simulated) clicks.

Same command line as verify_painter_assets.py, whose helpers it reuses:

blender.exe --factory-startup --no-window-focus --enable-event-simulate \
    --window-geometry 0 0 1900 1100 --python <this file> -- <dir with ucupaint> <output dir>
"""
import os

_BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_painter_assets.py")
with open(_BASE, encoding="utf-8") as _handle:
    _source = _handle.read().replace("\nrun()\n", "\n").replace(
        '"painter_assets.log"', '"fill_color.log"')
exec(compile(_source, _BASE, "exec"))


def pixels(name):
    """Screenshot as (width, height, floats); row 0 is the bottom of the window."""
    shot(name)
    image = bpy.data.images.load(os.path.join(OUT, name))
    width, height = image.size
    data = [0.0] * len(image.pixels)
    image.pixels.foreach_get(data)
    bpy.data.images.remove(image)
    return width, height, data


def rgb_at(shot_data, point):
    width, _, data = shot_data
    i = (int(point[1]) * width + int(point[0])) * 4
    return tuple(round(data[i + c] * 255) for c in range(3))


def find_color(shot_data, rgb, area, tolerance=6):
    """Points of an area that show this color."""
    return [(x, y)
            for y in range(area.y, area.y + area.height, 2)
            for x in range(area.x, area.x + area.width, 3)
            if all(abs(a - b) <= tolerance for a, b in zip(rgb_at(shot_data, (x, y)), rgb))]


def click(at):
    event("MOUSEMOVE", "NOTHING", at)
    event("LEFTMOUSE", "PRESS", at)
    event("LEFTMOUSE", "RELEASE", at)


def dock_widget(action):
    area = apl.dock_area(window().screen)
    region = region_of(area)
    with in_area(area):
        items = apl.build(bpy.context, region.width, region.height,
                          bpy.context.preferences.system.ui_scale)
    return middle(next(w for w in items if w.action == action), area)


def forehead():
    # Above the origin dot and 3D cursor that sit in the middle of the view.
    return view_point(0.5, 0.58)


def picker_open(props):
    screen = pixels("picker_check.png")
    return len([1 for y in range(props.y, window().height, 6)
                for x in range(props.x, props.x + props.width, 6)
                if (lambda c: max(c) - min(c) > 110 and c[1] > c[0] + 80)(rgb_at(screen, (x, y)))]) > 10


def fill_color():
    layer = yp().layers[yp().active_layer_index]
    source = ams._uc("common").get_layer_source(layer)
    return tuple(round(v, 3) for v in source.outputs[0].default_value[:3])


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
    say("modules from", os.path.dirname(apl.__file__))
    for item in list(bpy.data.objects):
        if item.type == "MESH":
            bpy.data.objects.remove(item)
    with in_area(view_area()):
        bpy.ops.mesh.primitive_monkey_add()
        bpy.context.active_object.name = "Monkey"
        bpy.ops.object.shade_smooth()
    yield 2.0
    with in_area(view_area()):
        apl.open_painter_installed = lambda: True
        bpy.ops.ams.painter_screen()
    yield 12.0
    with in_area(view_area()):
        bpy.ops.view3d.view_axis(type="FRONT")
        bpy.ops.view3d.view_selected()
    yield 3.0

    click(dock_widget(("tool", "FILL")))
    yield 3.0
    check(len(names()) == 1 and names()[0].startswith("Fill"), f"fill button adds a layer: {names()}")
    before = fill_color()
    screen_before = pixels("fill_1_added.png")
    props = next(a for a in window().screen.areas if a.type == "PROPERTIES")
    # sRGB of the default scene.ams_color (0.5, 0.3, 0.15)
    hits = find_color(screen_before, (188, 149, 108), props)
    check(bool(hits), f"Base Color swatch is visible in the properties ({len(hits)} points)")
    if not hits:
        return
    swatch = hits[len(hits) // 2]
    say("swatch", swatch, "color", before, "model", rgb_at(screen_before, forehead()))
    event("MOUSEMOVE", "NOTHING", swatch)
    yield 0.4
    click(swatch)
    yield 2.0
    screen_picker = pixels("fill_2_picker.png")
    wheel = [(x, y)
             for y in range(props.y, window().height, 3)
             for x in range(props.x, props.x + props.width, 3)
             if (lambda c: c[2] > 130 and c[2] - max(c[0], c[1]) > 80)(rgb_at(screen_picker, (x, y)))]
    check(bool(wheel), f"clicking the swatch opens a color picker ({len(wheel)} blue points)")
    if not wheel:
        return
    blue_at = wheel[len(wheel) // 2]
    event("MOUSEMOVE", "NOTHING", blue_at)
    yield 0.4
    click(blue_at)
    yield 1.0
    # Blender's color picker stays until a click outside it: use the empty 2D view.
    flat = region_of(next(a for a in window().screen.areas if a.type == "IMAGE_EDITOR"))
    outside = (flat.x + flat.width * 0.5, flat.y + flat.height * 0.15)
    event("MOUSEMOVE", "NOTHING", outside)
    yield 0.5
    click(outside)
    yield 1.0
    event("MOUSEMOVE", "NOTHING", view_point())
    yield 2.0
    check(not picker_open(props), "a click outside closes the picker")
    after = fill_color()
    screen_after = pixels("fill_3_blue.png")
    check(after[2] > after[0] * 2, f"picking blue changes the fill color: {before} -> {after}")
    seen = rgb_at(screen_after, forehead())
    check(seen[2] > seen[0] + 40, f"the model turns blue: {seen}")
    dock = apl.dock_area(window().screen)
    shade = tuple(round(apl._srgb(v) * 255) for v in after)
    check(bool(find_color(screen_after, shade, dock)), f"the layer thumbnail shows the new color {shade}")

    key("Z", view_point(), ctrl=True)
    yield 2.0
    check(fill_color() == before, f"Ctrl+Z restores the old color: {fill_color()}")
    seen = rgb_at(pixels("fill_4_undone.png"), forehead())
    check(seen[0] > seen[2] + 40, f"the model is brown again: {seen}")
    key("Y", view_point(), ctrl=True)
    yield 2.0
    check(fill_color() == after, f"Ctrl+Y brings the blue back: {fill_color()}")

    # A second fill layer keeps its own color; selecting the first one shows that one again.
    click(dock_widget(("tool", "FILL")))
    yield 3.0
    check(len(names()) == 2 and fill_color() == before, f"second fill layer: {names()} {fill_color()}")
    click(dock_widget(("name", 1)))
    yield 2.0
    screen_first = pixels("fill_5_first_selected.png")
    check(yp().active_layer_index == 1 and fill_color() == after, f"first layer selected: {fill_color()}")
    check(len(find_color(screen_first, shade, props)) > 100, "properties show the selected layer's color")


run()
