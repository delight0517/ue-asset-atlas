import importlib
import math
import os
import traceback
import bpy
import addon_utils

OUT_DIR = r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\work\open-painter-acceptance-latest"
os.makedirs(OUT_DIR, exist_ok=True)
SHOT1 = os.path.join(OUT_DIR, "ui_painting_3d2d.png")
SHOT2 = os.path.join(OUT_DIR, "ui_bake_viz.png")

try:
    bpy.context.preferences.view.show_splash = False
except Exception:
    pass

state = {"step": 0}


def _safe_quit():
    try:
        bpy.ops.wm.quit_blender()
    except Exception:
        os._exit(0)
    return None


def _run_step():
    try:
        wm = bpy.context.window_manager
        if not wm or not wm.windows:
            return 0.5
        win = wm.windows[0]
        screen = win.screen
        scene = win.scene

        if state["step"] == 0:
            addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
            addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)
            scene.substance_painter_mode = True

            for obj in list(bpy.data.objects):
                bpy.data.objects.remove(obj, do_unlink=True)

            area3d = max((a for a in screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
            reg = next(r for r in area3d.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg):
                bpy.ops.mesh.primitive_monkey_add(size=1.8, location=(0, 0, 0))
                low = bpy.context.active_object
                low.name = "TestProp_low"
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(66.0))
                bpy.ops.mesh.mark_seam(clear=False)
                bpy.ops.object.mode_set(mode="OBJECT")

                bpy.ops.mesh.primitive_monkey_add(size=1.84, location=(0, 0, 0))
                high = bpy.context.active_object
                high.name = "TestProp_high"
                mod = high.modifiers.new("Sub", "SUBSURF")
                mod.levels = 1
                mod.render_levels = 1

                bpy.ops.object.select_all(action="DESELECT")
                low.select_set(True)
                win.view_layer.objects.active = low

                bpy.ops.open_painter.texture_set(action="ADD")
                ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
                ts.name = "M_GasMask_Test"
                ts.resolution = "1024"
                bpy.ops.open_painter.layer(action="FILL")
                bpy.ops.open_painter.layer(action="PAINT")

                bpy.ops.open_painter.workspace()
                res_f1 = bpy.ops.paint.open_painter_view_layout(mode="SPLIT_3D_2D")
                print("GUI_F1_SPLIT_RESULT:", res_f1)
                bpy.ops.paint.open_painter_shortcut(action="FOCUS_VIEW")
                try:
                    bpy.ops.open_painter.paint(mask=False)
                except Exception as exc:
                    print("GUI_PAINT_ENTER_NOTE:", exc)

            native_ui = importlib.import_module("bl_ext.user_default.open_painter.ui.native")
            native_ui._focus_pending.clear()
            for a in screen.areas:
                if a.type in {"VIEW_3D", "IMAGE_EDITOR"}:
                    ui_reg = next((r for r in a.regions if r.type == "UI"), None)
                    if ui_reg:
                        try:
                            with bpy.context.temp_override(window=win, screen=screen, area=a, region=ui_reg):
                                ui_reg.active_panel_category = "Painter"
                        except Exception:
                            pass

            state["step"] = 1
            return 2.0

        if state["step"] == 1:
            area3d = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
            area2d = next((a for a in screen.areas if a.type == "IMAGE_EDITOR"), None)
            print("GUI_3D2D_AREAS:", area3d is not None, area2d is not None)
            assert area3d is not None and area2d is not None, "F1 did not create 3D | 2D split view"

            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=SHOT1)
            print("GUI_SAVED_SHOT1:", SHOT1)

            # Switch to Bake tab and enable Baking Visualization
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
            ts.bake.selected_to_active = True
            ts.bake.relative_to_bounds = False
            ts.bake.max_frontal_distance = 0.04
            ts.bake.viz_cage_surface = True
            ts.bake.viz_cage_wireframe = True
            ts.bake.viz_show_uv_seams = True
            reg = next(r for r in area3d.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg):
                try:
                    bpy.ops.open_painter.paint(stop=True)
                except Exception:
                    pass
                bpy.ops.open_painter.bake(action="MATCH_SOURCES")
            native_ui = importlib.import_module("bl_ext.user_default.open_painter.ui.native")
            native_ui._focus_pending.clear()
            ui_reg = next((r for r in area3d.regions if r.type == "UI"), None)
            if ui_reg:
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=ui_reg):
                    ui_reg.active_panel_category = "Bake"
                    ui_reg.tag_redraw()
            bv = importlib.import_module("bl_ext.user_default.open_painter.ui.bake_view")
            bv.sync_bake_visualization(bpy.context, ts)
            state["step"] = 2
            return 1.5

        if state["step"] == 2:
            area3d = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
            ui_reg = next((r for r in area3d.regions if r.type == "UI"), None)
            if ui_reg and ui_reg.active_panel_category != "Bake":
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=ui_reg):
                    ui_reg.active_panel_category = "Bake"
                    ui_reg.tag_redraw()
                state["step"] = 3
                return 1.0
            state["step"] = 3

        if state["step"] == 3:
            area3d = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
            ui_reg = next((r for r in area3d.regions if r.type == "UI"), None)
            if ui_reg:
                print("GUI_BAKE_ACTIVE_CAT:", ui_reg.active_panel_category)
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=SHOT2)
                print("GUI_SAVED_SHOT2:", SHOT2)
                bpy.ops.open_painter.bake_viz_clear()
                res_f2 = bpy.ops.paint.open_painter_view_layout(mode="ONLY_3D")
                print("GUI_F2_ONLY3D_RESULT:", res_f2, "areas_3d:", len([a for a in screen.areas if a.type == "VIEW_3D"]), "areas_2d:", len([a for a in screen.areas if a.type == "IMAGE_EDITOR"]))

            area3d_after = next((a for a in screen.areas if a.type == "VIEW_3D"), None)
            assert area3d_after is not None, "No VIEW_3D after ONLY_3D"
            reg_after = next(r for r in area3d_after.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d_after, region=reg_after):
                res_f3 = bpy.ops.paint.open_painter_view_layout(mode="ONLY_2D")
                print("GUI_F3_ONLY2D_RESULT:", res_f3, "areas_3d:", len([a for a in screen.areas if a.type == "VIEW_3D"]), "areas_2d:", len([a for a in screen.areas if a.type == "IMAGE_EDITOR"]))

            assert len([a for a in screen.areas if a.type == "IMAGE_EDITOR"]) == 1
            print("GUI_VERIFICATION_OK")
            _safe_quit()
            return None
    except Exception:
        traceback.print_exc()
        _safe_quit()
        return None


bpy.app.timers.register(_run_step, first_interval=0.5)
bpy.app.timers.register(_safe_quit, first_interval=30.0, persistent=True)
