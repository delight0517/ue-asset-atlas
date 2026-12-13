"""Paint boundary, bucket fill, selected-face fill and X swap, on a synthetic grid.

Headless:  blender --background --factory-startup --python Tools/painter_parity/verify_face_fill.py
With real key and mouse events (window opens, closes itself):
           blender --factory-startup --enable-event-simulate --python <this file> -- <screenshot.png>
"""

import os
import sys
import traceback

import bmesh
import bpy

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Integrations", "Blender")
sys.path.insert(0, os.path.abspath(SOURCE))
import atlas_face_fill as fill  # noqa: E402
import substance_painter_mode as spm  # noqa: E402

SIZE = 64


def make_grid():
    """4x4 faces in the 0..1 UV square, with a boundary line down the middle."""
    for obj in list(bpy.data.objects):
        if obj.type == "MESH":
            bpy.data.objects.remove(obj)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=4, y_subdivisions=4, size=4)
    obj = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.context.tool_settings.mesh_select_mode = (False, True, False)
    bm = bmesh.from_edit_mesh(obj.data)
    for element in (*bm.faces, *bm.edges, *bm.verts):
        element.select = False
    for edge in bm.edges:
        if all(abs(v.co.x) < 1e-5 for v in edge.verts):
            edge.select = True
    bmesh.update_edit_mesh(obj.data)
    assert bpy.ops.mesh.atlas_paint_boundary(action="MARK") == {"FINISHED"}
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def canvas(name, colorspace):
    image = bpy.data.images.new(name, SIZE, SIZE, alpha=True)
    image.colorspace_settings.name = colorspace
    image.generated_color = (0.0, 0.0, 0.0, 1.0)
    bpy.context.scene.tool_settings.image_paint.mode = "IMAGE"
    bpy.context.scene.tool_settings.image_paint.canvas = image
    return image


def pixel(image, u, v):
    width = image.size[0]
    i = (int(v * width) * width + int(u * width)) * 4
    return tuple(round(c, 2) for c in image.pixels[i:i + 3])


def select_faces(obj, predicate):
    for edge in obj.data.edges:
        edge.select = False
    for vertex in obj.data.vertices:
        vertex.select = False
    for polygon in obj.data.polygons:
        polygon.select = predicate(polygon.center)


def checks():
    scene = bpy.context.scene
    obj = make_grid()
    mesh = obj.data

    flags = [e for e, f in zip(mesh.edges, mesh.attributes[fill.BOUNDARY_ATTRIBUTE].data) if f.value]
    assert len(flags) == 4, len(flags)
    assert not any(e.use_seam or e.use_edge_sharp for e in mesh.edges), "boundary leaked into seam/sharp"
    assert len(fill.boundary_lines(obj)) == 8

    # Bucket: from the leftmost face it must stop at the line.
    left = next(p.index for p in mesh.polygons if p.center.x < 0)
    for mode in ("MESH", "UV_CHUNK"):
        faces = set()
        spm._atlas_collect_fill_uv_triangles(mesh, left, mode, faces_out=faces)
        assert len(faces) == 8 and all(mesh.polygons[i].center.x < 0 for i in faces), (mode, faces)

    # Padding must not creep over the line.
    mask = canvas("Test Mask", "Non-Color")
    tris, _ = spm._atlas_collect_fill_uv_triangles(mesh, left, "MESH", faces_out=faces)
    fill.rasterize(mask, tris, (1, 1, 1), 2, protect=fill.neighbor_triangles(mesh, faces))
    assert pixel(mask, 0.49, 0.3) == (1, 1, 1) and pixel(mask, 0.51, 0.3) == (0, 0, 0)

    # Selected faces only; X swaps brush and fill value together.
    scene.substance_painter_mode = True
    mask = canvas("Test Mask 2", "Non-Color")
    scene.atlas_polygon_fill_value = 1.0
    select_faces(obj, lambda c: c.x < -1 and c.y < -1)
    assert bpy.ops.paint.atlas_fill_faces() == {"FINISHED"}
    assert pixel(mask, 0.1, 0.1) == (1, 1, 1) and pixel(mask, 0.4, 0.4) == (0, 0, 0)

    brush = scene.tool_settings.image_paint.brush
    for expected in (0.0, 1.0, 0.0):
        assert fill.invert_mask_color(bpy.context) == expected
        assert scene.atlas_polygon_fill_value == expected
        if brush is not None:
            assert tuple(brush.color[:3]) == (expected,) * 3
    assert bpy.ops.paint.atlas_fill_faces() == {"FINISHED"}
    assert pixel(mask, 0.1, 0.1) == (0, 0, 0)

    # Works from Edit Mode with the live selection; nothing selected fills nothing.
    select_faces(obj, lambda c: False)
    try:
        result = bpy.ops.paint.atlas_fill_faces()
    except RuntimeError:
        result = {"CANCELLED"}
    assert result == {"CANCELLED"}

    # Color layers get the brush color, encoded for the image.
    color = canvas("Test Color", "sRGB")
    brush_, unified = fill._color_owners(scene.tool_settings)
    owner = unified if unified is not None and unified.use_unified_color else brush_
    if owner is not None:
        linear = owner.bl_rna.properties["color"].subtype == "COLOR"
        owner.color = (0.214, 0.0, 0.0) if linear else (0.5, 0.0, 0.0)
        assert fill.invert_mask_color(bpy.context) is None
        select_faces(obj, lambda c: c.x > 0)
        assert bpy.ops.paint.atlas_fill_faces() == {"FINISHED"}
        assert abs(pixel(color, 0.8, 0.5)[0] - 0.5) < 0.02 and pixel(color, 0.8, 0.5)[1] == 0, pixel(color, 0.8, 0.5)
        print("BRUSH_COLOR_CHECKED")
    else:
        print("BRUSH_COLOR_SKIPPED no brush")


def gui_steps(screenshot):
    """Drive the real keymaps with simulated events."""
    window = bpy.context.window_manager.windows[0]
    area = max((a for a in window.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == "WINDOW")
    scene = window.scene
    with bpy.context.temp_override(window=window, area=area, region=region):
        obj = make_grid()
        scene.substance_painter_mode = True
        mask = canvas("Test Mask GUI", "Non-Color")
        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
        bpy.ops.view3d.view_axis(type="TOP")
        bpy.ops.view3d.view_selected()
        scene.atlas_polygon_fill_active = True
        scene.atlas_polygon_fill_mode = "MESH"
        scene.atlas_polygon_fill_value = 1.0
    area.spaces.active.shading.type = "SOLID"
    area.spaces.active.shading.color_type = "TEXTURE"
    yield

    from bpy_extras.view3d_utils import location_3d_to_region_2d

    def at(x, y):
        point = location_3d_to_region_2d(region, area.spaces.active.region_3d, (x, y, 0))
        return int(region.x + point.x), int(region.y + point.y)

    def send(kind, value, where, **keys):
        window.event_simulate(type=kind, value=value, x=where[0], y=where[1], **keys)

    where = at(-1.5, 0.5)
    send("MOUSEMOVE", "NOTHING", where)
    yield
    send("LEFTMOUSE", "PRESS", where)
    yield
    send("LEFTMOUSE", "RELEASE", where)
    yield
    assert pixel(mask, 0.3, 0.3) == (1, 1, 1), "click did not pour"
    assert pixel(mask, 0.7, 0.3) == (0, 0, 0), "pour crossed the line"
    print("GUI_BUCKET_OK")

    send("X", "PRESS", where)
    yield
    send("X", "RELEASE", where)
    yield
    assert scene.atlas_polygon_fill_value == 0.0, "X did not swap"
    print("GUI_X_OK")

    send("LEFTMOUSE", "PRESS", where)
    yield
    send("LEFTMOUSE", "RELEASE", where)
    yield
    assert pixel(mask, 0.3, 0.3) == (0, 0, 0), "black pour did not apply"
    send("X", "PRESS", where)
    yield
    send("X", "RELEASE", where)
    yield

    select_faces(obj, lambda c: c.x > 1 and c.y > 1)
    send("BACK_SPACE", "PRESS", where, alt=True)
    yield
    send("BACK_SPACE", "RELEASE", where, alt=True)
    yield
    assert pixel(mask, 0.9, 0.9) == (1, 1, 1), "Alt+Backspace did not fill the selection"
    assert pixel(mask, 0.6, 0.3) == (0, 0, 0)
    print("GUI_ALT_BACKSPACE_OK")

    # Screenshot: left half poured, one corner face filled, boundary line visible.
    send("LEFTMOUSE", "PRESS", where)
    yield
    send("LEFTMOUSE", "RELEASE", where)
    yield
    assert pixel(mask, 0.3, 0.3) == (1, 1, 1), ("second white pour", pixel(mask, 0.3, 0.3),
                                                scene.atlas_polygon_fill_value)
    send("MOUSEMOVE", "NOTHING", at(1.5, -1.5))
    yield
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.screen.screenshot_area(filepath=screenshot)
    print("SCREENSHOT", screenshot)


def main():
    spm.register()
    if bpy.app.background:
        checks()
        print("FACE_FILL_OK", bpy.app.version_string)
        return
    steps = None

    def tick():
        nonlocal steps
        try:
            if steps is None:
                checks()
                print("FACE_FILL_OK", bpy.app.version_string)
                steps = gui_steps(sys.argv[sys.argv.index("--") + 1])
            next(steps)
            return 0.4
        except StopIteration:
            print("FACE_FILL_GUI_OK")
        except Exception:
            traceback.print_exc()
            print("FACE_FILL_GUI_FAIL")
        sys.stdout.flush()
        os._exit(0)

    bpy.context.preferences.view.show_splash = False
    bpy.app.timers.register(tick, first_interval=2.0)


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
