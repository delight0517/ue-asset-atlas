"""Self-closing GUI check: Painter Polygon Fill (4) on black masks, 3D and UV views.

Same command line as verify_painter_assets.py, whose helpers (and those of
verify_folder_mask.py) it reuses:

blender.exe --factory-startup --no-window-focus --enable-event-simulate \
    --window-geometry 0 0 1900 1100 --python <this file> -- <dir with ucupaint> <output dir>
"""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_BASE = os.path.join(_HERE, "verify_folder_mask.py")
with open(_BASE, encoding="utf-8") as _handle:
    _source = _handle.read().replace("\nrun()\n", "\n")
_source = _source.replace("'\"folder_mask.log\"'", "'\"polygon_fill.log\"'")
exec(compile(_source, _BASE, "exec"))

from bpy_extras import view3d_utils
from mathutils import Vector


def scene():
    return bpy.context.scene


def face_under(at):
    """Face of the model under a window point of the 3D view."""
    area = view_area()
    region = region_of(area)
    rv3d = area.spaces.active.region_3d
    coord = (int(at[0]) - region.x, int(at[1]) - region.y)
    inverse = model().matrix_world.inverted()
    origin = inverse @ view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = inverse.to_3x3() @ view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    hit, _loc, _normal, index = model().ray_cast(origin, direction.normalized())
    return index if hit else -1


def face_uvs(index):
    mesh = model().data
    layer = mesh.uv_layers.active.uv
    return [Vector(layer[i].vector) for i in mesh.polygons[index].loop_indices]


def centroid(points):
    return sum(points, Vector((0.0, 0.0))) / len(points)


def mask_image(name):
    return ams._uc("common").get_mask_source(layer_of(name).masks[0]).image


def mask_at(name, *points):
    """Mask values at UV points."""
    image = mask_image(name)
    width, height = image.size
    values = mask_of(name)
    return [round(values[int(uv.y * height) * width + int(uv.x * width)], 2) for uv in points]


def face_value(name, index):
    return mask_at(name, centroid(face_uvs(index)))[0]


def white_faces(name):
    image = mask_image(name)
    width, height = image.size
    values = mask_of(name)
    found = set()
    for polygon in model().data.polygons:
        uv = centroid(face_uvs(polygon.index))
        if values[int(uv.y * height) * width + int(uv.x * width)] > 0.5:
            found.add(polygon.index)
    return found


def uv_area():
    return next(a for a in window().screen.areas if a.type == "IMAGE_EDITOR")


def uv_point(uv):
    """Window coordinates of a UV position in the 2D view."""
    region = region_of(uv_area())
    x, y = region.view2d.view_to_region(uv.x, uv.y, clip=False)
    return region.x + x, region.y + y


def click_at(at, **modifiers):
    event("MOUSEMOVE", "NOTHING", at)
    event("LEFTMOUSE", "PRESS", at, **modifiers)
    event("LEFTMOUSE", "RELEASE", at, **modifiers)
    yield 1.5


def drag_through(points):
    event("MOUSEMOVE", "NOTHING", points[0])
    event("LEFTMOUSE", "PRESS", points[0])
    yield 0.4
    for at in points[1:]:
        event("MOUSEMOVE", "NOTHING", at)
        yield 0.3
    event("LEFTMOUSE", "RELEASE", points[-1])
    yield 1.5


def line(start, end, steps=4):
    return [(start[0] + (end[0] - start[0]) * i / steps,
             start[1] + (end[1] - start[1]) * i / steps) for i in range(steps + 1)]


def under_rect(start, end):
    """Faces seen at a grid of points inside a rectangle of the 3D view.

    A face seen at one point only can be a sliver thinner than the fill's own sampling
    step (which depends on the view size), so it is not required.
    """
    seen = [face_under((x, y)) for x, _ in line(start, end, 12) for _, y in line(start, end, 12)]
    return {face for face in seen if face >= 0 and seen.count(face) > 1}


def face_middle(index):
    """Window point of a face's centre, away from the red wire lines."""
    area = view_area()
    region = region_of(area)
    point = view3d_utils.location_3d_to_region_2d(
        region, area.spaces.active.region_3d,
        model().matrix_world @ model().data.polygons[index].center)
    return region.x + point.x, region.y + point.y


def facing_away(found):
    return sorted(i for i in found if model().data.polygons[i].normal.y > 0.5)


def tool_value():
    return (round(scene().atlas_polygon_fill_value, 2), brush_value())


def clear():
    with in_area(view_area()):
        bpy.ops.ams.fill("EXEC_DEFAULT", True, value=0.0)


def press(kind, at=None, **modifiers):
    key(kind, at or view_point(0.45, 0.9), **modifiers)
    yield 1.5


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

    scene().ams_color = BROWN
    dock(("tool", "FILL"))
    yield 3.0
    dock(("tool", "FOLDER"))
    yield 3.0
    folder = names()[0]
    scene().ams_color = BLUE
    dock(("tool", "FILL"))
    yield 3.0
    inner = names()[yp().active_layer_index]
    dock(row(inner))
    yield 1.0
    yield from menu_add_mask("ONE")
    check(len(layer_of(inner).masks) == 1 and white(inner) == 0, "black mask added")
    size = tuple(mask_image(inner).size)
    say("mask size", size, "uv area", any(a.type == "IMAGE_EDITOR" for a in window().screen.areas))

    # 4: Polygon Fill, white.
    yield from press("FOUR")
    check(scene().atlas_polygon_fill_active, "4 switches Polygon Fill on")
    check(scene().atlas_polygon_fill_value == 1.0, f"fill value is white: {scene().atlas_polygon_fill_value}")
    scene().atlas_polygon_fill_mode = "POLYGON"
    yield 1.0
    shot("p1_outlines.png")

    at = view_point(0.45, 0.55)
    face = face_under(at)
    check(face >= 0, f"the test point is on the model (face {face})")
    yield from click_at(at)
    clicked = white_faces(inner)
    check(face in clicked, f"3D click fills the face under the pointer: {sorted(clicked)}")
    check(len(clicked) <= 2, f"only that face (and its UV twin) is filled: {len(clicked)}")
    single = white(inner)
    shows_face = rgb_at(pixels("p2_click.png"), face_middle(face))
    check(shows_face[2] > shows_face[0] + 40, f"the model reveals the fill on that face: {shows_face}")

    yield from press("Z", ctrl=True)
    check(white(inner) == 0, f"Ctrl+Z removes the filled face: {white(inner)}")
    check(scene().atlas_polygon_fill_active, "still on Polygon Fill after undo")
    yield from press("Y", ctrl=True)
    check(white(inner) == single, f"Ctrl+Y fills it again: {white(inner)} {single}")
    yield from press("Z", ctrl=True)

    # A drag draws a rectangle and fills everything it touches on release, as one undo step.
    start, end = view_point(0.34, 0.51), view_point(0.57, 0.60)
    crossed = under_rect(start, end)
    event("MOUSEMOVE", "NOTHING", start)
    event("LEFTMOUSE", "PRESS", start)
    yield 0.4
    event("MOUSEMOVE", "NOTHING", end)
    yield 1.0
    shot("p3_marquee.png")
    check(white(inner) == 0, f"nothing is filled before the button is released: {white(inner)}")
    event("LEFTMOUSE", "RELEASE", end)
    yield 1.5
    filled = white_faces(inner)
    check(len(crossed) > 6 and crossed <= filled,
          f"3D drag fills the rectangle: missed {sorted(crossed - filled)} of {len(crossed)}")
    check(not facing_away(filled), f"faces on the back stay: {facing_away(filled)}")
    shot("p3_drag.png")
    painted = white(inner)
    yield from press("Z", ctrl=True)
    check(white(inner) == 0, f"one Ctrl+Z removes the whole drag: {white(inner)}")
    yield from press("Y", ctrl=True)
    check(white(inner) == painted, f"Ctrl+Y brings the drag back: {white(inner)} {painted}")

    # Without "visible only" the rectangle goes through the model.
    yield from press("Z", ctrl=True)
    scene().atlas_polygon_fill_visible_only = False
    yield from drag_through(line(start, end))
    through = white_faces(inner)
    check(bool(facing_away(through)) and crossed <= through,
          f"through fill reaches the back: {len(facing_away(through))} faces")
    yield from press("Z", ctrl=True)
    scene().atlas_polygon_fill_visible_only = True
    yield from drag_through(line(start, end))

    # Right click while dragging cancels.
    before_cancel = white(inner)
    low = view_point(0.34, 0.30)
    event("MOUSEMOVE", "NOTHING", low)
    event("LEFTMOUSE", "PRESS", low)
    yield 0.4
    event("MOUSEMOVE", "NOTHING", view_point(0.57, 0.50))
    yield 0.4
    event("RIGHTMOUSE", "PRESS", view_point(0.57, 0.50))
    event("RIGHTMOUSE", "RELEASE", view_point(0.57, 0.50))
    event("LEFTMOUSE", "RELEASE", view_point(0.57, 0.50))
    yield 1.5
    check(white(inner) == before_cancel, f"right click cancels the drag: {white(inner)} {before_cancel}")

    # X: black. Filling removes.
    yield from press("X", view_point())
    check(scene().atlas_polygon_fill_value == 0.0, f"X switches to black: {scene().atlas_polygon_fill_value}")
    target = face_under(at)
    before = face_value(inner, target)
    yield from click_at(at)
    check(before > 0.5 > face_value(inner, target), f"black fill hides the face: {before} -> {face_value(inner, target)}")
    yield from press("X", view_point())
    check(scene().atlas_polygon_fill_value == 1.0, f"X switches back to white: {scene().atlas_polygon_fill_value}")

    # Color picked in the swatch is what gets filled, and the slider shows it.
    scene().tool_settings.image_paint.brush.color = (0.5, 0.5, 0.5)
    scene().tool_settings.image_paint.unified_paint_settings.color = (0.5, 0.5, 0.5)
    check(tool_value() == (0.5, 0.5), f"the slider follows the swatch: {tool_value()}")
    yield from click_at(at)
    check(abs(face_value(inner, target) - 0.5) < 0.02, f"gray fill: {face_value(inner, target)}")
    scene().atlas_polygon_fill_value = 1.0
    check(tool_value() == (1.0, 1.0), f"the slider sets the swatch: {tool_value()}")

    # Fill modes.
    counts = {}
    for mode in ("TRIANGLE", "POLYGON", "UV_CHUNK", "MESH"):
        clear()
        yield 1.0
        scene().atlas_polygon_fill_mode = mode
        yield 0.5
        yield from click_at(at)
        counts[mode] = (white(inner), len(white_faces(inner)))
        shot(f"p4_{mode.lower()}.png")
    say("mode counts", counts)
    check(0 < counts["TRIANGLE"][0] < counts["POLYGON"][0], "Triangle fills less than Polygon")
    check(counts["POLYGON"][0] < counts["UV_CHUNK"][0], "UV chunk fills more than Polygon")
    check(counts["UV_CHUNK"][0] <= counts["MESH"][0], "Mesh fills at least the UV chunk")
    check(counts["MESH"][1] > 300, f"Mesh fill covers the connected shell: {counts['MESH'][1]} faces")
    scene().atlas_polygon_fill_mode = "POLYGON"
    clear()
    yield 1.5

    # 2D (UV) view: click and drag.
    areas = [a for a in window().screen.areas if a.type == "IMAGE_EDITOR"]
    check(bool(areas), "the Painter screen has a 2D view")
    if areas:
        middle_uv = uv_point(Vector((0.5, 0.5)))
        yield from press("F", middle_uv)
        region = region_of(uv_area())
        corners = [uv_point(Vector((u, v))) for u, v in ((0.0, 0.0), (1.0, 1.0))]
        say("2D view", region.x, region.y, region.width, region.height, "uv corners", corners)
        shot("p5_uv_framed.png")
        uv = centroid(face_uvs(face))
        space = uv_area().spaces.active
        say("2D mode", space.mode, space.ui_mode, "image", space.image and space.image.name,
            "click at", uv_point(uv), "uv", tuple(uv))
        yield from click_at(uv_point(uv))
        say("last operators", [o.bl_idname for o in bpy.context.window_manager.operators][-4:])
        filled = white_faces(inner)
        check(face in filled and len(filled) <= 2, f"2D click fills the face: {sorted(filled)} (face {face})")
        shot("p5_uv_click.png")
        yield from press("Z", ctrl=True)
        check(white(inner) == 0, f"Ctrl+Z after a 2D click: {white(inner)}")
        others = [i for i in sorted(crossed) if i != face][:3]
        points = [uv_point(centroid(face_uvs(i))) for i in [face] + others]
        low = (min(p[0] for p in points), min(p[1] for p in points))
        high = (max(p[0] for p in points), max(p[1] for p in points))
        yield from drag_through(line(low, high))
        filled = white_faces(inner)
        check({face, *others} <= filled, f"2D drag fills the rectangle: {sorted({face, *others} - filled)} missed")
        check(len(filled) < 200, f"only that part of the UVs: {len(filled)} faces")
        shot("p6_uv_drag.png")
        painted = white(inner)
        yield from press("Z", ctrl=True)
        check(white(inner) == 0, f"one Ctrl+Z removes the 2D drag: {white(inner)}")

    # 1 returns to the brush; after the eraser, 4 must still be white.
    yield from press("ONE", view_point())
    check(not scene().atlas_polygon_fill_active, "1 leaves Polygon Fill")
    shot("p7_back_to_brush.png")
    yield from press("TWO", view_point())
    yield from press("FOUR", view_point())
    check(tool_value() == (1.0, 1.0), f"4 keeps its own white after the eraser: {tool_value()}")

    # Brush stroke, fill, undo both, redo both.
    yield from press("ONE", view_point())
    clear()
    yield 1.0
    yield from stroke()
    brushed = white(inner)
    yield from press("FOUR", view_point())
    yield from drag_through(line(view_point(0.34, 0.30), view_point(0.57, 0.50)))
    both = white(inner)
    check(brushed > 0 and both > brushed, f"stroke then fill: {brushed} {both}")
    yield from press("Z", view_point(), ctrl=True)
    check(white(inner) == brushed, f"Ctrl+Z removes only the fill: {white(inner)} {brushed}")
    yield from press("Z", view_point(), ctrl=True)
    check(white(inner) == 0, f"Ctrl+Z again removes the stroke: {white(inner)}")
    yield from press("Y", view_point(), ctrl=True)
    check(white(inner) == brushed, f"Ctrl+Y brings the stroke: {white(inner)} {brushed}")
    yield from press("Y", view_point(), ctrl=True)
    check(white(inner) == both, f"Ctrl+Y brings the fill: {white(inner)} {both}")

    # The mask of a folder.
    yield from press("ONE", view_point())
    with in_area(view_area()):
        bpy.ops.ams.fill("EXEC_DEFAULT", True, value=1.0)
    yield 1.0
    dock(row(folder))
    yield 1.5
    yield from menu_add_mask("ONE")
    check(len(layer_of(folder).masks) == 1 and white(folder) == 0, "black mask on the folder")
    yield from press("FOUR", view_point())
    shot("p8_fill_on_folder.png")
    yield from drag_through(line(start, end))
    filled = white_faces(folder)
    check(crossed <= filled, f"drag fills the folder mask: missed {sorted(crossed - filled)}")
    check(white(inner) == len(mask_of(inner)), "the inner mask is not touched")
    shows_face = rgb_at(pixels("p8_folder.png"), face_middle(face))
    check(shows_face[2] > shows_face[0] + 40, f"the folder shows through: {shows_face}")
    yield from press("Z", view_point(), ctrl=True)
    check(white(folder) == 0, f"Ctrl+Z on the folder mask: {white(folder)}")


run()
