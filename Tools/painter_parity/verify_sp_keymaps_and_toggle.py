import importlib
import math

import addon_utils
import bpy

addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)

bpy.ops.wm.read_factory_settings(use_empty=True)
addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)

spm = importlib.import_module("substance_painter_mode")
scene = bpy.context.scene
kc = bpy.context.window_manager.keyconfigs.addon
km3d = kc.keymaps.get("3D View")
kmimg = kc.keymaps.get("Image")
kmtp = kc.keymaps.get("Image Paint")
assert km3d and kmimg and kmtp

# 1. Default state: SP Mode OFF -> all SP keymaps disabled, toggle shortcut remains active
assert scene.substance_painter_mode is False
assert len(spm._substance_mode_keymaps) >= 40
assert all(not kmi.active for _km, kmi in spm._substance_mode_keymaps), "SP keymaps leaked active while SP Mode OFF"
toggle_kmi = [kmi for kmi in km3d.keymap_items if kmi.idname == "paint.enter_substance_mode"]
assert len(toggle_kmi) == 1 and toggle_kmi[0].active, "Ctrl+Alt+Shift+P toggle shortcut must stay active"
print("CHECK_KM_01_OFF_RESTORES_BLENDER_NATIVE_OK")

# Build test mesh & mount Open Painter areas to verify live SP keymap & action parity
bpy.ops.mesh.primitive_cube_add(size=1.0)
obj = bpy.context.active_object
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.smart_project(angle_limit=math.radians(66.0))
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.open_painter.texture_set(action="ADD")

area = next(a for a in bpy.context.screen.areas if a.type == "VIEW_3D")
op_editor = importlib.import_module("bl_ext.user_default.open_painter.ui.editor")
op_editor._active[area.as_pointer()] = "VIEW_3D"
assert op_editor.is_area(area)

with bpy.context.temp_override(screen=bpy.context.screen, area=area):
    assert not bpy.ops.paint.open_painter_camera_control.poll()
    assert not bpy.ops.paint.open_painter_shortcut.poll()

# 2. Toggle SP Mode ON -> all SP keymaps activate dynamically and operators poll True
scene.substance_painter_mode = True
assert all(kmi.active for _km, kmi in spm._substance_mode_keymaps), "SP keymaps did not activate when SP Mode turned ON"
assert toggle_kmi[0].active

with bpy.context.temp_override(screen=bpy.context.screen, area=area):
    assert bpy.ops.paint.open_painter_camera_control.poll()
    assert bpy.ops.paint.open_painter_camera_snap.poll()
    assert bpy.ops.paint.open_painter_environment_rotate.poll()
    assert bpy.ops.paint.open_painter_symmetry_axis.poll()
    assert bpy.ops.paint.open_painter_brush_adjust.poll()
    assert bpy.ops.paint.open_painter_stencil_bypass.poll()
    assert bpy.ops.paint.open_painter_shortcut.poll()

    # Check F5 Persp / F6 Ortho / F10 Rendered live execution
    assert "FINISHED" in bpy.ops.paint.open_painter_shortcut("EXEC_DEFAULT", action="VIEW_ORTHO")
    assert area.spaces.active.region_3d.view_perspective == "ORTHO"
    assert "FINISHED" in bpy.ops.paint.open_painter_shortcut("EXEC_DEFAULT", action="VIEW_PERSP")
    assert area.spaces.active.region_3d.view_perspective == "PERSP"
    area.spaces.active.shading.type = "MATERIAL"
    assert "FINISHED" in bpy.ops.paint.open_painter_shortcut("EXEC_DEFAULT", action="VIEW_RENDERED")
    assert area.spaces.active.shading.type == "RENDERED"
    assert "FINISHED" in bpy.ops.paint.open_painter_shortcut("EXEC_DEFAULT", action="VIEW_RENDERED")
    assert area.spaces.active.shading.type == "MATERIAL"

# 3. Verify complete SP shortcut & navigation bindings matrix
km3d_active = {(kmi.type, bool(kmi.alt), bool(kmi.shift), bool(kmi.ctrl), kmi.key_modifier, kmi.idname) for kmi in km3d.keymap_items if kmi.active}
kmimg_active = {(kmi.type, bool(kmi.alt), bool(kmi.shift), bool(kmi.ctrl), kmi.key_modifier, kmi.idname) for kmi in kmimg.keymap_items if kmi.active}

expected_3d_combos = {
    ("LEFTMOUSE", True, False, False, "NONE", "paint.open_painter_camera_control"),
    ("MIDDLEMOUSE", True, False, False, "NONE", "paint.open_painter_camera_control"),
    ("RIGHTMOUSE", True, False, False, "NONE", "paint.open_painter_camera_control"),
    ("LEFTMOUSE", True, True, False, "NONE", "paint.open_painter_camera_snap"),
    ("RIGHTMOUSE", False, True, False, "NONE", "paint.open_painter_environment_rotate"),
    ("F5", False, False, False, "NONE", "paint.open_painter_shortcut"),
    ("F6", False, False, False, "NONE", "paint.open_painter_shortcut"),
    ("F10", False, False, False, "NONE", "paint.open_painter_shortcut"),
    ("P", False, False, False, "NONE", "paint.open_painter_shortcut"),
    ("TAB", False, False, False, "NONE", "paint.open_painter_shortcut"),
    ("E", False, True, True, "NONE", "paint.open_painter_shortcut"),
    ("B", False, True, True, "NONE", "paint.open_painter_shortcut"),
}
missing_3d = expected_3d_combos - km3d_active
assert not missing_3d, f"Missing active SP 3D bindings: {missing_3d}"

expected_2d_combos = {
    ("MIDDLEMOUSE", True, False, False, "NONE", "paint.open_painter_2d_nav"),
    ("RIGHTMOUSE", True, False, False, "NONE", "paint.open_painter_2d_nav"),
    ("P", False, False, False, "NONE", "paint.open_painter_shortcut"),
    ("TAB", False, False, False, "NONE", "paint.open_painter_shortcut"),
}
missing_2d = expected_2d_combos - kmimg_active
assert not missing_2d, f"Missing active SP 2D bindings: {missing_2d}"
print("CHECK_KM_02_ON_FULL_SP_CONTROLS_ACTIVE_OK")

# 4. Toggle SP Mode OFF again -> every SP keymap deactivates cleanly
scene.substance_painter_mode = False
assert all(not kmi.active for _km, kmi in spm._substance_mode_keymaps), "SP keymaps remained active after turning SP Mode OFF"
assert toggle_kmi[0].active, "Toggle shortcut should stay active when SP Mode OFF"
with bpy.context.temp_override(screen=bpy.context.screen, area=area):
    assert not bpy.ops.paint.open_painter_camera_control.poll()
    assert not bpy.ops.paint.open_painter_camera_snap.poll()
    assert not bpy.ops.paint.open_painter_environment_rotate.poll()
    assert not bpy.ops.paint.open_painter_shortcut.poll()
print("CHECK_KM_03_TOGGLE_OFF_DEACTIVATES_ALL_SP_KEYMAPS_OK")
print("ALL_SP_KEYMAP_TOGGLE_CHECKS_PASSED")
