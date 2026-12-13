"""Self-closing GUI check: folder, fill layer inside it, black mask painted white.

Same command line as verify_painter_assets.py, whose helpers (and those of
verify_fill_color.py) it reuses:

blender.exe --factory-startup --no-window-focus --enable-event-simulate \
    --window-geometry 0 0 1900 1100 --python <this file> -- <dir with ucupaint> <output dir>
"""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_BASE = os.path.join(_HERE, "verify_fill_color.py")
with open(_BASE, encoding="utf-8") as _handle:
    _source = _handle.read().replace("\nrun()\n", "\n")
_source = _source.replace('"fill_color.log"', '"folder_mask.log"')
exec(compile(_source, _BASE, "exec"))

BROWN, BLUE = (0.5, 0.3, 0.15), (0.02, 0.12, 0.8)


def layer_of(name):
    return yp().layers[names().index(name)]


def parent_of(name):
    index = layer_of(name).parent_idx
    return names()[index] if index >= 0 else None


def tree():
    return [(name, parent_of(name)) for name in names()]


def mask_of(name):
    """Pixel values of the first mask of a layer."""
    source = ams._uc("common").get_mask_source(layer_of(name).masks[0])
    values = [0.0] * len(source.image.pixels)
    source.image.pixels.foreach_get(values)
    return values[0::4]


def white(name):
    return sum(1 for v in mask_of(name) if v > 0.5)


def brush_value():
    return round(bpy.context.scene.tool_settings.image_paint.brush.color[0], 2)


def spot():
    return view_point(0.45, 0.58)


def look(name):
    """Which material the model shows where the test stroke goes."""
    r, g, b = rgb_at(pixels(name), spot())
    return ("blue" if b > r + 40 else "brown" if r > b + 30 else "other"), (r, g, b)


def shows(expected, name, label):
    kind, rgb = look(name)
    check(kind == expected, f"{label}: model shows {kind} {rgb}, expected {expected}")


def dock(action):
    click(dock_widget(action))


def row(name):
    return "name", names().index(name)


def thumb(name, mask=-1):
    return "thumb", names().index(name), mask


def stroke():
    for step in drag(view_point(0.38, 0.58), view_point(0.56, 0.58)):
        step()
        yield 0.4
    yield 1.5


def menu_add_mask(item="ONE"):
    """The mask button of the layer bar, then the numbered menu entry."""
    at = dock_widget(("tool", "MASK"))
    click(at)
    yield 1.0
    shot("menu_add_mask.png")
    event(item, "PRESS", at)
    event(item, "RELEASE", at)
    yield 2.0


def undo_key(letter):
    key(letter, view_point(), ctrl=True)
    yield 2.0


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

    # A brown fill at the bottom, a folder above it, a blue fill inside the folder.
    bpy.context.scene.ams_color = BROWN
    dock(("tool", "FILL"))
    yield 3.0
    base = names()[0]
    dock(("tool", "FOLDER"))
    yield 3.0
    folder = names()[0]
    check(folder.startswith("Folder") and layer_of(folder).type == "GROUP",
          f"folder button adds a folder above: {names()}")
    bpy.context.scene.ams_color = BLUE
    dock(("tool", "FILL"))
    yield 3.0
    inner = names()[yp().active_layer_index]
    check(parent_of(inner) == folder, f"fill added with the folder selected goes inside: {tree()}")
    check(parent_of(base) is None, f"the bottom layer stays outside: {tree()}")
    shows("blue", "f1_in_folder.png", "fill inside the folder")

    # Fold and unfold.
    dock(("expand", names().index(folder)))
    yield 1.0
    check(apl.shown_rows(yp()) == [names().index(folder), names().index(base)],
          "a closed folder hides its content")
    dock(("expand", names().index(folder)))
    yield 1.0

    # Black mask on the fill inside the folder.
    dock(row(inner))
    yield 1.0
    yield from menu_add_mask("ONE")
    check(len(layer_of(inner).masks) == 1, f"mask button adds a black mask: {len(layer_of(inner).masks)}")
    if not layer_of(inner).masks:
        return
    check(white(inner) == 0, "the new mask is black")
    check(model().mode == "TEXTURE_PAINT" and brush_value() == 1.0,
          f"painting starts with white: {model().mode} {brush_value()}")
    shows("brown", "f2_black_mask.png", "black mask hides the fill")

    yield from stroke()
    painted = white(inner)
    check(painted > 0, f"white stroke paints the mask ({painted} pixels)")
    shows("blue", "f3_painted.png", "painted area is revealed")

    yield from undo_key("Z")
    check(white(inner) == 0, f"Ctrl+Z removes the stroke: {white(inner)}")
    shows("brown", "f4_undo_stroke.png", "after undoing the stroke")
    yield from undo_key("Y")
    check(white(inner) == painted, f"Ctrl+Y paints it again: {white(inner)}")

    # Shift+click on the mask thumbnail switches the mask off and on.
    for expected, label in (("blue", "mask off"), ("brown", "mask on again")):
        at = dock_widget(thumb(inner, 0))
        event("MOUSEMOVE", "NOTHING", at)
        event("LEFTMOUSE", "PRESS", at, shift=True)
        event("LEFTMOUSE", "RELEASE", at, shift=True)
        yield 2.0
        check(layer_of(inner).masks[0].enable == (expected == "brown"), f"Shift+click: {label}")
        event("MOUSEMOVE", "NOTHING", view_point(0.45, 0.9))
        yield 0.5
        if expected == "blue":
            shows("blue", "f5_mask_off.png", "switched off mask shows the whole fill")

    # Fill all / invert: the buttons of the mask properties.
    index = names().index(inner)
    for label, call, expected in (
            ("show all", lambda: bpy.ops.ams.fill("EXEC_DEFAULT", True, value=1.0), "blue"),
            ("hide all", lambda: bpy.ops.ams.fill("EXEC_DEFAULT", True, value=0.0), "brown"),
            ("invert", lambda: bpy.ops.ams.invert_mask(
                "EXEC_DEFAULT", True, layer_index=index, mask_index=0), "blue"),
            ("invert back", lambda: bpy.ops.ams.invert_mask(
                "EXEC_DEFAULT", True, layer_index=index, mask_index=0), "brown")):
        with in_area(view_area()):
            call()
        yield 2.0
        shows(expected, f"f6_{label.replace(' ', '_')}.png", label)

    # Alt+click on the mask thumbnail shows the mask alone, and again goes back.
    for wanted in (True, False):
        at = dock_widget(thumb(inner, 0))
        event("MOUSEMOVE", "NOTHING", at)
        event("LEFTMOUSE", "PRESS", at, alt=True)
        event("LEFTMOUSE", "RELEASE", at, alt=True)
        yield 2.0
        check(yp().preview_mode == wanted, f"Alt+click mask view is {wanted}: {yp().preview_mode}")

    # Also left by M and by selecting something else in the stack.
    for label, leave in (("M", lambda: key("M", view_point(0.45, 0.9))),
                         ("selecting the folder", lambda: dock(row(folder)))):
        dock(row(inner))
        yield 0.5
        at = dock_widget(thumb(inner, 0))
        event("MOUSEMOVE", "NOTHING", at)
        event("LEFTMOUSE", "PRESS", at, alt=True)
        event("LEFTMOUSE", "RELEASE", at, alt=True)
        yield 2.0
        check(yp().preview_mode, f"mask view on before {label}")
        leave()
        yield 2.0
        check(not yp().preview_mode, f"{label} leaves the mask view")
        shows("brown", f"f6_left_by_{label.split()[0]}.png", f"after {label}")
    dock(thumb(inner, 0))
    yield 1.0

    # Right-click menu of the mask.
    at = dock_widget(thumb(inner, 0))
    event("MOUSEMOVE", "NOTHING", at)
    event("RIGHTMOUSE", "PRESS", at)
    event("RIGHTMOUSE", "RELEASE", at)
    yield 1.5
    shot("f6_mask_menu.png")
    key("ESC", at)
    yield 1.0

    # The same black mask on the folder itself.
    with in_area(view_area()):
        bpy.ops.ams.fill("EXEC_DEFAULT", True, value=1.0)
    yield 1.0
    dock(row(folder))
    yield 1.5
    yield from menu_add_mask("ONE")
    check(len(layer_of(folder).masks) == 1 and len(layer_of(inner).masks) == 1,
          f"mask button adds the mask to the folder: {len(layer_of(folder).masks)}")
    if not layer_of(folder).masks:
        return
    check(model().mode == "TEXTURE_PAINT" and brush_value() == 1.0,
          f"painting starts with white: {model().mode} {brush_value()}")
    shows("brown", "f7_folder_black.png", "black mask hides the folder")
    yield from stroke()
    check(white(folder) > 0, f"white stroke paints the folder mask ({white(folder)} pixels)")
    check(white(inner) == len(mask_of(inner)), "the inner mask is not touched")
    shows("blue", "f8_folder_painted.png", "painted area of the folder is revealed")
    yield from undo_key("Z")
    check(white(folder) == 0, f"Ctrl+Z removes the folder stroke: {white(folder)}")
    yield from undo_key("Z")
    check(not layer_of(folder).masks, f"Ctrl+Z again removes the folder mask: {len(layer_of(folder).masks)}")
    shows("blue", "f9_folder_mask_undone.png", "without the folder mask")
    yield from undo_key("Y")
    check(len(layer_of(folder).masks) == 1, "Ctrl+Y brings the folder mask back")

    # Where a new fill goes: next to a selected child, and inside a closed folder that is selected.
    dock(row(inner))
    yield 1.0
    dock(("tool", "FILL"))
    yield 3.0
    added = names()[yp().active_layer_index]
    check(parent_of(added) == folder, f"fill added next to a child stays in the folder: {tree()}")
    yield from undo_key("Z")
    dock(("expand", names().index(folder)))
    yield 1.0
    dock(row(folder))
    yield 1.0
    dock(("tool", "FILL"))
    yield 3.0
    added = names()[yp().active_layer_index]
    check(parent_of(added) == folder and layer_of(folder).expand_subitems,
          f"fill added to a closed folder opens it: {tree()} {layer_of(folder).expand_subitems}")
    shot("f9_closed_folder_add.png")
    yield from undo_key("Z")

    # White mask from the menu shows everything and paints black.
    with in_area(view_area()):
        bpy.ops.ams.remove_mask("EXEC_DEFAULT", True, layer_index=names().index(folder), mask_index=0)
    yield 1.5
    dock(row(folder))
    yield 1.0
    yield from menu_add_mask("TWO")
    check(len(layer_of(folder).masks) == 1 and brush_value() == 0.0,
          f"white mask paints black: {len(layer_of(folder).masks)} {brush_value()}")
    shows("blue", "f10_white_mask.png", "white mask shows the folder")
    yield from stroke()
    shows("brown", "f11_white_painted.png", "black stroke hides the folder")

    # New paint layer, dragged into the folder and out again.
    dock(row(base))
    yield 1.0
    dock(("tool", "PAINT"))
    yield 3.0
    loose = names()[yp().active_layer_index]
    check(parent_of(loose) is None, f"paint layer above the bottom layer: {tree()}")
    for step in drag(row_point(loose, 0.5), row_point(folder, 0.5)):
        step()
        yield 0.5
    yield 2.0
    check(parent_of(loose) == folder, f"dragging onto the folder puts it inside: {tree()}")
    shot("f12_dragged_in.png")
    for step in drag(row_point(loose, 0.5), row_point(base, 0.2)):
        step()
        yield 0.5
    yield 2.0
    check(parent_of(loose) is None and names()[-1] == loose,
          f"dragging below the bottom layer takes it out: {tree()}")

    # Ctrl+G wraps the selected layer in a new folder.
    dock(row(base))
    yield 1.0
    count = len(names())
    key("G", dock_point(0.1), ctrl=True)
    yield 3.0
    check(len(names()) == count + 1 and parent_of(base) is not None
          and layer_of(parent_of(base)).type == "GROUP", f"Ctrl+G groups it: {tree()}")
    shot("f13_grouped.png")
    yield from undo_key("Z")
    check(len(names()) == count and parent_of(base) is None, f"Ctrl+Z ungroups: {tree()}")


run()
