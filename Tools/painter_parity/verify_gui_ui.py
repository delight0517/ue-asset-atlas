import importlib
import math
import os
import traceback
import time
import bpy
import addon_utils

OUT_DIR = r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\work\painter-ui-visual-review-20261202\actual-atlas-mode-capture\painter-default-flow-20261203"
os.makedirs(OUT_DIR, exist_ok=True)
SHOT1 = os.path.join(OUT_DIR, "ui_painting_3d2d.png")
SHOT2 = os.path.join(OUT_DIR, "ui_bake_viz.png")
LOG_PATH = os.path.join(OUT_DIR, "gui_verification.log")


def _log(*values):
    message = " ".join(str(value) for value in values)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as log_file:
            log_file.write(message + chr(10))
    except Exception:
        pass
    print(message)


try:
    with open(LOG_PATH, "w", encoding="utf-8") as log_file:
        log_file.write("")
except Exception:
    pass

try:
    bpy.context.preferences.view.show_splash = False
except Exception:
    pass

state = {"step": 0}
_log("GUI_VERIFY_START", bpy.app.version_string, bpy.app.binary_path)


def _safe_quit():
    _log("GUI_SAFE_QUIT")
    try:
        bpy.ops.wm.quit_blender()
    except Exception:
        os._exit(0)
    return None


def _main_3d_area(screen):
    views = [a for a in screen.areas if a.type == "VIEW_3D"]
    if not views:
        return None
    try:
        op_editor = importlib.import_module("bl_ext.user_default.open_painter.ui.editor")
        registered = [a for a in views if op_editor.is_area(a)]
        if registered:
            return max(registered, key=lambda a: (a.width, a.x))
    except Exception:
        pass
    return max(views, key=lambda a: (a.x, a.width))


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

            for obj in list(bpy.data.objects):
                bpy.data.objects.remove(obj, do_unlink=True)

            area3d = max((a for a in screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
            reg = next(r for r in area3d.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg):
                bpy.ops.mesh.primitive_monkey_add(size=1.8, location=(0, 0, 0))
                low = bpy.context.active_object
                low.name = "TestProp_low"
                for poly in low.data.polygons:
                    poly.use_smooth = True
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

            # Leave the temporary VIEW_3D override before switching workspaces.
            # Blender's workspace operators must run against the live window context
            # so their queued screen rebuild timers can complete.
            _log("GUI_TEMP_OVERRIDE_RELEASED_BEFORE_MODE")
            res_enter = bpy.ops.paint.enter_substance_mode()
            _log("GUI_ATLAS_ENTER_RESULT:", res_enter)
            assert "FINISHED" in res_enter, "Atlas Substance Painter mode did not enter"

            state["step"] = 1
            return 2.0

        if state["step"] == 1:
            if "ui_settle_started" not in state:
                state["ui_settle_started"] = time.monotonic()
                _log("GUI_WAITING_FOR_OPEN_PAINTER_MOUNT")
                return 3.8
            if time.monotonic() - state["ui_settle_started"] < 3.8:
                return 0.25
            screen = win.screen
            _log("GUI_ATLAS_WORKSPACE:", win.workspace.name)
            assert win.workspace.name == "Substance Painter", "Atlas mode did not switch to its dedicated workspace"
            views3d = [a for a in screen.areas if a.type == "VIEW_3D"]
            views2d = [a for a in screen.areas if a.type == "IMAGE_EDITOR"]
            asset_browsers = [
                a for a in screen.areas
                if a.type == "FILE_BROWSER" and a.ui_type == "ASSETS"
            ]
            _log("GUI_ATLAS_AREA_COUNTS:", len(views3d), len(views2d), len(asset_browsers))
            _log("GUI_ATLAS_MODE_FLAG:", bool(getattr(scene, "substance_painter_mode", False)))
            area3d_main = _main_3d_area(screen)
            if area3d_main is not None:
                _log("GUI_SHELF_BEFORE_F1:", getattr(area3d_main.spaces.active, "show_region_asset_shelf", None))
            if not (1 <= len(views3d) <= 2 and len(views2d) == 1 and len(asset_browsers) == 0):
                state["layout_waits"] = state.get("layout_waits", 0) + 1
                if state["layout_waits"] < 24:
                    return 0.25
            assert 1 <= len(views3d) <= 2, f"Expected 1-2 Painter/asset 3D views, found {len(views3d)}"
            assert len(views2d) == 1, f"Expected one Painter 2D view, found {len(views2d)}"
            assert len(asset_browsers) == 0, f"Expected the Painter asset panel instead of a generic browser, found {len(asset_browsers)}"
            area3d, area2d = _main_3d_area(screen), views2d[0]
            properties_docks = [
                area for area in screen.areas
                if area.type == "PROPERTIES"
                and any(space.type == "PROPERTIES" and space.context == "PHYSICS" for space in area.spaces)
            ]
            _log("GUI_PAINTER_PROPERTIES_DOCK_COUNT:", len(properties_docks))
            assert len(properties_docks) == 1, f"Expected one integrated Painter Properties dock, found {len(properties_docks)}"
            dock_area = properties_docks[0]
            dock_space = next(space for space in dock_area.spaces if space.type == "PROPERTIES")
            dock_panel = getattr(bpy.types, "OP_PT_properties_painter_dock", None)
            dock_region = next((r for r in dock_area.regions if r.type == "WINDOW"), None)
            with bpy.context.temp_override(window=win, screen=screen, area=dock_area, region=dock_region):
                dock_poll = bool(dock_panel and dock_panel.poll(bpy.context))
            _log("GUI_PAINTER_DOCK_VISIBLE:", dock_space.context, dock_poll)
            assert dock_space.context == "PHYSICS" and dock_poll, "Integrated Painter dock is not active and visible"
            sidebar_space = next((sp for sp in area3d.spaces if sp.type == "VIEW_3D"), area3d.spaces.active)
            _log("GUI_PAINTER_DUPLICATE_SIDEBAR_HIDDEN:", getattr(sidebar_space, "show_region_ui", None))
            assert not getattr(sidebar_space, "show_region_ui", False), "Duplicate Painter controls cover the 3D viewport"

            if not state.get("f1_performed"):
                region3d = next(r for r in area3d.regions if r.type == "WINDOW")
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                    f1_ready = bpy.ops.paint.open_painter_view_layout.poll()
                _log("GUI_F1_OPERATOR_POLL:", f1_ready)
                if not f1_ready:
                    state["f1_poll_waits"] = state.get("f1_poll_waits", 0) + 1
                    if state["f1_poll_waits"] < 16:
                        return 0.25
                assert f1_ready, "F1 layout operator is not ready for the registered Painter views"
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                    res_f1 = bpy.ops.paint.open_painter_view_layout("EXEC_DEFAULT", mode="SPLIT_3D_2D")
                _log("GUI_F1_SPLIT_RESULT:", res_f1)
                assert "FINISHED" in res_f1, "F1 split layout operator failed"
                state["f1_performed"] = True
                return 0.35
            screen = win.screen
            views3d = [a for a in screen.areas if a.type == "VIEW_3D"]
            views2d = [a for a in screen.areas if a.type == "IMAGE_EDITOR"]
            assert 1 <= len(views3d) <= 2, f"F1 layout produced {len(views3d)} 3D views"
            assert len(views2d) == 1, f"F1 layout produced {len(views2d)} 2D views instead of one"
            area3d, area2d = _main_3d_area(screen), views2d[0]
            from bl_ext.user_default.open_painter.ui import native as native_ui
            for editor in (area3d, area2d):
                space = editor.spaces.active
                if space is not None and space.type != editor.type:
                    space = next((sp for sp in editor.spaces if sp.type == editor.type), None)
                shelf_visible = getattr(space, "show_region_asset_shelf", None)
                expected_shelf = editor.type == "VIEW_3D"
                _log("GUI_PAINTER_ASSET_SHELF:", editor.type, shelf_visible, "expected:", expected_shelf)
                if shelf_visible is not expected_shelf:
                    state["shelf_waits"] = state.get("shelf_waits", 0) + 1
                    if state["shelf_waits"] < 12:
                        return 0.25
                assert shelf_visible is expected_shelf, (
                    f"Expected the 3D material shelf and no duplicate 2D shelf; "
                    f"{editor.type} reported {shelf_visible}"
                )

            region3d = next(r for r in area3d.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                bake_task_result = bpy.ops.open_painter.show_task("EXEC_DEFAULT", task="BAKE")
            _log("GUI_BAKE_TASK_RESULT:", bake_task_result)
            assert "FINISHED" in bake_task_result, "Painter Bake task did not open"
            assert not getattr(sidebar_space, "show_region_ui", False), "Bake task reopened the duplicate 3D sidebar"
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                paint_task_result = bpy.ops.open_painter.show_task("EXEC_DEFAULT", task="PAINTER")
            _log("GUI_PAINT_TASK_RESULT:", paint_task_result)
            assert "FINISHED" in paint_task_result, "Painter Paint task did not reopen"
            assert not getattr(sidebar_space, "show_region_ui", False), "Paint task reopened the duplicate 3D sidebar"

            if not state.get("material_applied"):
                ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
                layer_count_before_material = len(ts.layers)
                window_region = next(r for r in area3d.regions if r.type == "WINDOW")
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=window_region):
                    material_result = bpy.ops.open_painter.native_asset(
                        "EXEC_DEFAULT", entry_key="Fine Wood", apply_now=True
                    )
                fine_wood_layers = [layer for layer in ts.layers if layer.name == "Fine Wood"]
                _log(
                    "GUI_VISIBLE_ASSET_ACTION:",
                    material_result,
                    "layer_count:",
                    len(ts.layers),
                    "before:",
                    layer_count_before_material,
                    "matches:",
                    len(fine_wood_layers),
                )
                assert "FINISHED" in material_result
                assert len(ts.layers) == layer_count_before_material + 1 and len(fine_wood_layers) == 1, (
                    "One visible material action did not add exactly one Fill layer"
                )
                layer_preview_icon = native_ui._layer_preview_icon(fine_wood_layers[0], texture_set=ts, create=True)
                _log("GUI_LAYER_THUMBNAIL_ICON:", layer_preview_icon)
                assert layer_preview_icon, "Applied material has no layer thumbnail preview"
                area3d.tag_redraw()
                state["material_applied"] = True

            active = win.view_layer.objects.active
            _log("GUI_FOCUS_TARGET:", getattr(active, "name", None), "selected:", bool(active and active.select_get()))
            region3d = next(r for r in area3d.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                focus_result = bpy.ops.view3d.view_selected(use_all_regions=True)
            _log("GUI_MODEL_FRAME_RESULT:", focus_result)
            rv3d = area3d.spaces.active.region_3d
            rv3d.view_distance = max(float(rv3d.view_distance) * 1.15, 3.8)
            _log("GUI_MODEL_VIEW_DISTANCE:", round(rv3d.view_distance, 3))
            image_space = area2d.spaces.active
            image_sidebar_visible = bool(getattr(image_space, "show_region_ui", False))
            state["image_sidebar_hidden"] = not image_sidebar_visible
            _log("GUI_2D_SIDEBAR_VISIBLE:", image_sidebar_visible)
            _log("GUI_2D_ACTIVE_SPACE_MODE:", getattr(image_space, "ui_mode", None))
            assert state["image_sidebar_hidden"], "Duplicate Painter sidebar remains open in the 2D view"
            active_image = getattr(image_space, "image", None)
            state["image_ready"] = bool(active_image and active_image.size[0] and active_image.size[1])
            _log("GUI_2D_ACTIVE_IMAGE:", getattr(active_image, "name", None), "size:", tuple(active_image.size) if active_image else None, "has_data:", bool(active_image and active_image.has_data))
            _log("GUI_2D_DISPLAY_CHANNELS:", getattr(image_space, "display_channels", None), "source:", getattr(active_image, "source", None), "float:", getattr(active_image, "is_float", None), "channels:", getattr(active_image, "channels", None), "colorspace:", getattr(getattr(active_image, "colorspace_settings", None), "name", None))
            if state["image_ready"] and not state.get("fixture_texture_written") and getattr(active_image, "name", "").startswith("TestProp_low"):
                import numpy as np
                width, height = active_image.size
                x = np.arange(width, dtype=np.int32) // max(1, width // 8)
                y = np.arange(height, dtype=np.int32) // max(1, height // 8)
                checker = ((y[:, None] + x[None, :]) % 2).astype(np.float32)
                pixels = np.empty((height, width, 4), dtype=np.float32)
                pixels[..., 0] = 0.22 + 0.56 * checker
                pixels[..., 1] = 0.28 + 0.44 * (1.0 - checker)
                pixels[..., 2] = 0.35 + 0.32 * checker
                pixels[..., 3] = 1.0
                active_image.pixels.foreach_set(pixels.ravel())
                try:
                    active_image.gl_free()
                except Exception:
                    pass
                active_image.update()
                image_space.image = None
                image_space.image = active_image
                area2d.tag_redraw()
                first_index = 0
                alternate_index = ((height // 2) * width + (width // 8)) * 4
                _log(
                    "GUI_FIXTURE_TEXTURE_PATTERN:",
                    "8x8 checker",
                    tuple(active_image.size),
                    "pixels:",
                    tuple(round(float(value), 3) for value in active_image.pixels[first_index:first_index + 4]),
                    tuple(round(float(value), 3) for value in active_image.pixels[alternate_index:alternate_index + 4]),
                    "editor_image:",
                    getattr(image_space.image, "name", None),
                )
                state["fixture_texture_written"] = True
                return 0.35
            if active_image:
                region2d = next(r for r in area2d.regions if r.type == "WINDOW")
                with bpy.context.temp_override(window=win, screen=screen, area=area2d, region=region2d):
                    image_fit_result = bpy.ops.image.view_all(fit_view=True)
                _log("GUI_2D_FIT_RESULT:", image_fit_result)
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
            if getattr(ts, "dirty", False) and state.get("fine_wood_settle", 0) < 4:
                state["fine_wood_settle"] = state.get("fine_wood_settle", 0) + 1
                _log("GUI_WAITING_FOR_FINE_WOOD_SETTLE:", state["fine_wood_settle"], "dirty:", ts.dirty)
                return 0.35
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=SHOT1)
            _log("GUI_SAVED_SHOT1:", SHOT1)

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
                bpy.ops.open_painter.show_task("EXEC_DEFAULT", task="BAKE")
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
            area3d = _main_3d_area(screen)
            ui_reg = next((r for r in area3d.regions if r.type == "UI"), None)
            if ui_reg and ui_reg.active_panel_category != "Bake":
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=ui_reg):
                    ui_reg.active_panel_category = "Bake"
                    ui_reg.tag_redraw()
                state["step"] = 3
                return 1.0
            state["step"] = 3

        if state["step"] == 3:
            area3d = _main_3d_area(screen)
            ui_reg = next((r for r in area3d.regions if r.type == "UI"), None)
            if ui_reg:
                _log("GUI_BAKE_ACTIVE_CAT:", ui_reg.active_panel_category)
            assert scene.get("atlas_painter_active_task") == "BAKE", "Right dock did not switch to BAKE mode"
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=SHOT2)
            _log("GUI_SAVED_SHOT2:", SHOT2)
            state["step"] = 4
            return 0.5

        if state["step"] == 4:
            area3d = _main_3d_area(screen)
            region3d = next((r for r in area3d.regions if r.type == "WINDOW"), None)
            _log("GUI_BAKE_VIZ_CLEAR_BEGIN")
            try:
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                    clear_result = bpy.ops.open_painter.bake_viz_clear()
                    bpy.ops.open_painter.show_task("EXEC_DEFAULT", task="PAINTER")
                _log("GUI_BAKE_VIZ_CLEAR_RESULT:", clear_result)
            except Exception as exc:
                _log("GUI_BAKE_VIZ_CLEAR_ERROR:", repr(exc))
            _log("GUI_BAKE_VIZ_CLEAR_DONE")
            state["step"] = 5
            return 0.5

        if state["step"] == 5:
            area3d = _main_3d_area(screen)
            region3d = next(r for r in area3d.regions if r.type == "WINDOW")
            _log("GUI_F2_ONLY3D_BEGIN")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                res_f2 = bpy.ops.paint.open_painter_view_layout(mode="ONLY_3D")
            _log("GUI_F2_ONLY3D_RESULT:", res_f2, "areas_3d:", len([a for a in win.screen.areas if a.type == "VIEW_3D"]), "areas_2d:", len([a for a in win.screen.areas if a.type == "IMAGE_EDITOR"]))
            assert "FINISHED" in res_f2, "F2 ONLY_3D layout operator failed"
            state["step"] = 6
            return 0.5

        if state["step"] == 6:
            screen = win.screen
            area3d = _main_3d_area(screen)
            assert area3d is not None, "No 3D Painter area remains after ONLY_3D"
            region3d = next(r for r in area3d.regions if r.type == "WINDOW")
            _log("GUI_F1_RETURN_TO_SPLIT_BEGIN")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=region3d):
                res_f1 = bpy.ops.paint.open_painter_view_layout("EXEC_DEFAULT", mode="SPLIT_3D_2D")
            screen = win.screen
            split3d = len([a for a in screen.areas if a.type == "VIEW_3D"])
            split2d = len([a for a in screen.areas if a.type == "IMAGE_EDITOR"])
            _log("GUI_F1_RETURN_TO_SPLIT_RESULT:", res_f1, "areas_3d:", split3d, "areas_2d:", split2d)
            assert "FINISHED" in res_f1, "F1 split layout operator failed after F2"
            assert 1 <= split3d <= 2 and split2d == 1, "F1 did not restore 3D and 2D views"
            state["step"] = 7
            return 0.5

        if state["step"] == 7:
            screen = win.screen
            area3d = _main_3d_area(screen)
            area2d = next((a for a in screen.areas if a.type == "IMAGE_EDITOR"), None)
            target_area = area3d or area2d
            assert target_area is not None, "No Painter area remains before ONLY_2D"
            region = next(r for r in target_area.regions if r.type == "WINDOW")
            _log("GUI_F3_ONLY2D_BEGIN")
            with bpy.context.temp_override(window=win, screen=screen, area=target_area, region=region):
                res_f3 = bpy.ops.paint.open_painter_view_layout("EXEC_DEFAULT", mode="ONLY_2D")
            screen = win.screen
            final3d = len([a for a in screen.areas if a.type == "VIEW_3D"])
            final2d = len([a for a in screen.areas if a.type == "IMAGE_EDITOR"])
            _log("GUI_F3_ONLY2D_RESULT:", res_f3, "areas_3d:", final3d, "areas_2d:", final2d)
            assert "FINISHED" in res_f3, "F3 ONLY_2D layout operator failed"
            assert final2d == 1, f"F3 should retain one 2D view, found {final2d}"
            assert state.get("image_ready"), "Painter 2D view has no active texture image"
            _log("GUI_VERIFICATION_OK")
            _safe_quit()
            return None
    except Exception:
        _log("GUI_VERIFICATION_ERROR:", traceback.format_exc())
        _safe_quit()
        return None


bpy.app.timers.register(_run_step, first_interval=0.5)
bpy.app.timers.register(_safe_quit, first_interval=120.0, persistent=True)

