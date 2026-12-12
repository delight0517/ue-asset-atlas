bl_info = {
    "name": "UE Asset Atlas: Z=0 Floor-Anchored Scale",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar (N) > Atlas Z=0  |  Ctrl+Alt+Shift+Z",
    "description": "Scale individual objects OR an entire multi-object group as one unit while keeping the bottom face anchored at Z=0.",
    "category": "3D View",
}


def compute_bounds_from_points(points):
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


def compute_bottom_center_anchor(min_xyz, max_xyz):
    """Return the world-space bottom-center pivot (cx, cy, min_z)."""
    return (
        0.5 * (float(min_xyz[0]) + float(max_xyz[0])),
        0.5 * (float(min_xyz[1]) + float(max_xyz[1])),
        float(min_xyz[2]),
    )


def scale_point_about_floor_anchor(point, anchor, scale_xyz, snap_to_z0=True):
    """Scale a 3D point around anchor (ax, ay, az), keeping bottom at Z=0 when snap_to_z0 is True."""
    px, py, pz = float(point[0]), float(point[1]), float(point[2])
    ax, ay, az = float(anchor[0]), float(anchor[1]), float(anchor[2])
    sx, sy, sz = float(scale_xyz[0]), float(scale_xyz[1]), float(scale_xyz[2])
    target_z = 0.0 if snap_to_z0 else az
    return (
        ax + (px - ax) * sx,
        ay + (py - ay) * sy,
        target_z + (pz - az) * sz,
    )


def compute_scale_for_target_height(current_height, target_height, uniform_xy=True):
    """Compute (sx, sy, sz) to scale current_height to target_height."""
    cur = float(current_height)
    tgt = float(target_height)
    if cur <= 1e-8:
        raise ValueError("Current height is near zero; cannot compute height scale.")
    if tgt <= 1e-6:
        raise ValueError("Target height must be positive.")
    factor = tgt / cur
    if uniform_xy:
        return (factor, factor, factor)
    return (1.0, 1.0, factor)


def filter_root_selected_objects(objects):
    """Keep only objects whose ancestor chain does not include another selected object."""
    obj_list = list(objects)
    selected_set = set(obj_list)
    roots = []
    for obj in obj_list:
        parent = getattr(obj, "parent", None)
        has_selected_ancestor = False
        while parent is not None:
            if parent in selected_set:
                has_selected_ancestor = True
                break
            parent = getattr(parent, "parent", None)
        if not has_selected_ancestor:
            roots.append(obj)
    return roots


try:
    import bpy
    from bpy.props import (
        BoolProperty,
        EnumProperty,
        FloatProperty,
        FloatVectorProperty,
    )
    from mathutils import Matrix, Vector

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

    def _object_world_points(obj):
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
            return compute_bounds_from_points(world_verts)
        if hasattr(obj, "bound_box") and obj.bound_box:
            corners = [tuple(mw @ Vector(corner)) for corner in obj.bound_box]
            return compute_bounds_from_points(corners)
        t = mw.translation
        return (float(t.x), float(t.y), float(t.z)), (float(t.x), float(t.y), float(t.z))

    def _group_world_bounds(objects):
        mins = []
        maxs = []
        for obj in objects:
            mn, mx = _object_world_points(obj)
            mins.append(mn)
            maxs.append(mx)
        if not mins:
            raise ValueError("No selected objects")
        return (
            (min(p[0] for p in mins), min(p[1] for p in mins), min(p[2] for p in mins)),
            (max(p[0] for p in maxs), max(p[1] for p in maxs), max(p[2] for p in maxs)),
        )

    def _floor_scale_matrix(anchor, scale_xyz, snap_to_z0=True):
        ax, ay, az = float(anchor[0]), float(anchor[1]), float(anchor[2])
        sx, sy, sz = float(scale_xyz[0]), float(scale_xyz[1]), float(scale_xyz[2])
        target_z = 0.0 if snap_to_z0 else az
        shift = Matrix.Translation((0.0, 0.0, target_z - az))
        pivot = (
            Matrix.Translation((ax, ay, az))
            @ Matrix.Diagonal((sx, sy, sz, 1.0))
            @ Matrix.Translation((-ax, -ay, -az))
        )
        return shift @ pivot

    def _apply_world_transform_to_objects(objects, matrix_fn):
        roots = filter_root_selected_objects(objects)
        for obj in roots:
            m = matrix_fn(obj)
            obj.matrix_world = m @ obj.matrix_world
        return len(roots)

    def _collect_group_descendants(selected_objects):
        """Include children of selected parents when computing unified group bounds."""
        seen = set(selected_objects)
        queue = list(selected_objects)
        while queue:
            cur = queue.pop()
            for child in getattr(cur, "children", ()):
                if child not in seen:
                    seen.add(child)
                    queue.append(child)
        return list(seen)

    def _resolve_scale_vector(settings, height_m):
        if settings.use_xyz_scale:
            return (
                max(1e-4, float(settings.scale_xyz[0])),
                max(1e-4, float(settings.scale_xyz[1])),
                max(1e-4, float(settings.scale_xyz[2])),
            )
        f = max(1e-4, float(settings.uniform_scale))
        return (f, f, f)

    def _apply_scale_if_requested(context, objects, do_apply):
        if not do_apply or not objects:
            return
        prev_active = context.view_layer.objects.active
        prev_sel = list(context.selected_objects)
        try:
            bpy.ops.object.select_all(action="DESELECT")
            for obj in objects:
                if obj.type == "MESH" and obj.data and obj.data.users == 1:
                    obj.select_set(True)
            if context.selected_objects:
                context.view_layer.objects.active = context.selected_objects[0]
                bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        finally:
            bpy.ops.object.select_all(action="DESELECT")
            for obj in prev_sel:
                try:
                    obj.select_set(True)
                except Exception:
                    pass
            context.view_layer.objects.active = prev_active

    class AtlasZ0ScaleSettings(bpy.types.PropertyGroup):
        mode: EnumProperty(
            name="스케일 모드",
            description="개별 오브젝트 각각 Z=0 고정 또는 여러 오브젝트를 하나의 그룹(예: 집)으로 묶어 Z=0 고정",
            items=[
                ("INDIVIDUAL", "개별 오브젝트 (각각 Z=0)", "선택된 각 오브젝트마다 자신의 바닥(Z=0)을 기준으로 크기 조절"),
                ("GROUP", "통합 그룹 (한 덩어리 · Z=0)", "선택된 여러 오브젝트를 한 덩어리(집/구조물)로 묶어 상대 위치 그대로 Z=0 기준 크기 조절"),
            ],
            default="GROUP",
        )
        uniform_scale: FloatProperty(
            name="균일 배율",
            description="X/Y/Z 동일 배율",
            default=1.0,
            min=0.001,
            max=1000.0,
            precision=3,
        )
        use_xyz_scale: BoolProperty(
            name="X/Y/Z 개별 배율 사용",
            description="축별로 다른 배율 지정",
            default=False,
        )
        scale_xyz: FloatVectorProperty(
            name="XYZ 배율",
            description="X, Y, Z 축별 배율",
            default=(1.0, 1.0, 1.0),
            min=0.001,
            max=1000.0,
            size=3,
        )
        target_height_m: FloatProperty(
            name="목표 높이 (m)",
            description="선택 오브젝트 또는 통합 그룹의 Z 높이를 지정 미터로 맞춤",
            default=2.0,
            min=0.01,
            max=10000.0,
            precision=3,
        )
        height_uniform_xy: BoolProperty(
            name="높이 맞춤 시 가로·세로 비율 유지",
            description="목표 높이로 스케일할 때 X/Y도 동일 비율로 확대/축소",
            default=True,
        )
        snap_to_z0: BoolProperty(
            name="바닥 Z=0 고정 유지",
            description="스케일 후 가장 아래쪽 면이 월드 Z=0.0에 정확히 닿도록 정렬",
            default=True,
        )
        apply_scale: BoolProperty(
            name="Apply Scale 함께 실행",
            description="크기 조정 후 단일 사용자 메쉬의 Scale(1,1,1)까지 바로 적용",
            default=False,
        )

    class ATLAS_OT_z0_scale(bpy.types.Operator):
        bl_idname = "atlas.z0_scale"
        bl_label = "Z=0 바닥 고정 스케일 적용"
        bl_description = "선택한 오브젝트(개별 또는 통합 그룹)의 가장 아래쪽 면을 Z=0에 고정한 채 크기를 조절합니다"
        bl_options = {"REGISTER", "UNDO"}

        mode: EnumProperty(
            name="모드",
            items=[
                ("INDIVIDUAL", "개별 (각각 Z=0)", ""),
                ("GROUP", "통합 그룹 (한 덩어리 · Z=0)", ""),
            ],
            default="GROUP",
        )
        scale_x: FloatProperty(name="Scale X", default=1.0, min=0.001, max=1000.0)
        scale_y: FloatProperty(name="Scale Y", default=1.0, min=0.001, max=1000.0)
        scale_z: FloatProperty(name="Scale Z", default=1.0, min=0.001, max=1000.0)
        snap_to_z0: BoolProperty(name="바닥 Z=0 고정", default=True)
        apply_scale: BoolProperty(name="Apply Scale", default=False)

        @classmethod
        def poll(cls, context):
            return context.mode == "OBJECT" and len(context.selected_objects) > 0

        def execute(self, context):
            selected = list(context.selected_objects)
            if not selected:
                self.report({"WARNING"}, "선택된 오브젝트가 없습니다.")
                return {"CANCELLED"}

            scale_vec = (self.scale_x, self.scale_y, self.scale_z)
            if self.mode == "GROUP":
                group_objs = _collect_group_descendants(selected)
                mn, mx = _group_world_bounds(group_objs)
                anchor = compute_bottom_center_anchor(mn, mx)
                mat = _floor_scale_matrix(anchor, scale_vec, snap_to_z0=self.snap_to_z0)
                count = _apply_world_transform_to_objects(selected, lambda _o: mat)
                _apply_scale_if_requested(context, selected, self.apply_scale)
                context.view_layer.update()
                mn2, mx2 = _group_world_bounds(group_objs)
                self.report(
                    {"INFO"},
                    f"[통합 그룹] {len(selected)}개 오브젝트(루트 {count}) 스케일 완료 · 바닥 minZ={mn2[2]:.4f}m, 높이={mx2[2]-mn2[2]:.3f}m",
                )
            else:
                roots = filter_root_selected_objects(selected)
                for obj in roots:
                    descendants = _collect_group_descendants([obj])
                    mn, mx = _group_world_bounds(descendants)
                    anchor = compute_bottom_center_anchor(mn, mx)
                    mat = _floor_scale_matrix(anchor, scale_vec, snap_to_z0=self.snap_to_z0)
                    obj.matrix_world = mat @ obj.matrix_world
                _apply_scale_if_requested(context, selected, self.apply_scale)
                context.view_layer.update()
                self.report(
                    {"INFO"},
                    f"[개별 Z=0] {len(roots)}개 오브젝트 각각 바닥 Z=0 기준 스케일 완료",
                )
            return {"FINISHED"}

    class ATLAS_OT_z0_scale_from_panel(bpy.types.Operator):
        bl_idname = "atlas.z0_scale_panel"
        bl_label = "현재 설정으로 Z=0 스케일 적용"
        bl_options = {"REGISTER", "UNDO"}

        factor_override: FloatProperty(default=-1.0)
        mode_override: EnumProperty(
            items=[
                ("PANEL", "패널 설정", ""),
                ("INDIVIDUAL", "개별", ""),
                ("GROUP", "통합 그룹", ""),
            ],
            default="PANEL",
        )

        @classmethod
        def poll(cls, context):
            return context.mode == "OBJECT" and len(context.selected_objects) > 0

        def execute(self, context):
            settings = context.scene.atlas_z0_scale
            mode = settings.mode if self.mode_override == "PANEL" else self.mode_override
            if self.factor_override > 0.0:
                sx = sy = sz = float(self.factor_override)
            else:
                sx, sy, sz = _resolve_scale_vector(settings, 1.0)
            return bpy.ops.atlas.z0_scale(
                mode=mode,
                scale_x=sx,
                scale_y=sy,
                scale_z=sz,
                snap_to_z0=settings.snap_to_z0,
                apply_scale=settings.apply_scale,
            )

    class ATLAS_OT_z0_fit_height(bpy.types.Operator):
        bl_idname = "atlas.z0_fit_height"
        bl_label = "목표 높이(m)로 Z=0 스케일"
        bl_description = "선택 오브젝트 또는 통합 그룹의 Z 높이를 목표 미터로 맞추면서 바닥은 Z=0에 고정합니다"
        bl_options = {"REGISTER", "UNDO"}

        @classmethod
        def poll(cls, context):
            return context.mode == "OBJECT" and len(context.selected_objects) > 0

        def execute(self, context):
            settings = context.scene.atlas_z0_scale
            selected = list(context.selected_objects)
            if settings.mode == "GROUP":
                group_objs = _collect_group_descendants(selected)
                mn, mx = _group_world_bounds(group_objs)
                cur_h = mx[2] - mn[2]
                if cur_h <= 1e-8:
                    self.report({"WARNING"}, "선택 그룹의 높이가 0에 가까워 계산할 수 없습니다.")
                    return {"CANCELLED"}
                sx, sy, sz = compute_scale_for_target_height(
                    cur_h, settings.target_height_m, uniform_xy=settings.height_uniform_xy
                )
                return bpy.ops.atlas.z0_scale(
                    mode="GROUP",
                    scale_x=sx,
                    scale_y=sy,
                    scale_z=sz,
                    snap_to_z0=settings.snap_to_z0,
                    apply_scale=settings.apply_scale,
                )

            roots = filter_root_selected_objects(selected)
            scaled = 0
            for obj in roots:
                descendants = _collect_group_descendants([obj])
                mn, mx = _group_world_bounds(descendants)
                cur_h = mx[2] - mn[2]
                if cur_h <= 1e-8:
                    continue
                sx, sy, sz = compute_scale_for_target_height(
                    cur_h, settings.target_height_m, uniform_xy=settings.height_uniform_xy
                )
                anchor = compute_bottom_center_anchor(mn, mx)
                mat = _floor_scale_matrix(anchor, (sx, sy, sz), snap_to_z0=settings.snap_to_z0)
                obj.matrix_world = mat @ obj.matrix_world
                scaled += 1
            _apply_scale_if_requested(context, selected, settings.apply_scale)
            context.view_layer.update()
            self.report({"INFO"}, f"{scaled}개 오브젝트 높이를 {settings.target_height_m:.2f}m(Z=0 고정)로 맞췄습니다.")
            return {"FINISHED"}

    class ATLAS_OT_z0_snap_floor(bpy.types.Operator):
        bl_idname = "atlas.z0_snap_floor"
        bl_label = "바닥 Z=0에 바로 붙이기"
        bl_description = "크기 변경 없이 선택 오브젝트(개별 또는 통합 그룹 전체)의 최저점을 Z=0으로 내립니다"
        bl_options = {"REGISTER", "UNDO"}

        mode: EnumProperty(
            items=[
                ("PANEL", "패널 설정", ""),
                ("INDIVIDUAL", "개별", ""),
                ("GROUP", "통합 그룹", ""),
            ],
            default="PANEL",
        )

        @classmethod
        def poll(cls, context):
            return context.mode == "OBJECT" and len(context.selected_objects) > 0

        def execute(self, context):
            settings = context.scene.atlas_z0_scale
            mode = settings.mode if self.mode == "PANEL" else self.mode
            return bpy.ops.atlas.z0_scale(
                mode=mode,
                scale_x=1.0,
                scale_y=1.0,
                scale_z=1.0,
                snap_to_z0=True,
                apply_scale=False,
            )

    class VIEW3D_PT_atlas_z0_scale(bpy.types.Panel):
        bl_label = "Z=0 바닥 고정 스케일"
        bl_idname = "VIEW3D_PT_atlas_z0_scale"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Atlas Z=0"

        def draw(self, context):
            layout = self.layout
            settings = context.scene.atlas_z0_scale
            selected = list(context.selected_objects)

            box_info = layout.box()
            if not selected:
                box_info.label(text="오브젝트를 1개 이상 선택하세요.", icon="INFO")
            else:
                group_objs = _collect_group_descendants(selected)
                mn, mx = _group_world_bounds(group_objs)
                box_info.label(text=f"선택 {len(selected)}개 · 최저 Z: {mn[2]:.3f}m", icon="OBJECT_DATA")
                box_info.label(text=f"전체 크기: {mx[0]-mn[0]:.2f} × {mx[1]-mn[1]:.2f} × {mx[2]-mn[2]:.2f}m")

            col = layout.column(align=True)
            col.label(text="기준 모드:")
            col.prop(settings, "mode", text="")

            layout.separator(factor=0.4)
            box_scale = layout.box()
            box_scale.label(text="배율 조절 (바닥 Z=0 고정)", icon="FULLSCREEN_ENTER")
            row_presets = box_scale.row(align=True)
            for label, val in (("0.5x", 0.5), ("0.75x", 0.75), ("1.25x", 1.25), ("1.5x", 1.5), ("2x", 2.0)):
                op = row_presets.operator("atlas.z0_scale_panel", text=label)
                op.factor_override = val
                op.mode_override = "PANEL"

            box_scale.prop(settings, "use_xyz_scale")
            if settings.use_xyz_scale:
                box_scale.prop(settings, "scale_xyz", text="")
            else:
                box_scale.prop(settings, "uniform_scale")
            op_apply = box_scale.operator("atlas.z0_scale_panel", text="배율 적용 (Z=0 유지)", icon="CHECKMARK")
            op_apply.factor_override = -1.0
            op_apply.mode_override = "PANEL"

            box_h = layout.box()
            box_h.label(text="목표 높이(m) 기준 맞추기", icon="ARROW_LEFTRIGHT")
            box_h.prop(settings, "target_height_m")
            box_h.prop(settings, "height_uniform_xy")
            box_h.operator("atlas.z0_fit_height", text="목표 높이로 Z=0 스케일", icon="DRIVER_DISTANCE")

            box_opt = layout.box()
            box_opt.prop(settings, "snap_to_z0")
            box_opt.prop(settings, "apply_scale")
            op_snap = box_opt.operator("atlas.z0_snap_floor", text="지금 바닥 Z=0으로 정렬", icon="ANCHOR_BOTTOM")
            op_snap.mode = "PANEL"

    class VIEW3D_MT_atlas_z0_quick_menu(bpy.types.Menu):
        bl_label = "Atlas Z=0 바닥 고정 스케일"
        bl_idname = "VIEW3D_MT_atlas_z0_quick_menu"

        def draw(self, context):
            layout = self.layout
            for label, mode, factor in (
                ("통합 그룹 1.5배 (Z=0 유지)", "GROUP", 1.5),
                ("통합 그룹 0.75배 (Z=0 유지)", "GROUP", 0.75),
                ("개별 오브젝트 1.5배 (각각 Z=0)", "INDIVIDUAL", 1.5),
                ("개별 오브젝트 0.75배 (각각 Z=0)", "INDIVIDUAL", 0.75),
            ):
                op = layout.operator("atlas.z0_scale_panel", text=label)
                op.factor_override = factor
                op.mode_override = mode
            layout.separator()
            op_g = layout.operator("atlas.z0_snap_floor", text="통합 그룹 바닥 Z=0 붙이기")
            op_g.mode = "GROUP"
            op_i = layout.operator("atlas.z0_snap_floor", text="개별 오브젝트 각각 Z=0 붙이기")
            op_i.mode = "INDIVIDUAL"

    _CLASSES = (
        AtlasZ0ScaleSettings,
        ATLAS_OT_z0_scale,
        ATLAS_OT_z0_scale_from_panel,
        ATLAS_OT_z0_fit_height,
        ATLAS_OT_z0_snap_floor,
        VIEW3D_PT_atlas_z0_scale,
        VIEW3D_MT_atlas_z0_quick_menu,
    )
    _ADDON_KEYMAPS = []

    def register():
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
        bpy.types.Scene.atlas_z0_scale = bpy.props.PointerProperty(type=AtlasZ0ScaleSettings)

        wm = bpy.context.window_manager
        kc = wm.keyconfigs.addon if wm else None
        if kc:
            km = kc.keymaps.new(name="Object Mode", space_type="EMPTY")
            kmi = km.keymap_items.new("wm.call_menu", "Z", "PRESS", ctrl=True, alt=True, shift=True)
            kmi.properties.name = VIEW3D_MT_atlas_z0_quick_menu.bl_idname
            _ADDON_KEYMAPS.append((km, kmi))

    def unregister():
        for km, kmi in _ADDON_KEYMAPS:
            try:
                km.keymap_items.remove(kmi)
            except Exception:
                pass
        _ADDON_KEYMAPS.clear()
        if hasattr(bpy.types.Scene, "atlas_z0_scale"):
            del bpy.types.Scene.atlas_z0_scale
        for cls in reversed(_CLASSES):
            bpy.utils.unregister_class(cls)
