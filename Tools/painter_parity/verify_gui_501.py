"""Live GUI verification & screenshot capture for Blender 5.0.1 Substance Painter Mode."""

import addon_utils
import bpy

OUT_PATH = r"C:\Users\delig\.gemini\antigravity\brain\5931219f-cd16-42b4-a119-479e4e157f6c\scratch\blender_501_sp_capture.png"

addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)

bpy.ops.mesh.primitive_monkey_add(size=2.0)
obj = bpy.context.active_object
obj.name = "HeroProp"

win = bpy.context.window_manager.windows[0]
screen = win.screen
v3d = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
reg = next((r for r in v3d.regions if r.type == "WINDOW"), None) if v3d else None
with bpy.context.temp_override(window=win, screen=screen, area=v3d, region=reg):
    bpy.ops.paint.enter_substance_mode()

ticks = {"n": 0}


def _wait_and_capture():
    ticks["n"] += 1
    if ticks["n"] < 14:
        return 0.25
    w = bpy.context.window_manager.windows[0]
    s = w.screen
    areas = [(a.type, a.x, a.y, a.width, a.height) for a in s.areas]
    print("B501_WORKSPACE:", w.workspace.name)
    print("B501_AREAS:", areas)
    with bpy.context.temp_override(window=w, screen=s):
        bpy.ops.screen.screenshot(filepath=OUT_PATH)
    print("B501_SAVED_SHOT:", OUT_PATH)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(_wait_and_capture, first_interval=0.25)
