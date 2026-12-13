"""Self-closing GUI check: Painter screen layout, tool bar and shortcuts with simulated events.

Same command line as verify_painter_assets.py, whose helpers (and those of
verify_fill_color.py) it reuses:

blender.exe --factory-startup --no-window-focus --enable-event-simulate \
    --window-geometry 0 0 1900 1100 --python <this file> -- <dir with ucupaint> <output dir>
"""
import json
import math
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_BASE = os.path.join(_HERE, "verify_fill_color.py")
with open(_BASE, encoding="utf-8") as _handle:
    _source = _handle.read().replace("\nrun()\n", "\n")
_source = _source.replace('"fill_color.log"', '"painter_layout.log"')
exec(compile(_source, _BASE, "exec"))


def screen():
    return window().screen


def central():
    return [a.type for a in toolbar.views(screen())]


def area_of(kind):
    return next(a for a in screen().areas if a.type == kind)


def at_in(kind, fx=0.5, fy=0.5):
    region = region_of(area_of(kind))
    return region.x + region.width * fx, region.y + region.height * fy


def scene():
    return bpy.context.scene


def brush():
    return scene().tool_settings.image_paint.brush


def tool():
    with in_area(toolbar.views(screen())[0]):
        return toolbar.current_tool(bpy.context)


def press(name, at=None, **modifiers):
    say("press", name, modifiers, "modal:", [o.bl_idname for o in window().modal_operators],
        "mode", model().mode)
    key(name, at or at_in("VIEW_3D"), **modifiers)
    yield 1.2


def pull(button, dx, dy, at=None, **modifiers):
    start = at or at_in("VIEW_3D")
    event("MOUSEMOVE", "NOTHING", start)
    event(button, "PRESS", start, **modifiers)
    yield 0.4
    for part in (0.5, 1.0):
        event("MOUSEMOVE", "NOTHING", (start[0] + dx * part, start[1] + dy * part), **modifiers)
        yield 0.3
    event(button, "RELEASE", (start[0] + dx, start[1] + dy), **modifiers)
    yield 0.8


def held_pull(button, dx, dy, shift=False):
    """S held down while dragging."""
    at = at_in("VIEW_3D")
    event("MOUSEMOVE", "NOTHING", at)
    event("S", "PRESS", at)
    yield 0.4
    for wait in pull(button, dx, dy, shift=shift):
        yield wait
    event("S", "RELEASE", at)
    yield 0.6


def uv_on_screen():
    """Window rectangle of the 0..1 UV square in the 2D view."""
    region = region_of(area_of("IMAGE_EDITOR"))
    low = region.view2d.view_to_region(0.0, 0.0, clip=False)
    high = region.view2d.view_to_region(1.0, 1.0, clip=False)
    return region, low, high


def check_uv_fit(label):
    region, low, high = uv_on_screen()
    inside = low[0] >= -2 and low[1] >= -2 and high[0] <= region.width + 2 \
        and high[1] <= region.height + 2
    fill = (high[0] - low[0]) / min(region.width, region.height)
    check(inside and fill > 0.6, f"{label}: whole UV square fills the 2D view "
          f"(low {low}, high {high}, region {region.width}x{region.height})")


def painted():
    layer = yp().layers[yp().active_layer_index]
    image = ams._uc("common").get_layer_source(layer).image
    values = [0.0] * len(image.pixels)
    image.pixels.foreach_get(values)
    return sum(1 for v in values[3::4] if v > 0.05)


def make_image(name, size=64):
    image = bpy.data.images.new(name, size, size)
    image.pixels.foreach_set([(x + y) % 2 * 1.0 for y in range(size)
                              for x in range(size) for _ in range(4)])
    return image


def check_layout():
    order = sorted(screen().areas, key=lambda a: a.x)
    kinds = [a.type for a in order]
    say("areas", [(a.type, a.x, a.y, a.width, a.height) for a in order])
    panel = assets.panel_area(screen())
    view, flat = area_of("VIEW_3D"), area_of("IMAGE_EDITOR")
    dock, props = apl.dock_area(screen()), area_of("PROPERTIES")
    check(panel.x < view.x < flat.x < dock.x, f"ASSETS, 3D, 2D, right column: {kinds}")
    check(dock.y > props.y and abs(dock.x - props.x) < 5, "layers sit above properties")
    check(len(screen().areas) == 5, f"no timeline or outliner: {kinds}")
    space = view.spaces.active
    check(not space.show_region_header and not space.show_region_toolbar
          and not space.show_region_asset_shelf, "3D view: Blender header, toolbar, shelf hidden")
    check(space.show_region_tool_header, "3D view: the option bar is shown")
    check(not space.overlay.show_floor and not space.overlay.show_extras,
          "3D view: no grid, camera or lamp")
    check(not flat.spaces.active.show_region_header
          and flat.spaces.active.show_region_tool_header, "2D view: only the option bar")
    check(props.spaces.active.context == "PHYSICS" and not props.spaces.active.show_region_header,
          "properties shows the Painter panel only")
    region = region_of(dock)
    with in_area(dock):
        items = apl.build(bpy.context, region.width, region.height, 1.0)
    title = next((w for w in items if w.data.get("text") == "TEXTURE SET LIST"), None)
    tab = next(w for w in items if w.action == ("tab", "LAYERS"))
    check(title is not None and title.y > tab.y, "TEXTURE SET LIST is above the LAYERS tab")


def scenario():
    global ams, apl, assets, toolbar
    addon_utils.enable("ucupaint", default_set=True)
    import substance_painter_mode
    substance_painter_mode.register()
    import atlas_material_studio
    ams = atlas_material_studio
    ams.register()
    import atlas_painter_assets
    import atlas_painter_layers
    import atlas_painter_toolbar
    apl, assets, toolbar = atlas_painter_layers, atlas_painter_assets, atlas_painter_toolbar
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
    yield 14.0
    check_layout()
    check_uv_fit("first open")
    shot("01_first_open.png")

    with in_area(view_area()):
        assets.apply_asset(bpy.context, "LIB", "gold", model())
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    yield 2.0
    with in_area(view_area()):
        bpy.ops.ams.add_paint_layer("EXEC_DEFAULT")
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    yield 3.0
    check(model().mode == "TEXTURE_PAINT", "texture paint mode")
    dock = apl.dock_area(screen())
    region = region_of(dock)
    with in_area(dock):
        items = apl.build(bpy.context, region.width, region.height, 1.0)
    check(any(w.action == ("set", 0) for w in items), "texture set list shows the material")
    check(area_of("VIEW_3D").regions is not None and not any(
        r.type == "ASSET_SHELF" and r.height > 1 for r in area_of("VIEW_3D").regions),
        "brush shelf stays closed in paint mode")
    check_uv_fit("after the first paint layer")
    shot("02_painting.png")

    # View layout keys.
    yield from press("F2")
    check(central() == ["VIEW_3D"], f"F2 shows the 3D view only: {central()}")
    check(assets.panel_area(screen()) is not None and apl.dock_area(screen()) is not None,
          "F2 keeps ASSETS and layers")
    shot("03_only_3d.png")
    yield from press("F3")
    check(central() == ["IMAGE_EDITOR"], f"F3 shows the 2D view only: {central()}")
    check(assets.panel_area(screen()) is not None, "F3 keeps ASSETS")
    yield 1.5
    check_uv_fit("F3")
    shot("04_only_2d.png")
    yield from press("F1", at_in("IMAGE_EDITOR"))
    yield 1.5
    check(central() == ["VIEW_3D", "IMAGE_EDITOR"], f"F1 shows 3D|2D again: {central()}")
    check_uv_fit("F1")
    yield from press("F4")
    check(central() == ["IMAGE_EDITOR", "VIEW_3D"], f"F4 swaps the views: {central()}")
    shot("05_swapped.png")
    yield from press("F4")
    check(central() == ["VIEW_3D", "IMAGE_EDITOR"], f"F4 swaps back: {central()}")

    # Tools: keys and the tool bar.
    for name, expected in (("TWO", "TOOL_ERASER"), ("FOUR", "TOOL_FILL"), ("FIVE", "TOOL_SMEAR"),
                           ("SIX", "TOOL_CLONE"), ("ONE", "TOOL_PAINT")):
        yield from press(name)
        check(tool() == expected, f"key {name}: {tool()}")
    yield from press("FIVE", at_in("IMAGE_EDITOR"))
    check(tool() == "TOOL_SMEAR", f"key 5 over the 2D view: {tool()}")
    yield from press("ONE", at_in("IMAGE_EDITOR"))
    check(tool() == "TOOL_PAINT", f"key 1 over the 2D view: {tool()}")
    panel = assets.panel_area(screen())
    region = region_of(panel)
    with in_area(panel):
        items = assets.build(bpy.context, region.width, region.height,
                             bpy.context.preferences.system.ui_scale)
    for action in ("TOOL_ERASER", "TOOL_FILL", "TOOL_PAINT"):
        widget = next(w for w in items if w.action == ("painter_tool", action))
        click(middle(widget, panel))
        yield 1.2
        check(tool() == action, f"tool bar button {action}: {tool()}")

    # Projection (3) and stencil (S).
    color_image = make_image("proj")
    probe = bpy.data.textures.new("Atlas Color Stencil", "IMAGE")
    probe.image = color_image
    yield from press("THREE")
    check(tool() == "PROJECTION", f"3 selects the projection tool: {tool()}")
    check(brush().library is None, "projection uses an editable brush")
    shot("07_projection.png")
    yield from press("ONE")
    check(tool() == "TOOL_PAINT" and brush().texture is None, "1 leaves projection")

    with in_area(view_area()):
        toolbar.set_stencil(bpy.context, "MASK", make_image("sten"))
    yield 1.0
    before = tuple(brush().mask_stencil_pos)
    for wait in held_pull("MIDDLEMOUSE", 60, 40):
        yield wait
    moved = tuple(brush().mask_stencil_pos)
    check(abs(moved[0] - before[0] - 60) < 3 and abs(moved[1] - before[1] - 40) < 3,
          f"S+middle drag moves the stencil: {before} -> {moved}")
    size = tuple(brush().mask_stencil_dimension)
    for wait in held_pull("RIGHTMOUSE", 100, 0):
        yield wait
    check(brush().mask_stencil_dimension[0] > size[0] * 1.2,
          f"S+right drag scales: {size} -> {tuple(brush().mask_stencil_dimension)}")
    angle = brush().mask_texture_slot.angle
    for wait in held_pull("LEFTMOUSE", 80, 120):
        yield wait
    turned = brush().mask_texture_slot.angle
    check(abs(turned - angle) > 0.05, f"S+left drag rotates: {angle:.2f} -> {turned:.2f}")
    for wait in held_pull("LEFTMOUSE", -120, 90, shift=True):
        yield wait
    quarter = brush().mask_texture_slot.angle / (math.pi / 2)
    check(abs(quarter - round(quarter)) < 0.01, f"Shift+S rotates in 90 degree steps: {quarter}")
    shot("08_stencil.png")
    with in_area(view_area()):
        toolbar.clear_stencil(bpy.context, "MASK")

    # Drag gestures.
    yield from press("ONE")
    brush().strength, brush().hardness = 0.5, 0.5
    say("ctrl+right items", [
        (km.name, item.idname, item.active)
        for km in bpy.context.window_manager.keyconfigs.user.keymaps
        if km.name in {"Image Paint", "3D View", "Window", "Screen", "3D View Generic"}
        for item in km.keymap_items
        if item.type == "RIGHTMOUSE" and item.ctrl and not item.shift])
    size_owner = scene().tool_settings.image_paint.unified_paint_settings
    size_owner = size_owner if size_owner.use_unified_size else brush()
    size_owner.size = 80
    flow, angle = brush().strength, brush().texture_slot.angle
    for wait in pull("LEFTMOUSE", 90, 45, ctrl=True):
        yield wait
    check(brush().strength > flow + 0.2 and brush().texture_slot.angle != angle,
          f"Ctrl+left drag: flow {brush().strength:.2f}, angle {brush().texture_slot.angle:.2f}")
    for wait in pull("RIGHTMOUSE", 120, 60, ctrl=True):
        yield wait
    check(size_owner.size > 95 and brush().hardness > 0.6,
          f"Ctrl+right drag: size {size_owner.size}, hardness {brush().hardness:.2f}")
    brush().spacing = 10
    for wait in pull("RIGHTMOUSE", -40, 60, shift=True):
        yield wait
    check(brush().spacing > 20, f"Shift+right drag keeps alpha/spacing: {brush().spacing}")
    shading = area_of("VIEW_3D").spaces.active.shading
    turn = shading.studiolight_rotate_z
    for wait in pull("RIGHTMOUSE", 120, 0, ctrl=True, shift=True):
        yield wait
    check(abs(shading.studiolight_rotate_z - turn) > 0.4,
          f"Ctrl+Shift+right drag turns the environment: {shading.studiolight_rotate_z:.2f}")

    # Cameras.
    view = area_of("VIEW_3D").spaces.active.region_3d
    start = view.view_rotation.copy()
    for wait in pull("LEFTMOUSE", 80, 30, alt=True):
        yield wait
    check(view.view_rotation.rotation_difference(start).angle > 0.1, "Alt+left rotates the camera")
    with in_area(view_area()):
        bpy.ops.view3d.view_axis(type="FRONT")
    yield 1.5
    start = view.view_rotation.copy()
    region = region_of(area_of("VIEW_3D"))
    for wait in pull("LEFTMOUSE", region.width * 0.27, 0, alt=True, shift=True):
        yield wait
    yield 1.0
    angle = view.view_rotation.rotation_difference(start).angle
    check(abs(angle - math.pi / 2) < 0.02, f"Alt+Shift+left snaps 90 degrees: {angle:.3f}")
    location = view.view_location.copy()
    for wait in pull("LEFTMOUSE", 60, 20, alt=True, ctrl=True):
        yield wait
    check((view.view_location - location).length > 0.01, "Ctrl+Alt+left pans")
    distance = view.view_distance
    for wait in pull("RIGHTMOUSE", 0, 80, alt=True):
        yield wait
    check(abs(view.view_distance - distance) > 0.05, "Alt+right zooms")
    yield from press("F")
    check(model().mode == "TEXTURE_PAINT", "F frames the model")

    # 2D view camera.
    at = at_in("IMAGE_EDITOR")
    _, low, high = uv_on_screen()
    for wait in pull("MIDDLEMOUSE", 70, 30, at=at, alt=True):
        yield wait
    _, moved, _ = uv_on_screen()
    check(abs(moved[0] - low[0] - 70) < 12, f"2D Alt+middle pans: {low} -> {moved}")
    _, low, high = uv_on_screen()
    for wait in pull("RIGHTMOUSE", 0, 90, at=at, alt=True):
        yield wait
    _, small, big = uv_on_screen()
    check(abs((big[0] - small[0]) - (high[0] - low[0])) > 10, "2D Alt+right zooms")
    yield from press("F", at)
    yield 1.0
    check_uv_fit("2D F")

    # Toggles and view keys.
    paint = scene().tool_settings.image_paint
    paint.use_symmetry_x = False
    yield from press("L")
    check(paint.use_symmetry_x, "L turns symmetry on")
    yield from press("L")
    check(not paint.use_symmetry_x, "L turns it off")
    yield from press("D")
    check(brush().use_smooth_stroke, "D turns lazy mouse on")
    yield from press("D")
    yield from press("F6")
    check(view.view_perspective == "ORTHO", "F6 orthographic")
    yield from press("F5")
    check(view.view_perspective == "PERSP", "F5 perspective")
    yield from press("F10")
    check(shading.type == "RENDERED", "F10 rendered view")
    yield from press("F10")
    check(shading.type == "MATERIAL", "F10 back")

    size = size_owner.size
    yield from press("RIGHT_BRACKET")
    check(size_owner.size > size, f"] bigger brush: {size} -> {size_owner.size}")
    yield from press("LEFT_BRACKET")
    check(size_owner.size < size_owner.size + 1 and size_owner.size <= size + 2, "[ smaller brush")

    # Channel and mesh map keys.
    modes = []
    for name, extra in (("C", {}), ("C", {}), ("C", {"shift": True}), ("M", {}),
                        ("B", {}), ("B", {}), ("B", {"shift": True}), ("M", {})):
        yield from press(name, **extra)
        modes.append((scene().substance_view_mode, apl.viewed_channel(yp())))
    say("view modes", modes)
    shown = [channel for _, channel in modes[:3]]
    check(shown == [0, 1, 0], f"C / Shift+C step the shown channel: {shown}")
    check(modes[3][0] == "MATERIAL" and modes[3][1] == -1, f"M shows the material: {modes[3]}")
    check(modes[4] != modes[5] and modes[6] == modes[4], f"B / Shift+B step mesh maps: {modes[4:7]}")

    # Color picker and straight lines.
    unified = scene().tool_settings.image_paint.unified_paint_settings
    colored = unified if unified.use_unified_color else brush()
    say("unified colour", unified.use_unified_color)
    colored.color = brush().color = (0.0, 0.0, 1.0)
    yield from press("P")
    say("picking", [o.bl_idname for o in window().modal_operators])
    click(at_in("VIEW_3D", 0.5, 0.55))
    yield 1.5
    say("after pick", [o.bl_idname for o in window().modal_operators], tuple(colored.color))
    with in_area(view_area()):
        region = region_of(view_area())
        at = at_in("VIEW_3D", 0.5, 0.55)
        result = bpy.ops.paint.sample_color(
            "EXEC_DEFAULT", location=(int(at[0] - region.x), int(at[1] - region.y)), merged=True)
    say("direct sample", result, tuple(colored.color), tuple(unified.color))
    picked = tuple(round(v, 2) for v in colored.color)
    check(picked != (0.0, 0.0, 1.0), f"P then click picks a color: {picked}")

    colored.color = brush().color = (0.0, 0.0, 1.0)
    brush().strength = 1.0
    size_owner.size = 30
    start_count = painted()
    for wait in pull("LEFTMOUSE", 110, 0, at=at_in("VIEW_3D", 0.35, 0.55), shift=True):
        yield wait
    yield 1.0
    line_count = painted()
    check(line_count > start_count + 50, f"Shift+drag paints a line: {start_count} -> {line_count}")
    end = at_in("VIEW_3D", 0.5, 0.45)
    event("MOUSEMOVE", "NOTHING", end)
    event("LEFTMOUSE", "PRESS", end, shift=True)
    event("LEFTMOUSE", "RELEASE", end, shift=True)
    yield 1.5
    check(painted() > line_count, f"Shift+click continues from the last point: {painted()}")
    shot("09_lines.png")
    yield from press("Z", ctrl=True)
    yield 1.0
    check(painted() <= line_count, f"Ctrl+Z undoes the line: {painted()}")

    # Mask keys: X, Y / U / I.
    with in_area(view_area()):
        bpy.ops.ams.add_mask(kind="BLACK")
    yield 2.0
    mask = yp().layers[yp().active_layer_index].masks[0]
    value = tuple(brush().color)[0]
    yield from press("X")
    check(abs(tuple(brush().color)[0] - value) > 0.5, f"X flips black/white: {value}")
    def quick():
        raw = scene().get("_atlas_substance_quick_mask_state", "")
        if not raw:
            return None
        name = json.loads(raw).get("mask")
        return next((m for layer in yp().layers for m in layer.masks if m.name == name), None)

    yield from press("Y")
    check(quick() is not None, "Y creates a quick mask")
    if quick() is not None:
        editing = quick().active_edit
        yield from press("U")
        check(quick() is not None and quick().active_edit != editing,
              f"U toggles quick mask editing: {editing} -> {quick() and quick().active_edit}")
        yield from press("U")
        count = len(quick().modifiers)
        yield from press("I")
        check(quick() is not None and len(quick().modifiers) > count,
              f"I inverts the quick mask: {count} -> {quick() and len(quick().modifiers)}")
        yield from press("Y")
        check(quick() is None, "Y clears the quick mask")

    # Task keys and export.
    yield from press("F9")
    check(model().mode == "TEXTURE_PAINT", "F9 painting")
    windows = len(bpy.context.window_manager.windows)
    areas_before = [a.type for a in screen().areas]
    yield from press("F8")
    yield 1.5
    say("F8 windows", windows, len(bpy.context.window_manager.windows), areas_before,
        [a.type for a in screen().areas])
    shot("10_after_f8.png")
    # The bake settings are a popup: Esc closes it.
    event("ESC", "PRESS", at_in("VIEW_3D"))
    event("ESC", "RELEASE", at_in("VIEW_3D"))
    yield 1.0
    for extra_window in list(bpy.context.window_manager.windows)[1:]:
        with bpy.context.temp_override(window=extra_window):
            bpy.ops.wm.window_close()
    yield 1.0

    folder = os.path.join(OUT, "export")
    with in_area(view_area()):
        result = bpy.ops.ams.painter_export("EXEC_DEFAULT", directory=folder, size="512")
    yield 3.0
    files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    check(result == {"FINISHED"} and any(f.endswith("Color.png") for f in files),
          f"export writes PNG files: {files}")
    check(not yp().use_baked, "layers stay editable after the export")
    check(model().mode == "TEXTURE_PAINT", "export returns to paint mode")

    # Polygon fill option bar, then the screen as a whole.
    yield from press("FOUR")
    shot("11_polygon_fill_bar.png")
    yield from press("ONE")
    yield from press("TAB")
    check(screen().show_fullscreen, "Tab hides the panels")
    check(model().mode == "TEXTURE_PAINT", "Tab does not leave paint mode")
    shot("06_tab.png")
    yield from press("TAB", (window().width / 2, window().height / 2))
    yield 1.5
    check(not screen().show_fullscreen and len(screen().areas) == 5, "Tab brings the panels back")
    yield from press("FIVE", at_in("IMAGE_EDITOR"))
    yield from press("ONE", at_in("VIEW_3D"))
    check(tool() == "TOOL_PAINT", "keys still work after Tab")
    yield from press("E", ctrl=True, shift=True)
    yield 1.0
    check(any(a.type == "FILE_BROWSER" for w in bpy.context.window_manager.windows
              for a in w.screen.areas), "Ctrl+Shift+E opens the export folder browser")
    shot("12_export_browser.png")


run()
