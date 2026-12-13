"""Self-closing GUI check: Polygon Fill red outlines in the 3D view and the UV view.

blender.exe --factory-startup --no-window-focus --python <this file> -- <painter_mode dir> <output dir>

<painter_mode dir> holds substance_painter_mode.py; atlas_face_fill.py always comes from this repo.
"""
import os
import sys
import traceback

import addon_utils
import bpy

painter_dir, out_dir = sys.argv[sys.argv.index("--") + 1:]
repo_dir = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender"))
sys.path.insert(0, repo_dir)
log = open(os.path.join(out_dir, "polygon_fill_lines.log"), "w", encoding="utf-8")


def say(*values):
    print(*values, file=log, flush=True)


bpy.context.preferences.view.show_splash = False
state = {"step": 0}


def setup():
    import atlas_face_fill
    say("face_fill from", atlas_face_fill.__file__)
    sys.path.insert(0, painter_dir)
    addon_utils.enable("substance_painter_mode", default_set=False)
    say("painter mode from", sys.modules["substance_painter_mode"].__file__)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.active_object
    bevel = cube.modifiers.new("b", "BEVEL")
    bevel.width, bevel.segments = 0.25, 2
    bpy.ops.object.modifier_apply(modifier="b")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.02)
    bpy.ops.object.mode_set(mode="OBJECT")
    image = bpy.data.images.new("Mask", 1024, 1024)
    mat = bpy.data.materials.new("m")
    mat.use_nodes = True
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    mat.node_tree.nodes.active = node
    cube.data.materials.append(mat)
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    paint = bpy.context.scene.tool_settings.image_paint
    paint.mode = "IMAGE"
    paint.canvas = image


def layout(window):
    screen = window.screen
    main = max(screen.areas, key=lambda a: a.width * a.height)
    with bpy.context.temp_override(window=window, area=main):
        bpy.ops.screen.area_split(direction="VERTICAL", factor=0.5)
    views = sorted((a for a in screen.areas if a.type == "VIEW_3D"), key=lambda a: a.x)
    right = views[-1]
    right.type = "IMAGE_EDITOR"
    space = right.spaces.active
    space.mode = "PAINT"
    space.image = bpy.data.images["Mask"]
    left = views[0]
    left.spaces.active.shading.type = "MATERIAL"
    region = next(r for r in left.regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=window, area=left, region=region):
        bpy.ops.view3d.view_axis(type="FRONT")
        bpy.ops.view3d.view_orbit(type="ORBITLEFT", angle=0.6)
        bpy.ops.view3d.view_orbit(type="ORBITUP", angle=0.5)
        bpy.ops.view3d.view_all()


def step():
    try:
        window = bpy.context.window_manager.windows[0]
        if state["step"] == 0:
            setup()
        elif state["step"] == 1:
            layout(window)
        elif state["step"] == 2:
            window.scene.substance_painter_mode = True
            window.scene.atlas_polygon_fill_active = True
            for area in window.screen.areas:
                if area.type == "IMAGE_EDITOR":
                    region = next(r for r in area.regions if r.type == "WINDOW")
                    with bpy.context.temp_override(window=window, area=area, region=region):
                        bpy.ops.image.view_all(fit_view=True)
                area.tag_redraw()
        elif state["step"] == 3:
            say("fill_active", window.scene.atlas_polygon_fill_active)
            with bpy.context.temp_override(window=window):
                bpy.ops.screen.screenshot(filepath=os.path.join(out_dir, "polygon_fill_lines.png"))
            say("OK")
        else:
            bpy.ops.wm.quit_blender()
            return None
        state["step"] += 1
        return 2.0
    except Exception:
        say(traceback.format_exc())
        os._exit(1)


bpy.app.timers.register(step, first_interval=2.0)
