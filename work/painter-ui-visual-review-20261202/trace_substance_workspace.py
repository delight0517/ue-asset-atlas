# Disposable VDM trace for the Painter workspace transition.
# Run only inside an isolated Blender session; it never saves the .blend.
import bpy
import addon_utils
import importlib
import traceback

LOG_PATH = r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\work\painter-ui-visual-review-20261202\actual-atlas-mode-capture\workspace-transition-trace-20261203.log"
SCREENSHOT_PATH = r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\work\painter-ui-visual-review-20261202\actual-atlas-mode-capture\workspace-transition-trace-20261203.png"


def _log(*parts):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as stream:
            stream.write(" ".join(str(part) for part in parts) + "\n")
            stream.flush()
    except Exception:
        pass


def _window():
    window = getattr(bpy.context, "window", None)
    if window is not None:
        return window
    manager = getattr(bpy.context, "window_manager", None)
    windows = getattr(manager, "windows", ()) if manager else ()
    return windows[0] if windows else None


def _snapshot(label):
    window = _window()
    if window is None:
        _log(label, "NO_WINDOW")
        return
    try:
        _log(
            label,
            "workspace=", getattr(getattr(window, "workspace", None), "name", None),
            "screen=", getattr(getattr(window, "screen", None), "name", None),
            "areas=", [(area.type, area.width, area.height) for area in window.screen.areas],
        )
    except Exception:
        _log(label, traceback.format_exc())


try:
    open(LOG_PATH, "w", encoding="utf-8").close()
    for module_name in ("bl_ext.user_default.open_painter", "substance_painter_mode"):
        try:
            addon_utils.enable(module_name, default_set=False, persistent=False)
            _log("ADDON_ENABLED", module_name)
        except Exception:
            _log("ADDON_ENABLE_FAILED", module_name, traceback.format_exc())

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.ops.mesh.primitive_monkey_add(size=1.8)
    low = bpy.context.active_object
    low.name = "PainterTransitionProbe"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project()
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.open_painter.texture_set(action="ADD")
    ts = bpy.context.scene.open_painter.texture_sets[
        bpy.context.scene.open_painter.active_texture_set
    ]
    ts.name = "TransitionProbe"
    bpy.ops.open_painter.layer(action="FILL")

    module = importlib.import_module("substance_painter_mode")
    original_build = module._build_substance_6pane_layout
    original_schedule = module._schedule_substance_layout_rebuild
    original_setup = module._setup_substance_workspace

    def _report_ui_state(window, label):
        screen = window.screen
        dock_available = module._substance_properties_dock_available(screen)
        for area in screen.areas:
            if area.type != "VIEW_3D":
                continue
            space = next((item for item in area.spaces if item.type == "VIEW_3D"), None)
            _log(
                label,
                "dock_available=", dock_available,
                "sidebar_visible=", getattr(space, "show_region_ui", None),
                "asset_shelf_visible=", getattr(space, "show_region_asset_shelf", None),
                "area_size=", (area.width, area.height),
            )
        for area in screen.areas:
            if area.type == "PROPERTIES":
                props = next((item for item in area.spaces if item.type == "PROPERTIES"), None)
                _log(label, "properties_context=", getattr(props, "context", None))

    def _capture_delayed(window):
        _log("DELAYED_CAPTURE_BEGIN")
        _snapshot("DELAYED_CAPTURE_SCREEN")
        _report_ui_state(window, "DELAYED_CAPTURE_UI")
        try:
            area = next(item for item in window.screen.areas if item.type == "VIEW_3D")
            region = next(item for item in area.regions if item.type == "WINDOW")
            with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
                screenshot_result = bpy.ops.screen.screenshot(filepath=SCREENSHOT_PATH)
            _log("DELAYED_SCREENSHOT_RESULT", screenshot_result, SCREENSHOT_PATH)
        except Exception:
            _log("DELAYED_SCREENSHOT_FAILED", traceback.format_exc())
        return None

    def _traced_build(window):
        _log("BUILD_BEGIN")
        _snapshot("BUILD_SCREEN_BEFORE")
        result = original_build(window)
        _log("BUILD_END", result)
        _snapshot("BUILD_SCREEN_AFTER")
        _report_ui_state(window, "BUILD_UI")
        try:
            bpy.app.timers.register(
                lambda: _capture_delayed(window),
                first_interval=1.0,
            )
            _log("DELAYED_CAPTURE_SCHEDULED")
        except Exception:
            _log("DELAYED_CAPTURE_SCHEDULE_FAILED", traceback.format_exc())
        return result

    def _traced_schedule(workspace_name="Substance Painter", first_interval=0.15):
        _log("SCHEDULE_BEGIN", workspace_name, first_interval)
        result = original_schedule(workspace_name, first_interval)
        _log("SCHEDULE_END", result)
        return result

    def _traced_setup(context):
        _log("SETUP_BEGIN")
        _snapshot("SETUP_BEFORE")
        result = original_setup(context)
        _log("SETUP_END", result)
        _snapshot("SETUP_AFTER")
        return result

    module._build_substance_6pane_layout = _traced_build
    module._schedule_substance_layout_rebuild = _traced_schedule
    module._setup_substance_workspace = _traced_setup

    heartbeat = {"count": 0}

    def _heartbeat():
        heartbeat["count"] += 1
        _snapshot("HEARTBEAT_" + str(heartbeat["count"]))
        return 0.5 if heartbeat["count"] < 20 else None

    def _enter_mode():
        _log("ENTER_TIMER_BEGIN")
        _snapshot("ENTER_TIMER_BEFORE")
        try:
            result = bpy.ops.paint.enter_substance_mode()
            _log("ENTER_TIMER_RESULT", result)
        except Exception:
            _log("ENTER_TIMER_FAILED", traceback.format_exc())
        _snapshot("ENTER_TIMER_AFTER")
        return None

    _snapshot("TRACE_READY")
    bpy.app.timers.register(_heartbeat, first_interval=0.25)
    bpy.app.timers.register(_enter_mode, first_interval=1.0)
except Exception:
    _log("TRACE_SETUP_FAILED", traceback.format_exc())


