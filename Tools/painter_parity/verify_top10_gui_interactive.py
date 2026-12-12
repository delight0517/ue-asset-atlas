import importlib
import math
import os
import tempfile
import traceback
from pathlib import Path

import addon_utils
import bpy
import numpy as np

OUT_DIR = Path(
    r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\work\painter-ui-visual-review-20261202\actual-atlas-mode-capture\top10-live-check-20261203"
)
OUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = OUT_DIR / "interactive_check.log"
TMP_EXPORT_DIR = Path(tempfile.mkdtemp(prefix="atlas_top10_gui_"))

SHOTS = {
    1: OUT_DIR / "01_pbr_layers_and_bake.png",
    2: OUT_DIR / "02_masks_and_smart_masks.png",
    3: OUT_DIR / "03_triplanar_anchor_filters.png",
    4: OUT_DIR / "04_decal_and_smart_material.png",
    5: OUT_DIR / "05_export_and_top10_dock.png",
}

with LOG_PATH.open("w", encoding="utf-8") as f:
    f.write("")


def _log(*parts):
    line = " ".join(str(p) for p in parts)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


try:
    bpy.context.preferences.view.show_splash = False
except Exception:
    pass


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


def _base_color_pixels(scene, ts):
    snap = importlib.import_module("bl_ext.user_default.open_painter.evaluation.composite_snapshot")
    img = snap.for_view(scene, ts, "BASE_COLOR")
    assert img is not None and img.size[0] > 0, "Composite BASE_COLOR image missing"
    arr = np.empty(len(img.pixels), dtype=np.float32)
    img.pixels.foreach_get(arr)
    arr = arr.reshape((img.size[1], img.size[0], 4))
    return img, arr


def _wait_gpu_settle(win, screen, area3d, area2d, ts, state_key):
    count = state.get(state_key, 0)
    if getattr(ts, "dirty", False) and count < 6:
        state[state_key] = count + 1
        area3d.tag_redraw()
        if area2d:
            area2d.tag_redraw()
        return False
    return True


def _select_only(win, target_obj, mode=None):
    cur = win.view_layer.objects.active
    if cur is not None and cur.mode != "OBJECT" and (cur != target_obj or mode is not None):
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    if cur != target_obj or (win.view_layer.objects.active and win.view_layer.objects.active.mode == "OBJECT"):
        for obj in win.view_layer.objects:
            obj.select_set(obj == target_obj)
        win.view_layer.objects.active = target_obj
    if mode is not None and target_obj.mode != mode:
        try:
            bpy.ops.object.mode_set(mode=mode)
        except Exception:
            pass


def _frame_hero_view(win, screen, area3d, area2d, hero_obj):
    _select_only(win, hero_obj)
    reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
        bpy.ops.view3d.view_selected(use_all_regions=True)
    rv3d = area3d.spaces.active.region_3d
    rv3d.view_distance = max(float(rv3d.view_distance) * 1.12, 3.6)
    area3d.tag_redraw()
    if area2d:
        reg2d = next(r for r in area2d.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=win, screen=screen, area=area2d, region=reg2d):
            try:
                bpy.ops.image.view_all(fit_view=True)
            except Exception:
                pass
        area2d.tag_redraw()


def _safe_quit():
    _log("GUI_TOP10_INTERACTIVE_OK")
    try:
        bpy.ops.wm.quit_blender()
    except Exception:
        os._exit(0)
    return None


state = {"step": 0, "snapshots": {}}


def _tick():
    try:
        wm = bpy.context.window_manager
        if not wm or not wm.windows:
            return 0.4
        win = wm.windows[0]
        screen = win.screen
        scene = win.scene

        if state["step"] == 0:
            addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
            addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)
            addon_utils.enable("substance_painter_export", default_set=False, persistent=False)

            for obj in list(bpy.data.objects):
                bpy.data.objects.remove(obj, do_unlink=True)

            area3d = max((a for a in screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
            reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                bpy.ops.mesh.primitive_monkey_add(size=1.8, location=(0, 0, 0))
                low = bpy.context.active_object
                low.name = "HeroProp_low"
                for poly in low.data.polygons:
                    poly.use_smooth = True
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(66.0))
                bpy.ops.object.mode_set(mode="OBJECT")
                mat = bpy.data.materials.new("M_HeroProp")
                mat.use_nodes = True
                low.data.materials.append(mat)
                bpy.ops.open_painter.texture_set(action="ADD")
                ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
                ts.name = "M_HeroProp"
                ts.resolution = "512"

            res_enter = bpy.ops.paint.enter_substance_mode()
            assert "FINISHED" in res_enter, f"enter_substance_mode failed: {res_enter}"
            _log("STEP_0_ENTER_MODE_OK")
            state["step"] = 1
            return 3.5

        if state["step"] == 1:
            views3d = [a for a in screen.areas if a.type == "VIEW_3D"]
            views2d = [a for a in screen.areas if a.type == "IMAGE_EDITOR"]
            if not (1 <= len(views3d) <= 2 and len(views2d) == 1):
                state["mount_waits"] = state.get("mount_waits", 0) + 1
                if state["mount_waits"] < 25:
                    return 0.3
            assert 1 <= len(views3d) <= 2 and len(views2d) == 1, (len(views3d), len(views2d))
            area3d = _main_3d_area(screen)
            area2d = views2d[0]
            reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
            if not state.get("f1_done"):
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                    if not bpy.ops.paint.open_painter_view_layout.poll():
                        state["f1_waits"] = state.get("f1_waits", 0) + 1
                        assert state["f1_waits"] < 20, "F1 layout never polled True"
                        return 0.25
                    assert "FINISHED" in bpy.ops.paint.open_painter_view_layout("EXEC_DEFAULT", mode="SPLIT_3D_2D")
                state["f1_done"] = True
                return 0.4

            hero = bpy.data.objects["HeroProp_low"]
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
            ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")

            if not state.get("step1_acted"):
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                    _select_only(win, hero, mode="OBJECT")
                    # Feature 10 part A: Low -> High + Full 12-Map Bake
                    assert "FINISHED" in bpy.ops.paint.atlas_make_highpoly_from_low("EXEC_DEFAULT")
                    assert "FINISHED" in bpy.ops.paint.atlas_easy_bake_all("EXEC_DEFAULT", preset="FULL", resolution="512")
                    # Hide high-poly helper cleanly so viewport displays baked HeroProp_low clearly
                    high_obj = bpy.data.objects.get("HeroProp_high")
                    if high_obj is not None:
                        high_obj.hide_viewport = True
                        high_obj.hide_render = True
                    _select_only(win, hero, mode="TEXTURE_PAINT")
                    # Feature 1: PBR Layer Stack (Base Metallic Steel + Painted Weathering Folder)
                    assert "FINISHED" in bpy.ops.open_painter.layer("EXEC_DEFAULT", action="FILL")
                    base_fill = ls.active(ts)
                    base_fill.name = "Steel Base"
                    ls.channel_for(base_fill, "BASE_COLOR").color = (0.16, 0.24, 0.34, 1.0)
                    ls.channel_for(base_fill, "METALLIC").value = 0.85
                    ls.channel_for(base_fill, "ROUGHNESS").value = 0.32
                    assert "FINISHED" in bpy.ops.open_painter.layer("EXEC_DEFAULT", action="PAINT")
                    paint_l = ls.active(ts)
                    paint_l.name = "Oil Accent"
                    paint_l.blend_mode = "MULTIPLY"
                    paint_l.opacity = 0.70
                _frame_hero_view(win, screen, area3d, area2d, hero)
                state["steel_layer_id"] = base_fill.id
                state["step1_acted"] = True
                return 0.5

            if not _wait_gpu_settle(win, screen, area3d, area2d, ts, "settle1"):
                return 0.35

            img1, arr1 = _base_color_pixels(scene, ts)
            state["snapshots"][1] = arr1[..., :3].copy()
            area2d.spaces.active.image = img1
            _frame_hero_view(win, screen, area3d, area2d, hero)
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=str(SHOTS[1]))
            _log("STEP_1_PBR_LAYERS_BAKE_OK mean=", np.round(arr1[..., :3].mean(axis=(0, 1)), 3).tolist())
            state["step"] = 2
            return 0.35

        if state["step"] == 2:
            area3d = _main_3d_area(screen)
            area2d = next(a for a in screen.areas if a.type == "IMAGE_EDITOR")
            reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
            hero = bpy.data.objects["HeroProp_low"]
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
            ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")

            if not state.get("step2_acted"):
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                    # Add a top bright Gold Coat Fill layer so masks + Smart Edge Wear visibly reveal on Suzanne
                    assert "FINISHED" in bpy.ops.open_painter.layer("EXEC_DEFAULT", action="FILL")
                    wear_layer = ls.active(ts)
                    wear_layer.name = "Exposed Silver Edge"
                    ls.channel_for(wear_layer, "BASE_COLOR").color = (0.86, 0.80, 0.62, 1.0)
                    ls.channel_for(wear_layer, "METALLIC").value = 0.95
                    ls.channel_for(wear_layer, "ROUGHNESS").value = 0.22
                    # Feature 2: Black/White Mask + Face Selection + UV Island + Color ID
                    assert "FINISHED" in bpy.ops.paint.atlas_quick_mask_add("EXEC_DEFAULT", mask_mode="BLACK")
                    assert "FINISHED" in bpy.ops.paint.atlas_quick_mask_add("EXEC_DEFAULT", mask_mode="WHITE")
                    # Remove White mask or use Edge Wear on top so wear edges show strongly
                    bpy.ops.open_painter.mask("EXEC_DEFAULT", action="DELETE")
                    # Feature 3: Smart Masks (Edge Wear + AO Dirt + Top Dust)
                    assert "FINISHED" in bpy.ops.paint.apply_smart_mask("EXEC_DEFAULT", mask_type="EDGE_WEAR")
                    edge_mask = wear_layer.masks[wear_layer.active_mask]
                    edge_mask.contrast = 3.5
                    # Add UV Island / Face Selection + Color ID masks too on a secondary layer to confirm ops work live
                    _select_only(win, hero, mode="EDIT")
                    bpy.ops.mesh.select_mode(type="FACE")
                    bpy.ops.mesh.select_all(action="DESELECT")
                    bpy.ops.object.mode_set(mode="OBJECT")
                    hero.data.polygons[0].select = True
                    hero.data.polygons[1].select = True
                    bpy.ops.object.mode_set(mode="EDIT")
                    assert "FINISHED" in bpy.ops.paint.open_painter_mask_from_faces("EXEC_DEFAULT")
                    assert "FINISHED" in bpy.ops.paint.open_painter_mask_from_uv_islands("EXEC_DEFAULT")
                    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
                    assert "FINISHED" in bpy.ops.paint.open_painter_mask_from_color_id("EXEC_DEFAULT", id_color=(0.8, 0.2, 0.2), tolerance=0.1)
                    # Keep the EDGE_WEAR generator active alone on wear_layer for crisp visual wear
                    for idx in reversed(range(len(wear_layer.masks))):
                        if wear_layer.masks[idx].name != "MG Edge Wear":
                            wear_layer.active_mask = idx
                            bpy.ops.open_painter.mask("EXEC_DEFAULT", action="DELETE")
                    ls.invalidate(ts)
                state["wear_layer_id"] = wear_layer.id
                state["step2_acted"] = True
                return 0.6

            if not _wait_gpu_settle(win, screen, area3d, area2d, ts, "settle2"):
                return 0.35

            img2, arr2 = _base_color_pixels(scene, ts)
            state["snapshots"][2] = arr2[..., :3].copy()
            diff_12 = float(np.abs(state["snapshots"][2] - state["snapshots"][1]).mean())
            std_2 = float(state["snapshots"][2].std())
            assert diff_12 > 0.005 and std_2 > 0.02, f"Expected visible smart mask wear change (diff={diff_12}, std={std_2})"
            area2d.spaces.active.image = img2
            _frame_hero_view(win, screen, area3d, area2d, hero)
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=str(SHOTS[2]))
            _log("STEP_2_MASKS_SMART_MASKS_OK diff_12=", round(diff_12, 4), "std_2=", round(std_2, 4))
            state["step"] = 3
            return 0.35

        if state["step"] == 3:
            area3d = _main_3d_area(screen)
            area2d = next(a for a in screen.areas if a.type == "IMAGE_EDITOR")
            reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
            hero = bpy.data.objects["HeroProp_low"]
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
            ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")

            if not state.get("step3_acted"):
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                    # Activate Steel Base layer, apply Procedural FBM + Triplanar + Anchor + Filters (Slope Blur, Levels, HSL)
                    ts.active_layer = next(i for i, l in enumerate(ts.layers) if l.id == state["steel_layer_id"])
                    steel = ls.active(ts)
                    base_ch = ls.channel_for(steel, "BASE_COLOR")
                    base_ch.procedural = "FBM"
                    base_ch.procedural_scale = 10.0
                    base_ch.color = (0.12, 0.45, 0.72, 1.0)
                    scene.open_painter.properties_channel = "BASE_COLOR"
                    # Feature 6: Tri-Planar + scale
                    assert "FINISHED" in bpy.ops.paint.atlas_toggle_triplanar("EXEC_DEFAULT", mode="TRIPLANAR", triplanar_hardness=8.0)
                    base_ch.fill_scale = (3.0, 3.0)
                    # Feature 7: Anchor Points
                    assert "FINISHED" in bpy.ops.paint.atlas_add_anchor_point("EXEC_DEFAULT", target="MASK", anchor_name="LiveAnchorMask")
                    assert "FINISHED" in bpy.ops.paint.atlas_add_anchor_point("EXEC_DEFAULT", target="CHANNEL", anchor_name="LiveAnchorChannel")
                    # Feature 8: Filters (HSL Hue Shift +0.35 + Levels + Slope Blur on mask)
                    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect("EXEC_DEFAULT", filter_kind="HSL", on_mask=False)
                    hsl_fx = base_ch.effects[base_ch.active_effect]
                    hsl_fx.hue = 0.35
                    hsl_fx.saturation = 1.6
                    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect("EXEC_DEFAULT", filter_kind="LEVELS", on_mask=False)
                    # Mask Slope Blur on Exposed Silver Edge layer
                    ts.active_layer = next(i for i, l in enumerate(ts.layers) if l.id == state["wear_layer_id"])
                    assert "FINISHED" in bpy.ops.paint.atlas_add_filter_effect("EXEC_DEFAULT", filter_kind="SLOPE_BLUR", on_mask=True)
                    ls.invalidate(ts)
                state["step3_acted"] = True
                return 0.6

            if not _wait_gpu_settle(win, screen, area3d, area2d, ts, "settle3"):
                return 0.35

            img3, arr3 = _base_color_pixels(scene, ts)
            state["snapshots"][3] = arr3[..., :3].copy()
            diff_23 = float(np.abs(state["snapshots"][3] - state["snapshots"][2]).mean())
            assert diff_23 > 0.01, f"Expected visible Triplanar/Filter color change (diff={diff_23})"
            area2d.spaces.active.image = img3
            _frame_hero_view(win, screen, area3d, area2d, hero)
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=str(SHOTS[3]))
            _log("STEP_3_TRIPLANAR_ANCHOR_FILTERS_OK diff_23=", round(diff_23, 4), "mean3=", np.round(arr3[..., :3].mean(axis=(0, 1)), 3).tolist())
            state["step"] = 4
            return 0.35

        if state["step"] == 4:
            area3d = _main_3d_area(screen)
            area2d = next(a for a in screen.areas if a.type == "IMAGE_EDITOR")
            reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
            hero = bpy.data.objects["HeroProp_low"]
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]
            ls = importlib.import_module("bl_ext.user_default.open_painter.core.layer_stack")

            if not state.get("step4_acted"):
                # Create a crisp 128x128 yellow/black hazard stripe decal texture
                d_img = bpy.data.images.new("CautionStripeDecal", width=128, height=128, alpha=True)
                yy, xx = np.mgrid[0:128, 0:128]
                stripe = (((xx + yy) // 16) % 2) == 0
                rgba = np.zeros((128, 128, 4), dtype=np.float32)
                rgba[..., 0] = np.where(stripe, 0.98, 0.08)
                rgba[..., 1] = np.where(stripe, 0.78, 0.08)
                rgba[..., 2] = np.where(stripe, 0.05, 0.08)
                rgba[..., 3] = 1.0
                d_img.pixels.foreach_set(rgba.ravel())
                d_img.pack()

                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                    # Place cursor on front of Suzanne and project Decal
                    scene.cursor.location = (0.0, -0.75, 0.25)
                    # Put Decal at top of layer stack
                    ts.active_layer = len(ts.layers) - 1
                    assert "FINISHED" in bpy.ops.paint.atlas_add_decal_layer(
                        "EXEC_DEFAULT", decal_name="HazardBadge", size=0.65, image_name=d_img.name
                    )
                    decal_layer = ls.active(ts)
                    if decal_layer.decal_object is not None:
                        decal_layer.decal_object.rotation_euler = (math.radians(90.0), 0.0, 0.0)
                    # Feature 4: Save & Reload Smart Material
                    sm_path = TMP_EXPORT_DIR / "HeroArmorTop10.openpaintmaterial"
                    assert "FINISHED" in bpy.ops.paint.atlas_create_smart_material(
                        "EXEC_DEFAULT", material_name="HeroArmorTop10", filepath=str(sm_path), save_selected_folder=False
                    )
                    assert sm_path.exists() and sm_path.stat().st_size > 0
                    ls.invalidate(ts)
                state["sm_path"] = str(sm_path)
                state["step4_acted"] = True
                return 0.6

            if not _wait_gpu_settle(win, screen, area3d, area2d, ts, "settle4"):
                return 0.35

            img4, arr4 = _base_color_pixels(scene, ts)
            state["snapshots"][4] = arr4[..., :3].copy()
            diff_34 = float(np.abs(state["snapshots"][4] - state["snapshots"][3]).mean())
            assert diff_34 > 0.002, f"Expected visible Decal change in composite (diff={diff_34})"
            area2d.spaces.active.image = img4
            _frame_hero_view(win, screen, area3d, area2d, hero)
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=str(SHOTS[4]))
            _log("STEP_4_DECAL_AND_SMARTMAT_OK diff_34=", round(diff_34, 4), "sm_size=", Path(state["sm_path"]).stat().st_size)
            state["step"] = 5
            return 0.35

        if state["step"] == 5:
            area3d = _main_3d_area(screen)
            area2d = next(a for a in screen.areas if a.type == "IMAGE_EDITOR")
            reg3d = next(r for r in area3d.regions if r.type == "WINDOW")
            hero = bpy.data.objects["HeroProp_low"]
            ts = scene.open_painter.texture_sets[scene.open_painter.active_texture_set]

            if not state.get("step5_acted"):
                with bpy.context.temp_override(window=win, screen=screen, area=area3d, region=reg3d):
                    _select_only(win, hero, mode="TEXTURE_PAINT")
                    # Feature 5 check: pressure curves on active paint brush
                    brush = getattr(scene.tool_settings.image_paint, "brush", None)
                    if brush is not None:
                        brush.atlas_painter_minimum_size = 35.0
                        brush.atlas_painter_minimum_opacity = 20.0
                    # Feature 10 part B: UE5 Channel-Packed Export
                    ue_out = TMP_EXPORT_DIR / "ue5_out"
                    assert "FINISHED" in bpy.ops.paint.atlas_quick_export_preset(
                        "EXEC_DEFAULT", preset="UNREAL", export_dir=str(ue_out), overwrite=True
                    )
                    pngs = list(ue_out.glob("*.png"))
                    assert len(pngs) >= 3, f"Expected >=3 UE5 PNGs, got {pngs}"
                    for p in pngs:
                        loaded = bpy.data.images.load(str(p), check_existing=False)
                        buf = np.empty(len(loaded.pixels), dtype=np.float32)
                        loaded.pixels.foreach_get(buf)
                        assert float(buf.std()) > 0.005, f"Exported PNG looks blank: {p.name}"
                        bpy.data.images.remove(loaded)
                    bpy.ops.open_painter.show_task("EXEC_DEFAULT", task="PAINTER")
                state["ue_pngs"] = [p.name for p in pngs]
                state["step5_acted"] = True
                return 0.5

            if not _wait_gpu_settle(win, screen, area3d, area2d, ts, "settle5"):
                return 0.35

            for obj in bpy.data.objects:
                if obj.name.startswith("OP_Decal_"):
                    obj.hide_viewport = True
            _log("STEP_5_2D_BEFORE_REFRESH:", getattr(area2d.spaces.active.image, "name", None))
            img5, arr5 = _base_color_pixels(scene, ts)
            area2d.spaces.active.image = img5
            _frame_hero_view(win, screen, area3d, area2d, hero)
            with bpy.context.temp_override(window=win, screen=screen, area=area3d):
                bpy.ops.screen.screenshot(filepath=str(SHOTS[5]))
            _log("STEP_5_EXPORT_AND_DOCK_OK files=", state["ue_pngs"], "img5=", img5.name, "std5=", round(float(arr5[..., :3].std()), 4))
            bpy.app.timers.register(_safe_quit, first_interval=0.2)
            return None

    except Exception as exc:
        _log("GUI_TOP10_INTERACTIVE_FAILED:", repr(exc))
        _log(traceback.format_exc())
        os._exit(1)
    return 0.5


bpy.app.timers.register(_tick, first_interval=1.2)
