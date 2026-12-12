bl_info = {
    "name": "UE Asset Atlas: Solid View Ghost Zone (Translucent + Unclickable)",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar (N) > Atlas Ghost  |  Ctrl+Alt+Shift+G",
    "description": "Make selected spatial zone objects semi-transparent in Solid View while keeping them unclickable so you can work inside them.",
    "category": "3D View",
}

_GHOST_PROP = "atlas_ghost_zone"
_ORIG_DISPLAY_PROP = "atlas_ghost_orig_display"
_ORIG_HIDE_SELECT_PROP = "atlas_ghost_orig_hide_select"
_ORIG_SHOW_WIRE_PROP = "atlas_ghost_orig_show_wire"


def clamp_alpha(value):
    """Clamp viewport translucent alpha into a safe visible range [0.02, 0.95]."""
    v = float(value)
    if v < 0.02:
        return 0.02
    if v > 0.95:
        return 0.95
    return v


def normalize_rgb(rgb):
    """Normalize a 3-float RGB tuple into [0.0, 1.0]."""
    if len(rgb) < 3:
        raise ValueError("RGB sequence must have at least 3 channels")
    return tuple(max(0.0, min(1.0, float(rgb[i]))) for i in range(3))


def make_ghost_state_snapshot(display_type="TEXTURED", hide_select=False, show_wire=False):
    """Capture original object viewport flags before enabling Ghost Zone mode."""
    return {
        "display_type": str(display_type or "TEXTURED"),
        "hide_select": bool(hide_select),
        "show_wire": bool(show_wire),
    }


def restore_ghost_state_snapshot(snapshot):
    """Decode saved original object viewport flags with safe defaults."""
    if not isinstance(snapshot, dict):
        return ("TEXTURED", False, False)
    disp = str(snapshot.get("display_type") or "TEXTURED")
    if disp not in {"BOUNDS", "WIRE", "SOLID", "TEXTURED"}:
        disp = "TEXTURED"
    return (disp, bool(snapshot.get("hide_select", False)), bool(snapshot.get("show_wire", False)))


try:
    import bpy
    import gpu
    from bpy.props import BoolProperty, FloatProperty, FloatVectorProperty
    from gpu_extras.batch import batch_for_shader
    from mathutils import Vector

    _HAS_BPY = True
except ImportError:
    bpy = None
    gpu = None
    _HAS_BPY = False


if _HAS_BPY:
    try:
        import numpy as _np

        _HAS_NUMPY = True
    except ImportError:
        _np = None
        _HAS_NUMPY = False

    _DRAW_HANDLE = None
    _BATCH_CACHE = {}

    def _invalidate_ghost_cache(obj_name=None):
        if obj_name is None:
            _BATCH_CACHE.clear()
        else:
            _BATCH_CACHE.pop(obj_name, None)

    def _tag_all_view3d_redraw():
        wm = getattr(bpy.context, "window_manager", None)
        if not wm:
            return
        for win in wm.windows:
            scr = win.screen
            if not scr:
                continue
            for area in scr.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()

    def _is_ghost_object(obj):
        return bool(obj and obj.get(_GHOST_PROP))

    def _iter_ghost_objects(scene):
        if not scene:
            return []
        return [obj for obj in scene.objects if _is_ghost_object(obj)]

    def _build_world_tri_batch(obj, depsgraph):
        eval_obj = obj.evaluated_get(depsgraph)
        mw = eval_obj.matrix_world
        mw_key = tuple(round(mw[r][c], 5) for r in range(4) for c in range(4))

        mesh = eval_obj.to_mesh(preserve_all_data_layers=False, depsgraph=depsgraph)
        if mesh is None:
            return None
        try:
            mesh.calc_loop_triangles()
            tri_count = len(mesh.loop_triangles)
            vert_count = len(mesh.vertices)
            if tri_count == 0 or vert_count == 0:
                return None

            cache_key = (mw_key, vert_count, tri_count)
            cached = _BATCH_CACHE.get(obj.name)
            if cached and cached[0] == cache_key:
                return cached[1]

            if _HAS_NUMPY and vert_count >= 4:
                coords = _np.empty(vert_count * 3, dtype=_np.float32)
                mesh.vertices.foreach_get("co", coords)
                pts = coords.reshape((vert_count, 3))
                rot = _np.array([[mw[r][c] for c in range(3)] for r in range(3)], dtype=_np.float32)
                trans = _np.array([mw[0][3], mw[1][3], mw[2][3]], dtype=_np.float32)
                world_pts = pts @ rot.T + trans

                tri_idx = _np.empty(tri_count * 3, dtype=_np.int32)
                mesh.loop_triangles.foreach_get("vertices", tri_idx)
                pos_list = world_pts.tolist()
                idx_list = tri_idx.reshape((tri_count, 3)).tolist()
            else:
                pos_list = [tuple(mw @ v.co) for v in mesh.vertices]
                idx_list = [tuple(lt.vertices) for lt in mesh.loop_triangles]

            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            batch = batch_for_shader(shader, "TRIS", {"pos": pos_list}, indices=idx_list)
            _BATCH_CACHE[obj.name] = (cache_key, batch)
            return batch
        finally:
            eval_obj.to_mesh_clear()

    def _draw_ghost_zones_callback():
        context = bpy.context
        scene = getattr(context, "scene", None)
        space = getattr(context, "space_data", None)
        if not scene or not space or space.type != "VIEW_3D":
            return
        shading = getattr(space, "shading", None)
        if not shading or shading.type not in {"SOLID", "WIREFRAME"}:
            return

        ghosts = [obj for obj in _iter_ghost_objects(scene) if obj.type == "MESH" and obj.visible_get()]
        if not ghosts:
            return

        settings = getattr(scene, "atlas_ghost_zone", None)
        rgb = normalize_rgb(settings.color) if settings else (0.20, 0.72, 0.98)
        alpha = clamp_alpha(settings.alpha) if settings else 0.16

        depsgraph = context.evaluated_depsgraph_get()
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")

        prev_blend = gpu.state.blend_get()
        prev_depth_test = gpu.state.depth_test_get()
        prev_depth_mask = gpu.state.depth_mask_get()
        try:
            gpu.state.blend_set("ALPHA")
            gpu.state.depth_test_set("LESS_EQUAL")
            gpu.state.depth_mask_set(False)
            shader.bind()
            shader.uniform_float("color", (rgb[0], rgb[1], rgb[2], alpha))

            for obj in ghosts:
                batch = _build_world_tri_batch(obj, depsgraph)
                if batch is not None:
                    batch.draw(shader)
        finally:
            gpu.state.depth_mask_set(prev_depth_mask)
            gpu.state.depth_test_set(prev_depth_test)
            gpu.state.blend_set(prev_blend)

    def _apply_ghost_to_object(obj, lock_click=True, show_outline=True):
        if obj.type != "MESH":
            return False
        if not obj.get(_GHOST_PROP):
            snap = make_ghost_state_snapshot(obj.display_type, obj.hide_select, obj.show_wire)
            obj[_ORIG_DISPLAY_PROP] = snap["display_type"]
            obj[_ORIG_HIDE_SELECT_PROP] = 1 if snap["hide_select"] else 0
            obj[_ORIG_SHOW_WIRE_PROP] = 1 if snap["show_wire"] else 0
        obj[_GHOST_PROP] = True
        obj.display_type = "WIRE" if show_outline else "BOUNDS"
        obj.show_wire = bool(show_outline)
        if lock_click:
            obj.hide_select = True
            obj.select_set(False)
        _invalidate_ghost_cache(obj.name)
        return True

    def _restore_ghost_from_object(obj):
        if not obj or not obj.get(_GHOST_PROP):
            return False
        snap = {
            "display_type": obj.get(_ORIG_DISPLAY_PROP, "TEXTURED"),
            "hide_select": bool(obj.get(_ORIG_HIDE_SELECT_PROP, 0)),
            "show_wire": bool(obj.get(_ORIG_SHOW_WIRE_PROP, 0)),
        }
        disp, hide_sel, show_w = restore_ghost_state_snapshot(snap)
        obj.display_type = disp
        obj.hide_select = hide_sel
        obj.show_wire = show_w
        for prop in (_GHOST_PROP, _ORIG_DISPLAY_PROP, _ORIG_HIDE_SELECT_PROP, _ORIG_SHOW_WIRE_PROP):
            if prop in obj:
                del obj[prop]
        _invalidate_ghost_cache(obj.name)
        return True

    def _on_ghost_visual_update(self, context):
        scene = getattr(context, "scene", None)
        if scene:
            for obj in _iter_ghost_objects(scene):
                if obj.type == "MESH":
                    obj.display_type = "WIRE" if self.show_outline else "BOUNDS"
                    obj.show_wire = bool(self.show_outline)
        _tag_all_view3d_redraw()

    class AtlasGhostZoneSettings(bpy.types.PropertyGroup):
        alpha: FloatProperty(
            name="투명도",
            description="Solid View에서 공간 오브젝트의 반투명 불투명도 (낮을수록 더 투명)",
            default=0.16,
            min=0.02,
            max=0.90,
            step=2,
            precision=2,
            update=_on_ghost_visual_update,
        )
        color: FloatVectorProperty(
            name="공간 색상",
            subtype="COLOR",
            size=3,
            default=(0.20, 0.72, 0.98),
            min=0.0,
            max=1.0,
            update=_on_ghost_visual_update,
        )
        lock_click: BoolProperty(
            name="클릭 잠금 (선택 불가)",
            description="반투명 공간이 뷰포트 클릭을 가로채지 않고 안쪽 오브젝트만 클릭되도록 잠급니다",
            default=True,
        )
        show_outline: BoolProperty(
            name="외곽선/와이어 표시",
            description="반투명 공간 경계선을 Solid View에서 같이 표시합니다",
            default=True,
            update=_on_ghost_visual_update,
        )
        zone_size_x: FloatProperty(name="가로(m)", default=4.0, min=0.1, soft_max=100.0)
        zone_size_y: FloatProperty(name="세로(m)", default=4.0, min=0.1, soft_max=100.0)
        zone_size_z: FloatProperty(name="높이(m)", default=3.0, min=0.1, soft_max=100.0)

    class ATLAS_OT_ghost_enable(bpy.types.Operator):
        bl_idname = "atlas.ghost_enable"
        bl_label = "선택 오브젝트 반투명 + 클릭 잠금"
        bl_description = "선택한 메쉬 오브젝트를 Solid View에서 반투명 공간 가이드로 바꾸고 클릭되지 않게 잠급니다"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            settings = context.scene.atlas_ghost_zone
            selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
            if not selected:
                self.report({"WARNING"}, "반투명으로 지정할 메쉬 오브젝트를 1개 이상 선택하세요.")
                return {"CANCELLED"}
            count = 0
            for obj in selected:
                if _apply_ghost_to_object(obj, lock_click=settings.lock_click, show_outline=settings.show_outline):
                    count += 1
            _tag_all_view3d_redraw()
            self.report({"INFO"}, f"{count}개 오브젝트를 Solid View 반투명{'·클릭잠금' if settings.lock_click else ''} 상태로 전환했습니다.")
            return {"FINISHED"}

    class ATLAS_OT_ghost_create_zone(bpy.types.Operator):
        bl_idname = "atlas.ghost_create_zone"
        bl_label = "새 반투명 공간 존 박스 생성"
        bl_description = "바닥 Z=0 기준으로 반투명·클릭 불가 공간 구역 박스를 즉시 생성합니다"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            settings = context.scene.atlas_ghost_zone
            sx = max(0.05, float(settings.zone_size_x))
            sy = max(0.05, float(settings.zone_size_y))
            sz = max(0.05, float(settings.zone_size_z))

            cursor = context.scene.cursor.location
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(cursor.x, cursor.y, sz * 0.5))
            zone = context.active_object
            zone.name = "Atlas_SpaceZone"
            zone.scale = (sx, sy, sz)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            _apply_ghost_to_object(zone, lock_click=settings.lock_click, show_outline=settings.show_outline)
            _tag_all_view3d_redraw()
            self.report({"INFO"}, f"'{zone.name}' 반투명 공간 존을 생성했습니다 ({sx:.1f}×{sy:.1f}×{sz:.1f}m).")
            return {"FINISHED"}

    class ATLAS_OT_ghost_toggle_lock(bpy.types.Operator):
        bl_idname = "atlas.ghost_toggle_lock"
        bl_label = "반투명 공간 클릭 잠금 전환"
        bl_description = "반투명 공간 오브젝트의 클릭 잠금을 해제해 선택하거나 다시 잠급니다"
        bl_options = {"REGISTER", "UNDO"}

        object_name: bpy.props.StringProperty()

        def execute(self, context):
            obj = context.scene.objects.get(self.object_name)
            if not obj:
                return {"CANCELLED"}
            if obj.hide_select:
                obj.hide_select = False
                bpy.ops.object.select_all(action="DESELECT")
                obj.select_set(True)
                context.view_layer.objects.active = obj
                self.report({"INFO"}, f"'{obj.name}' 클릭 잠금 해제 · 선택됨 (위치/크기 수정 후 다시 잠그세요)")
            else:
                obj.hide_select = True
                obj.select_set(False)
                self.report({"INFO"}, f"'{obj.name}' 클릭 다시 잠금 완료")
            _tag_all_view3d_redraw()
            return {"FINISHED"}

    class ATLAS_OT_ghost_toggle_hide(bpy.types.Operator):
        bl_idname = "atlas.ghost_toggle_hide"
        bl_label = "반투명 공간 표시 전환"
        bl_options = {"REGISTER", "UNDO"}

        object_name: bpy.props.StringProperty()

        def execute(self, context):
            obj = context.scene.objects.get(self.object_name)
            if not obj:
                return {"CANCELLED"}
            obj.hide_set(not obj.hide_get())
            _tag_all_view3d_redraw()
            return {"FINISHED"}

    class ATLAS_OT_ghost_restore(bpy.types.Operator):
        bl_idname = "atlas.ghost_restore"
        bl_label = "반투명 공간 일반 오브젝트 복원"
        bl_description = "반투명 및 클릭 잠금을 해제하고 원래 오브젝트 표시 상태로 복원합니다"
        bl_options = {"REGISTER", "UNDO"}

        object_name: bpy.props.StringProperty(default="")
        restore_all: BoolProperty(default=False)

        def execute(self, context):
            targets = []
            if self.restore_all:
                targets = _iter_ghost_objects(context.scene)
            elif self.object_name:
                o = context.scene.objects.get(self.object_name)
                if o:
                    targets = [o]
            else:
                targets = [o for o in context.selected_objects if _is_ghost_object(o)]

            count = 0
            for obj in targets:
                if _restore_ghost_from_object(obj):
                    count += 1
            _tag_all_view3d_redraw()
            if count == 0:
                self.report({"WARNING"}, "복원할 반투명 공간 오브젝트가 없습니다.")
                return {"CANCELLED"}
            self.report({"INFO"}, f"{count}개 오브젝트를 일반 표시·선택 상태로 복원했습니다.")
            return {"FINISHED"}

    class ATLAS_OT_ghost_color_preset(bpy.types.Operator):
        bl_idname = "atlas.ghost_color_preset"
        bl_label = "공간 색상 프리셋"
        bl_options = {"REGISTER", "UNDO"}

        rgb: FloatVectorProperty(size=3, default=(0.20, 0.72, 0.98))

        def execute(self, context):
            context.scene.atlas_ghost_zone.color = normalize_rgb(self.rgb)
            _tag_all_view3d_redraw()
            return {"FINISHED"}

    class VIEW3D_PT_atlas_ghost_zone(bpy.types.Panel):
        bl_label = "Atlas Ghost Zone (Solid 반투명)"
        bl_idname = "VIEW3D_PT_atlas_ghost_zone"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Atlas Ghost"

        def draw(self, context):
            layout = self.layout
            settings = context.scene.atlas_ghost_zone
            ghosts = _iter_ghost_objects(context.scene)

            box_main = layout.box()
            box_main.label(text="Solid View 반투명 + 클릭 방지", icon="GHOST_ENABLED")
            box_main.prop(settings, "lock_click")
            box_main.prop(settings, "show_outline")
            box_main.operator("atlas.ghost_enable", text="선택 오브젝트 → 반투명·클릭잠금", icon="LOCKED")

            box_style = layout.box()
            box_style.label(text="표시 스타일 (Solid View 전용)", icon="SHADING_SOLID")
            box_style.prop(settings, "alpha", slider=True)
            row_col = box_style.row(align=True)
            row_col.prop(settings, "color", text="")
            for label, rgb in (
                ("하늘", (0.20, 0.72, 0.98)),
                ("주황", (0.92, 0.56, 0.24)),
                ("초록", (0.25, 0.85, 0.45)),
                ("빨강", (0.95, 0.30, 0.30)),
            ):
                op = row_col.operator("atlas.ghost_color_preset", text=label)
                op.rgb = rgb

            box_new = layout.box()
            box_new.label(text="새 공간 영역 박스 바로 만들기", icon="CUBE")
            row_dim = box_new.row(align=True)
            row_dim.prop(settings, "zone_size_x", text="X")
            row_dim.prop(settings, "zone_size_y", text="Y")
            row_dim.prop(settings, "zone_size_z", text="Z")
            box_new.operator("atlas.ghost_create_zone", text="새 반투명 공간 존 생성", icon="ADD")

            box_list = layout.box()
            row_hdr = box_list.row(align=True)
            row_hdr.label(text=f"지정된 공간 ({len(ghosts)}개)", icon="OUTLINER_OB_MESH")
            if ghosts:
                op_all = row_hdr.operator("atlas.ghost_restore", text="전체 복원")
                op_all.restore_all = True

            if not ghosts:
                box_list.label(text="아직 반투명 공간으로 지정된 오브젝트가 없습니다.", icon="INFO")
            else:
                for g in ghosts:
                    row = box_list.row(align=True)
                    row.label(text=g.name)
                    op_lock = row.operator(
                        "atlas.ghost_toggle_lock",
                        text="",
                        icon="LOCKED" if g.hide_select else "UNLOCKED",
                    )
                    op_lock.object_name = g.name
                    op_hide = row.operator(
                        "atlas.ghost_toggle_hide",
                        text="",
                        icon="HIDE_ON" if g.hide_get() else "HIDE_OFF",
                    )
                    op_hide.object_name = g.name
                    op_res = row.operator("atlas.ghost_restore", text="", icon="LOOP_BACK")
                    op_res.object_name = g.name
                    op_res.restore_all = False

    class VIEW3D_MT_atlas_ghost_menu(bpy.types.Menu):
        bl_label = "Atlas Solid 반투명 공간 존"
        bl_idname = "VIEW3D_MT_atlas_ghost_menu"

        def draw(self, context):
            layout = self.layout
            layout.operator("atlas.ghost_enable", text="선택 오브젝트 → 반투명 + 클릭 잠금", icon="LOCKED")
            layout.operator("atlas.ghost_create_zone", text="새 반투명 공간 존 생성", icon="ADD")
            op_all = layout.operator("atlas.ghost_restore", text="모든 반투명 공간 일반 복원", icon="LOOP_BACK")
            op_all.restore_all = True

    _CLASSES = (
        AtlasGhostZoneSettings,
        ATLAS_OT_ghost_enable,
        ATLAS_OT_ghost_create_zone,
        ATLAS_OT_ghost_toggle_lock,
        ATLAS_OT_ghost_toggle_hide,
        ATLAS_OT_ghost_restore,
        ATLAS_OT_ghost_color_preset,
        VIEW3D_PT_atlas_ghost_zone,
        VIEW3D_MT_atlas_ghost_menu,
    )
    _ADDON_KEYMAPS = []

    def register():
        global _DRAW_HANDLE
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
        bpy.types.Scene.atlas_ghost_zone = bpy.props.PointerProperty(type=AtlasGhostZoneSettings)
        if _DRAW_HANDLE is None:
            _DRAW_HANDLE = bpy.types.SpaceView3D.draw_handler_add(
                _draw_ghost_zones_callback, (), "WINDOW", "POST_VIEW"
            )
        wm = bpy.context.window_manager
        kc = wm.keyconfigs.addon if wm else None
        if kc:
            km = kc.keymaps.new(name="Object Mode", space_type="EMPTY")
            kmi = km.keymap_items.new("wm.call_menu", "G", "PRESS", ctrl=True, alt=True, shift=True)
            kmi.properties.name = VIEW3D_MT_atlas_ghost_menu.bl_idname
            _ADDON_KEYMAPS.append((km, kmi))
        _tag_all_view3d_redraw()

    def unregister():
        global _DRAW_HANDLE
        for km, kmi in _ADDON_KEYMAPS:
            try:
                km.keymap_items.remove(kmi)
            except Exception:
                pass
        _ADDON_KEYMAPS.clear()
        if _DRAW_HANDLE is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_DRAW_HANDLE, "WINDOW")
            _DRAW_HANDLE = None
        _BATCH_CACHE.clear()
        if hasattr(bpy.types.Scene, "atlas_ghost_zone"):
            del bpy.types.Scene.atlas_ghost_zone
        for cls in reversed(_CLASSES):
            bpy.utils.unregister_class(cls)
        _tag_all_view3d_redraw()


if __name__ == "__main__" and _HAS_BPY:
    register()
