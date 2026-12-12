"""Isolated Blender trace: capture synchronously after the installed Painter view operator."""
import addon_utils
import bpy
import importlib
import json
import pathlib
import traceback

ROOT = pathlib.Path(r"C:\Users\delig\Desktop\app dev\ue-asset-atlas")
OUT = ROOT / "work" / "painter-ui-visual-review-20261202" / "actual-atlas-mode-capture"
LOG = OUT / "native-view-postfix-trace.log"
SHOT = OUT / "native-view-postfix-trace.png"
OUT.mkdir(parents=True, exist_ok=True)


def log(*items):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(" ".join(str(x) for x in items) + "\n")
        f.flush()


LOG.write_text("", encoding="utf-8")
for name in ("bl_ext.user_default.open_painter", "substance_painter_mode"):
    addon_utils.enable(name, default_set=False, persistent=False)

spm = importlib.import_module("substance_painter_mode")
native = importlib.import_module("bl_ext.user_default.open_painter.ui.native")
bake_view = importlib.import_module("bl_ext.user_default.open_painter.ui.bake_view")
original_native_run = native.OP_OT_native_view.run
original_task_execute = bake_view.OP_OT_show_task.execute


def snapshot(label, context):
    screen = getattr(context, "screen", None)
    area = getattr(context, "area", None)
    space = next((s for s in area.spaces if s.type == "VIEW_3D"), None) if area else None
    state = {
        "label": label,
        "workspace": getattr(getattr(context, "workspace", None), "name", None),
        "dock": spm._substance_properties_dock_available(screen),
        "area": getattr(area, "type", None),
        "sidebar": getattr(space, "show_region_ui", None),
        "shelf": getattr(space, "show_region_asset_shelf", None),
        "areas": [(a.type, a.width, a.height) for a in screen.areas] if screen else [],
    }
    log("STATE", json.dumps(state, sort_keys=True))
    if (
        label == "NATIVE_VIEW_3D"
        and state["dock"]
        and state["sidebar"] is False
        and state["shelf"] is False
        and area is not None
        and area.type == "VIEW_3D"
    ):
        try:
            region = next(r for r in area.regions if r.type == "WINDOW")
            with bpy.context.temp_override(
                window=context.window, screen=screen, area=area, region=region
            ):
                result = bpy.ops.screen.screenshot(filepath=str(SHOT))
            log("SCREENSHOT", result, str(SHOT))
        except Exception:
            log("SCREENSHOT_ERROR", traceback.format_exc())


def traced_native_run(self, context):
    result = original_native_run(self, context)
    if self.view == "VIEW_3D" and getattr(context.scene, "substance_painter_mode", False):
        snapshot("NATIVE_VIEW_3D", context)
    return result


def traced_task_execute(self, context):
    result = original_task_execute(self, context)
    if getattr(context.scene, "substance_painter_mode", False):
        snapshot("TASK_" + self.task, context)
    return result


native.OP_OT_native_view.run = traced_native_run
bake_view.OP_OT_show_task.execute = traced_task_execute

for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
area = next(a for a in bpy.context.window.screen.areas if a.type == "VIEW_3D")
region = next(r for r in area.regions if r.type == "WINDOW")
with bpy.context.temp_override(window=bpy.context.window, area=area, region=region):
    bpy.ops.mesh.primitive_monkey_add(size=1.8)
    obj = bpy.context.active_object
    obj.name = "PainterParityProbe"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project()
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.open_painter.texture_set(action="ADD")
    ts = bpy.context.scene.open_painter.texture_sets[bpy.context.scene.open_painter.active_texture_set]
    ts.name = "ParityProbe"
    bpy.ops.open_painter.layer(action="FILL")


def enter_later():
    log("ENTER", bpy.ops.paint.enter_substance_mode())
    return None


bpy.app.timers.register(enter_later, first_interval=1.0)
log("TRACE_READY", bpy.app.version_string)
