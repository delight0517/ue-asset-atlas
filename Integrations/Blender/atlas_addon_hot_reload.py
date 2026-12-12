bl_info = {
    "name": "Atlas Add-on Hot-Reload & Safe Restart",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas",
    "description": "Automatically hot-reloads Atlas Blender add-ons on file update and provides 1-click Safe Restart with scene recovery",
    "category": "Development",
}

import importlib
import os
import subprocess
import sys
import tempfile
import addon_utils
import bpy

_WATCHED_ADDONS = (
    "substance_painter_mode",
    "substance_painter_export",
    "continuous_mesh_stitch",
    "clean_stray_vertices",
    "solid_ghost_zone",
    "plane_sweep_select",
    "select_holes_4key",
    "z0_floor_scale",
    "collection_instance_offset",
    "uv_seam_autobake",
    "atlas_auto_uv",
    "auto_uv_texture_preview",
    "blender_game_mcp_bridge",
)

_MTIME_CACHE: dict[str, float] = {}
_TIMER_RUNNING = False


def _find_addon_path(mod_name: str) -> str | None:
    mod = sys.modules.get(mod_name)
    if mod is not None and getattr(mod, "__file__", None):
        return mod.__file__
    for base in bpy.utils.script_paths(subdir="addons"):
        cand = os.path.join(base, f"{mod_name}.py")
        if os.path.isfile(cand):
            return cand
    return None


def _hot_reload_addon(mod_name: str) -> bool:
    """Disable, reload module, and re-enable an enabled Atlas add-on in-place."""
    if mod_name not in sys.modules:
        return False
    loaded_default, loaded_state = addon_utils.check(mod_name)
    if not loaded_state:
        return False
    try:
        addon_utils.disable(mod_name, default_set=False)
    except Exception:
        pass
    try:
        mod = sys.modules.get(mod_name)
        if mod is not None:
            importlib.reload(mod)
        addon_utils.enable(mod_name, default_set=False, persistent=False)
        return True
    except Exception as exc:
        print(f"[AtlasHotReload] Failed to reload {mod_name}: {exc}")
        return False


def _poll_addon_updates():
    if not _TIMER_RUNNING:
        return None
    scene = getattr(bpy.context, "scene", None)
    if scene is not None and not getattr(scene, "atlas_auto_hot_reload", True):
        return 2.0

    reloaded = []
    for mod_name in _WATCHED_ADDONS:
        path = _find_addon_path(mod_name)
        if not path or not os.path.isfile(path):
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        prev = _MTIME_CACHE.get(mod_name)
        if prev is None:
            _MTIME_CACHE[mod_name] = mtime
        elif mtime > prev + 1e-4:
            _MTIME_CACHE[mod_name] = mtime
            if _hot_reload_addon(mod_name):
                reloaded.append(mod_name)

    if reloaded:
        print(f"[AtlasHotReload] Reloaded: {', '.join(reloaded)}")
        wm = getattr(bpy.context, "window_manager", None)
        if wm is not None:
            for win in wm.windows:
                if win.screen:
                    for area in win.screen.areas:
                        area.tag_redraw()
    return 2.0


class WM_OT_atlas_reload_addons_now(bpy.types.Operator):
    """Immediately hot-reload all active Atlas Blender add-ons without restarting."""

    bl_idname = "wm.atlas_reload_addons_now"
    bl_label = "Hot-Reload Atlas Add-ons"
    bl_options = {"REGISTER"}

    def execute(self, context):
        reloaded = []
        for mod_name in _WATCHED_ADDONS:
            path = _find_addon_path(mod_name)
            if path and os.path.isfile(path):
                _MTIME_CACHE[mod_name] = os.path.getmtime(path)
            if _hot_reload_addon(mod_name):
                reloaded.append(mod_name)
        self.report({"INFO"}, f"Hot-Reloaded {len(reloaded)} add-on(s): {', '.join(reloaded)}")
        return {"FINISHED"}


class WM_OT_atlas_safe_restart_blender(bpy.types.Operator):
    """Save current scene (or recovery .blend), launch fresh Blender with it, and quit safely."""

    bl_idname = "wm.atlas_safe_restart_blender"
    bl_label = "Safe Restart Blender"
    bl_options = {"REGISTER"}

    def execute(self, context):
        blend_path = bpy.data.filepath
        if blend_path and os.path.isdir(os.path.dirname(blend_path)):
            try:
                bpy.ops.wm.save_mainfile()
            except Exception:
                blend_path = ""
        if not blend_path:
            blend_path = os.path.join(tempfile.gettempdir(), "atlas_safe_restart_recovery.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path, copy=True)

        exe = sys.executable or bpy.app.binary_path
        cmd = [exe, blend_path]
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen(cmd, creationflags=creationflags, close_fds=True)
        bpy.app.timers.register(lambda: (bpy.ops.wm.quit_blender(), None)[1], first_interval=0.25)
        self.report({"INFO"}, f"Safe Restarting Blender with {os.path.basename(blend_path)}...")
        return {"FINISHED"}


class VIEW3D_PT_atlas_hot_reload(bpy.types.Panel):
    bl_label = "Atlas Dev Hot-Reload"
    bl_idname = "VIEW3D_PT_atlas_hot_reload"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        box = layout.box()
        box.label(text="애드온 자동 반영 · 안전 재시작", icon="FILE_REFRESH")
        if hasattr(scene, "atlas_auto_hot_reload"):
            box.prop(scene, "atlas_auto_hot_reload", text="Auto Hot-Reload (2s)")
        row = box.row(align=True)
        row.operator(WM_OT_atlas_reload_addons_now.bl_idname, text="Reload Now", icon="FILE_REFRESH")
        row.operator(WM_OT_atlas_safe_restart_blender.bl_idname, text="Safe Restart", icon="QUIT")


_CLASSES = (
    WM_OT_atlas_reload_addons_now,
    WM_OT_atlas_safe_restart_blender,
    VIEW3D_PT_atlas_hot_reload,
)


def register():
    global _TIMER_RUNNING
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.atlas_auto_hot_reload = bpy.props.BoolProperty(
        name="Auto Hot-Reload Atlas Add-ons",
        default=True,
        description="Automatically hot-reload Atlas add-ons when files change on disk",
    )
    _MTIME_CACHE.clear()
    for mod_name in _WATCHED_ADDONS:
        path = _find_addon_path(mod_name)
        if path and os.path.isfile(path):
            try:
                _MTIME_CACHE[mod_name] = os.path.getmtime(path)
            except OSError:
                pass
    _TIMER_RUNNING = True
    if not bpy.app.timers.is_registered(_poll_addon_updates):
        bpy.app.timers.register(_poll_addon_updates, first_interval=2.0, persistent=True)


def unregister():
    global _TIMER_RUNNING
    _TIMER_RUNNING = False
    if bpy.app.timers.is_registered(_poll_addon_updates):
        try:
            bpy.app.timers.unregister(_poll_addon_updates)
        except Exception:
            pass
    if hasattr(bpy.types.Scene, "atlas_auto_hot_reload"):
        del bpy.types.Scene.atlas_auto_hot_reload
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
