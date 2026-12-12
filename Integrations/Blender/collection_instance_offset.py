bl_info = {
    "name": "UE Asset Atlas: 1-Click Collection Instance Offset",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar (N) > Atlas Offset  |  Ctrl+Alt+Shift+O",
    "description": "Set Collection Instance Offset (bottom-center, center, Z=0, or 3D cursor) in 1 click without moving any original objects.",
    "category": "Object",
}


def compute_world_bounds_from_points(points):
    """Return (min_xyz, max_xyz) for a non-empty sequence of 3D points."""
    pts = list(points)
    if not pts:
        raise ValueError("Cannot compute bounds from empty point sequence")
    min_x = min(float(p[0]) for p in pts)
    min_y = min(float(p[1]) for p in pts)
    min_z = min(float(p[2]) for p in pts)
    max_x = max(float(p[0]) for p in pts)
    max_y = max(float(p[1]) for p in pts)
    max_z = max(float(p[2]) for p in pts)
    return (min_x, min_y, min_z), (max_x, max_y, max_z)


def compute_offset_point(min_xyz, max_xyz, anchor_mode="BOTTOM_CENTER"):
    """Compute target collection instance_offset coordinate (x, y, z) from world bounds."""
    cx = 0.5 * (float(min_xyz[0]) + float(max_xyz[0]))
    cy = 0.5 * (float(min_xyz[1]) + float(max_xyz[1]))
    cz = 0.5 * (float(min_xyz[2]) + float(max_xyz[2]))
    min_y = float(min_xyz[1])
    min_z = float(min_xyz[2])

    mode = str(anchor_mode or "BOTTOM_CENTER").upper()
    if mode == "BOTTOM_CENTER":
        return (cx, cy, min_z)
    if mode == "CENTER":
        return (cx, cy, cz)
    if mode == "BOTTOM_FRONT":
        return (cx, min_y, min_z)
    if mode == "ORIGIN_Z0":
        return (cx, cy, 0.0)
    raise ValueError(f"Unsupported anchor_mode: {anchor_mode}")


try:
    import bpy
    from bpy.props import BoolProperty, EnumProperty
    from mathutils import Vector

    _HAS_BPY = True
except ImportError:
    bpy = None
    _HAS_BPY = False


if _HAS_BPY:
    try:
        import numpy as _np

        _HAS_NUMPY = True
    except ImportError:
        _np = None
        _HAS_NUMPY = False

    def _object_bounds(obj):
        mw = obj.matrix_world
        if obj.type == "MESH" and obj.data and len(obj.data.vertices) > 0:
            verts = obj.data.vertices
            count = len(verts)
            if _HAS_NUMPY and count >= 16:
                coords = _np.empty(count * 3, dtype=_np.float64)
                verts.foreach_get("co", coords)
                pts = coords.reshape((count, 3))
                rot = _np.array([[mw[r][c] for c in range(3)] for r in range(3)], dtype=_np.float64)
                trans = _np.array([mw[0][3], mw[1][3], mw[2][3]], dtype=_np.float64)
                world_pts = pts @ rot.T + trans
                mn = world_pts.min(axis=0)
                mx = world_pts.max(axis=0)
                return (
                    (float(mn[0]), float(mn[1]), float(mn[2])),
                    (float(mx[0]), float(mx[1]), float(mx[2])),
                )
            world_verts = [tuple(mw @ v.co) for v in verts]
            return compute_world_bounds_from_points(world_verts)
        if hasattr(obj, "bound_box") and obj.bound_box:
            corners = [tuple(mw @ Vector(c)) for c in obj.bound_box]
            return compute_world_bounds_from_points(corners)
        t = mw.translation
        return (float(t.x), float(t.y), float(t.z)), (float(t.x), float(t.y), float(t.z))

    def _group_bounds(objects):
        mins = []
        maxs = []
        for obj in objects:
            mn, mx = _object_bounds(obj)
            mins.append(mn)
            maxs.append(mx)
        if not mins:
            raise ValueError("대상 오브젝트가 없습니다.")
        return (
            (min(p[0] for p in mins), min(p[1] for p in mins), min(p[2] for p in mins)),
            (max(p[0] for p in maxs), max(p[1] for p in maxs), max(p[2] for p in maxs)),
        )

    def _resolve_target_collection(context, create_if_scene_root=False):
        scene = context.scene
        active_col = getattr(context, "collection", None)
        if active_col and active_col != scene.collection:
            return active_col

        candidates = list(context.selected_objects)
        if context.active_object and context.active_object not in candidates:
            candidates.insert(0, context.active_object)

        for obj in candidates:
            for col in obj.users_collection:
                if col != scene.collection:
                    return col

        if create_if_scene_root and candidates:
            base_name = (context.active_object or candidates[0]).name
            col_name = f"{base_name}_AssetCol"
            new_col = bpy.data.collections.new(col_name)
            scene.collection.children.link(new_col)
            for obj in candidates:
                if new_col not in obj.users_collection:
                    new_col.objects.link(obj)
                if scene.collection in obj.users_collection:
                    scene.collection.objects.unlink(obj)
            return new_col

        return None

    class AtlasCollectionOffsetSettings(bpy.types.PropertyGroup):
        anchor_mode: EnumProperty(
            name="기준점 위치",
            description="컬렉션 Instance Offset으로 지정할 피벗 위치",
            items=[
                ("BOTTOM_CENTER", "바닥 정중앙 (문·가구 추천)", "선택 또는 컬렉션 전체 바운딩 박스 바닥 정중앙 (cx, cy, min_z)"),
                ("CENTER", "3D 정중앙 (Center)", "바운딩 박스 정중앙 (cx, cy, cz)"),
                ("BOTTOM_FRONT", "바닥 앞쪽 중앙 (-Y)", "바운딩 박스 앞면(-Y) 바닥 중앙"),
                ("ORIGIN_Z0", "바닥 Z=0 투영", "X/Y 정중앙에 Z=0 고정"),
                ("CURSOR", "현재 3D 커서 그대로", "지금 배치된 3D 커서 좌표를 그대로 사용"),
            ],
            default="BOTTOM_CENTER",
        )
        scope_mode: EnumProperty(
            name="계산 범위",
            description="오프셋 중심을 계산할 오브젝트 범위",
            items=[
                ("COLLECTION", "컬렉션 내 모든 오브젝트", "대상 컬렉션에 속한 모든 오브젝트 기준으로 계산"),
                ("SELECTED", "현재 선택한 오브젝트만", "지금 선택한 오브젝트(또는 Edit Mode 선택 요소) 기준으로 계산"),
            ],
            default="COLLECTION",
        )
        sync_cursor: BoolProperty(
            name="3D 커서도 같이 이동",
            description="계산된 기준점 위치에 3D 커서를 함께 옮겨 시각적으로 즉시 확인합니다",
            default=True,
        )
        auto_create_collection: BoolProperty(
            name="Scene 루트일 때 새 컬렉션 생성",
            description="오브젝트가 Scene Collection 최상단에만 있으면 자동으로 전용 컬렉션을 만들어 묶습니다",
            default=True,
        )

    class ATLAS_OT_col_offset_apply(bpy.types.Operator):
        bl_idname = "atlas.col_offset_apply"
        bl_label = "원클릭 Instance Offset 지정"
        bl_description = "원본 오브젝트 위치는 그대로 둔 채 3D 커서 배치 + 컬렉션 Instance Offset을 한 번에 설정합니다"
        bl_options = {"REGISTER", "UNDO"}

        anchor_override: EnumProperty(
            items=[
                ("SETTINGS", "설정값 사용", ""),
                ("BOTTOM_CENTER", "바닥 정중앙", ""),
                ("CENTER", "정중앙", ""),
                ("BOTTOM_FRONT", "바닥 앞 중앙", ""),
                ("ORIGIN_Z0", "Z=0 투영", ""),
                ("CURSOR", "3D 커서", ""),
            ],
            default="SETTINGS",
        )

        def execute(self, context):
            settings = context.scene.atlas_col_offset
            target_col = _resolve_target_collection(
                context, create_if_scene_root=settings.auto_create_collection
            )
            if target_col is None:
                self.report(
                    {"WARNING"},
                    "Scene Collection이 아닌 대상 컬렉션을 선택하거나 오브젝트를 선택하세요.",
                )
                return {"CANCELLED"}

            anchor = settings.anchor_mode if self.anchor_override == "SETTINGS" else self.anchor_override
            if anchor == "CURSOR":
                pivot = tuple(float(v) for v in context.scene.cursor.location)
            else:
                if context.mode == "EDIT_MESH" and context.active_object and context.active_object.type == "MESH":
                    obj = context.active_object
                    obj.update_from_editmode()
                    mw = obj.matrix_world
                    sel_pts = [tuple(mw @ v.co) for v in obj.data.vertices if v.select]
                    if sel_pts:
                        mn, mx = compute_world_bounds_from_points(sel_pts)
                    else:
                        mn, mx = _object_bounds(obj)
                else:
                    if settings.scope_mode == "SELECTED" and context.selected_objects:
                        objs = list(context.selected_objects)
                    else:
                        objs = list(target_col.all_objects) or list(context.selected_objects)
                    if not objs:
                        self.report({"WARNING"}, f"컬렉션 '{target_col.name}' 안에 오브젝트가 없습니다.")
                        return {"CANCELLED"}
                    mn, mx = _group_bounds(objs)
                pivot = compute_offset_point(mn, mx, anchor_mode=anchor)

            if settings.sync_cursor and anchor != "CURSOR":
                context.scene.cursor.location = Vector(pivot)

            target_col.instance_offset = Vector(pivot)
            self.report(
                {"INFO"},
                f"컬렉션 '{target_col.name}' Instance Offset → ({pivot[0]:.3f}, {pivot[1]:.3f}, {pivot[2]:.3f}) 적용 완료 (원본 이동 없음)",
            )
            return {"FINISHED"}

    class ATLAS_OT_col_offset_from_cursor(bpy.types.Operator):
        bl_idname = "atlas.col_offset_from_cursor"
        bl_label = "현재 3D 커서 → Offset 적용"
        bl_description = "Object > Collection > Set Offset from Cursor와 동일하게 현재 3D 커서 좌표를 바로 적용합니다"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            settings = context.scene.atlas_col_offset
            target_col = _resolve_target_collection(
                context, create_if_scene_root=settings.auto_create_collection
            )
            if target_col is None:
                self.report({"WARNING"}, "대상 컬렉션 또는 오브젝트를 먼저 선택하세요.")
                return {"CANCELLED"}
            cur = tuple(float(v) for v in context.scene.cursor.location)
            target_col.instance_offset = Vector(cur)
            self.report({"INFO"}, f"'{target_col.name}' Offset → 3D 커서 ({cur[0]:.3f}, {cur[1]:.3f}, {cur[2]:.3f})")
            return {"FINISHED"}

    class ATLAS_OT_col_spawn_instance(bpy.types.Operator):
        bl_idname = "atlas.col_spawn_instance"
        bl_label = "테스트 컬렉션 인스턴스 배치"
        bl_description = "설정된 Instance Offset을 피벗으로 삼는 Collection Instance Empty를 생성해 결과를 바로 확인합니다"
        bl_options = {"REGISTER", "UNDO"}

        at_cursor: BoolProperty(default=True)

        def execute(self, context):
            target_col = _resolve_target_collection(context, create_if_scene_root=False)
            if target_col is None:
                self.report({"WARNING"}, "인스턴스화할 컬렉션(또는 그 안의 오브젝트)을 선택하세요.")
                return {"CANCELLED"}
            inst = bpy.data.objects.new(f"{target_col.name}_Instance", None)
            inst.instance_type = "COLLECTION"
            inst.instance_collection = target_col
            inst.location = Vector(context.scene.cursor.location) if self.at_cursor else Vector((0.0, 0.0, 0.0))
            context.scene.collection.objects.link(inst)
            if context.mode == "OBJECT":
                bpy.ops.object.select_all(action="DESELECT")
                inst.select_set(True)
                context.view_layer.objects.active = inst
            self.report({"INFO"}, f"'{target_col.name}' 컬렉션 인스턴스 생성 완료 (원본 유지).")
            return {"FINISHED"}

    class ATLAS_OT_col_offset_reset(bpy.types.Operator):
        bl_idname = "atlas.col_offset_reset"
        bl_label = "Offset (0,0,0) 초기화"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            target_col = _resolve_target_collection(context, create_if_scene_root=False)
            if target_col is None:
                self.report({"WARNING"}, "초기화할 컬렉션을 선택하세요.")
                return {"CANCELLED"}
            target_col.instance_offset = Vector((0.0, 0.0, 0.0))
            self.report({"INFO"}, f"'{target_col.name}' Instance Offset을 (0, 0, 0)으로 초기화했습니다.")
            return {"FINISHED"}

    class VIEW3D_PT_atlas_col_offset(bpy.types.Panel):
        bl_label = "Atlas Collection Offset"
        bl_idname = "VIEW3D_PT_atlas_col_offset"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Atlas Offset"

        def draw(self, context):
            layout = self.layout
            settings = context.scene.atlas_col_offset
            target_col = _resolve_target_collection(context, create_if_scene_root=False)

            box_info = layout.box()
            if target_col is None:
                box_info.label(text="컬렉션 또는 안의 오브젝트를 선택하세요.", icon="INFO")
            else:
                off = target_col.instance_offset
                box_info.label(text=f"대상 컬렉션: {target_col.name}", icon="OUTLINER_COLLECTION")
                box_info.label(text=f"오브젝트 {len(target_col.all_objects)}개")
                box_info.label(text=f"현재 Offset: ({off.x:.3f}, {off.y:.3f}, {off.z:.3f})")

            box_opt = layout.box()
            box_opt.label(text="원본 이동 없이 피벗(Offset) 지정", icon="PIVOT_CURSOR")
            box_opt.prop(settings, "anchor_mode", text="")
            box_opt.prop(settings, "scope_mode", text="")
            box_opt.prop(settings, "sync_cursor")
            box_opt.prop(settings, "auto_create_collection")

            op_apply = box_opt.operator("atlas.col_offset_apply", text="1클릭 커서+Offset 지정", icon="CHECKMARK")
            op_apply.anchor_override = "SETTINGS"

            row_q = box_opt.row(align=True)
            op_bot = row_q.operator("atlas.col_offset_apply", text="바닥 중앙")
            op_bot.anchor_override = "BOTTOM_CENTER"
            op_ctr = row_q.operator("atlas.col_offset_apply", text="정중앙")
            op_ctr.anchor_override = "CENTER"
            op_cur = row_q.operator("atlas.col_offset_from_cursor", text="커서 적용")

            box_inst = layout.box()
            box_inst.label(text="검증 & 관리", icon="EMPTY_AXIS")
            row_i = box_inst.row(align=True)
            op_sp = row_i.operator("atlas.col_spawn_instance", text="원점에 인스턴스 생성", icon="DUPLICATE")
            op_sp.at_cursor = False
            box_inst.operator("atlas.col_offset_reset", text="Offset (0, 0, 0) 초기화", icon="LOOP_BACK")

    class VIEW3D_MT_atlas_col_offset_menu(bpy.types.Menu):
        bl_label = "Atlas 1클릭 Collection Instance Offset"
        bl_idname = "VIEW3D_MT_atlas_col_offset_menu"

        def draw(self, context):
            layout = self.layout
            for label, mode in (
                ("바닥 정중앙 → 커서+Offset 지정 (문/가구)", "BOTTOM_CENTER"),
                ("3D 정중앙 → 커서+Offset 지정", "CENTER"),
                ("바닥 앞쪽 중앙 → 커서+Offset 지정", "BOTTOM_FRONT"),
            ):
                op = layout.operator("atlas.col_offset_apply", text=label, icon="PIVOT_CURSOR")
                op.anchor_override = mode
            layout.separator()
            layout.operator("atlas.col_offset_from_cursor", text="현재 3D 커서 → Offset 적용", icon="CURSOR")
            op_sp = layout.operator("atlas.col_spawn_instance", text="원점에 컬렉션 인스턴스 배치", icon="DUPLICATE")
            op_sp.at_cursor = False

    _CLASSES = (
        AtlasCollectionOffsetSettings,
        ATLAS_OT_col_offset_apply,
        ATLAS_OT_col_offset_from_cursor,
        ATLAS_OT_col_spawn_instance,
        ATLAS_OT_col_offset_reset,
        VIEW3D_PT_atlas_col_offset,
        VIEW3D_MT_atlas_col_offset_menu,
    )
    _ADDON_KEYMAPS = []

    def register():
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
        bpy.types.Scene.atlas_col_offset = bpy.props.PointerProperty(type=AtlasCollectionOffsetSettings)
        wm = bpy.context.window_manager
        kc = wm.keyconfigs.addon if wm else None
        if kc:
            for km_name in ("Object Mode", "Mesh"):
                km = kc.keymaps.new(name=km_name, space_type="EMPTY")
                kmi = km.keymap_items.new("wm.call_menu", "O", "PRESS", ctrl=True, alt=True, shift=True)
                kmi.properties.name = VIEW3D_MT_atlas_col_offset_menu.bl_idname
                _ADDON_KEYMAPS.append((km, kmi))

    def unregister():
        for km, kmi in _ADDON_KEYMAPS:
            try:
                km.keymap_items.remove(kmi)
            except Exception:
                pass
        _ADDON_KEYMAPS.clear()
        if hasattr(bpy.types.Scene, "atlas_col_offset"):
            del bpy.types.Scene.atlas_col_offset
        for cls in reversed(_CLASSES):
            bpy.utils.unregister_class(cls)


if __name__ == "__main__" and _HAS_BPY:
    register()
