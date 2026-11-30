bl_info = {
    "name": "Substance Painter Mode (All-in-One)",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "3D View Header & N-Panel > Seam & Painter (Ctrl+Alt+Shift+P)",
    "description": "One-click Substance Painter Mode: activates Ucupaint layers, smart Edge Wear / AO Dirt masks, PBR channels, and Texture Paint workspace",
    "category": "Paint",
}

import os
import shutil
import subprocess
import tempfile
import bpy
import bmesh
import addon_utils
from bpy.props import BoolProperty, EnumProperty

_addon_keymaps = []

PAINTER_OPEN_SOURCE_ADDONS = (
    "ucupaint",
    "auto_uv_texture_preview",
    "substance_painter_export",
    "uv_seam_autobake",
    "Principled-Baker-master",
    "Principled-Baker",
)


def _enable_installed_painter_addons():
    enabled = []
    for mod_name in PAINTER_OPEN_SOURCE_ADDONS:
        try:
            loaded_default, loaded_state = addon_utils.check(mod_name)
            if not loaded_state:
                addon_utils.enable(mod_name, default_set=True, persistent=True)
            enabled.append(mod_name)
        except Exception:
            pass
    return enabled


def _ensure_material(obj):
    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.new(name=f"{obj.name}_PainterMat")
        mat.use_nodes = True
        obj.data.materials.append(mat)
        obj.active_material = mat
    if not mat.use_nodes:
        mat.use_nodes = True
    return mat


def _ensure_ucupaint_on_material(mat):
    if not mat or not mat.use_nodes or not mat.node_tree:
        return False
    # Check if yPaint node already exists
    for n in mat.node_tree.nodes:
        if "yp" in n.bl_idname.lower() or "ypaint" in n.name.lower():
            return True
    if hasattr(bpy.ops, "wm") and hasattr(bpy.ops.wm, "y_quick_ypaint_node_setup"):
        try:
            bpy.ops.wm.y_quick_ypaint_node_setup()
            return True
        except Exception:
            pass
    return False


def _create_smart_mask_nodes(mat, mask_type: str):
    """Build procedural Substance-style Edge Wear or AO Dirt mask in Shader Node Tree."""
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")

    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.label = f"SmartMask_{mask_type}"
    mix.location = (bsdf.location.x - 240, bsdf.location.y + 180)

    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (mix.location.x - 260, mix.location.y + 100)

    if mask_type == "EDGE_WEAR":
        geom = nodes.new("ShaderNodeNewGeometry")
        geom.location = (ramp.location.x - 220, ramp.location.y)
        ramp.color_ramp.elements[0].position = 0.51
        ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.58
        ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        links.new(geom.outputs["Pointiness"], ramp.inputs["Fac"])
        mix.inputs[6].default_value = (0.18, 0.22, 0.26, 1.0)  # Base
        mix.inputs[7].default_value = (0.78, 0.80, 0.84, 1.0)  # Edge metal wear
    elif mask_type == "AO_DIRT":
        ao = nodes.new("ShaderNodeAmbientOcclusion")
        ao.samples = 8
        ao.inputs["Distance"].default_value = 0.35
        ao.location = (ramp.location.x - 220, ramp.location.y)
        ramp.color_ramp.elements[0].position = 0.25
        ramp.color_ramp.elements[0].color = (1.0, 1.0, 1.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.78
        ramp.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)
        links.new(ao.outputs["AO"], ramp.inputs["Fac"])
        mix.inputs[6].default_value = (0.48, 0.45, 0.42, 1.0)  # Clean
        mix.inputs[7].default_value = (0.12, 0.09, 0.07, 1.0)  # Crevice dirt
    else:  # RUST_GRUNGE
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 12.0
        noise.inputs["Detail"].default_value = 6.0
        noise.location = (ramp.location.x - 220, ramp.location.y)
        ramp.color_ramp.elements[0].position = 0.42
        ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.65
        ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        mix.inputs[6].default_value = (0.28, 0.30, 0.33, 1.0)
        mix.inputs[7].default_value = (0.45, 0.19, 0.08, 1.0)

    links.new(ramp.outputs["Color"], mix.inputs[0])
    links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    return mix


def _find_rust_atlas_exe():
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "UEAssetAtlas", "App", "ue_asset_atlas.exe"),
        r"C:\Users\delig\Desktop\app dev\ue-asset-atlas\ue_asset_atlas.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return shutil.which("ue_asset_atlas")


def _ensure_smart_uv_mask_nodes(mat, mask_img):
    """Connect mask_img as Factor of a Substance-style SmartLayerMask Mix node on Base Color."""
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")

    tex = next((n for n in nodes if n.type == "TEX_IMAGE" and n.label == "SmartUVMaskTex"), None)
    if tex is None:
        tex = nodes.new("ShaderNodeTexImage")
        tex.label = "SmartUVMaskTex"
        tex.location = (bsdf.location.x - 500, bsdf.location.y + 320)
    tex.image = mask_img
    if hasattr(mask_img, "colorspace_settings"):
        mask_img.colorspace_settings.name = "Non-Color"

    mix = next((n for n in nodes if n.type == "MIX" and n.label == "SmartLayerMaskMix"), None)
    if mix is None:
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.label = "SmartLayerMaskMix"
        mix.location = (bsdf.location.x - 240, bsdf.location.y + 220)
        # Preserve existing Base Color link as slot A (unmasked base)
        if bsdf.inputs["Base Color"].is_linked:
            prev_sock = bsdf.inputs["Base Color"].links[0].from_socket
            links.new(prev_sock, mix.inputs[6])
        else:
            mix.inputs[6].default_value = (0.22, 0.22, 0.24, 1.0)
        mix.inputs[7].default_value = (0.85, 0.45, 0.18, 1.0)  # Masked active layer tint
        links.new(mix.outputs[2], bsdf.inputs["Base Color"])

    links.new(tex.outputs["Color"], mix.inputs[0])
    return tex, mix


class PAINT_OT_smart_uv_mask_from_selection(bpy.types.Operator):
    """Create/update a Smart Layer UV Mask from selected faces/UV islands using the Rust engine"""

    bl_idname = "paint.smart_uv_mask_from_selection"
    bl_label = "Smart UV Mask from Faces"
    bl_description = "붓으로 칠하지 않고 분리된 면(Face)이나 UV 아일랜드를 선택해 Rust 고속 엔진으로 Smart Layer Mask를 생성/갱신합니다"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(
        name="Mask Action",
        items=[
            ("REPLACE_WHITE", "Black Mask (선택 면만 열기)", "검정 마스크 바탕에 선택한 면만 흰색으로 엽니다"),
            ("ADD_WHITE", "선택 면 추가 (+)", "기존 마스크에 선택한 면을 추가로 엽니다"),
            ("SUB_BLACK", "선택 면 빼기 (-)", "기존 마스크에서 선택한 면을 다시 가립니다"),
        ],
        default="REPLACE_WHITE",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        import numpy as np

        rust_exe = _find_rust_atlas_exe()
        if not rust_exe:
            self.report({"ERROR"}, "ue_asset_atlas.exe (Rust UV Mask 엔진)를 찾을 수 없습니다.")
            return {"CANCELLED"}

        obj = context.active_object
        was_edit = obj.mode == "EDIT"
        if was_edit:
            bm = bmesh.from_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)

        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None:
            if not was_edit:
                bm.free()
            self.report({"WARNING"}, "먼저 오브젝트의 UV를 생성(Unwrap)해 주세요.")
            return {"CANCELLED"}

        sel_faces = [f for f in bm.faces if not f.hide and f.select]
        if not sel_faces:
            if not was_edit:
                bm.free()
            self.report({"WARNING"}, "Edit Mode(또는 면 마스크)에서 마스킹할 면을 1개 이상 선택하세요.")
            return {"CANCELLED"}

        tris_lines = []
        for f in sel_faces:
            loops = f.loops
            if len(loops) < 3:
                continue
            u0 = loops[0][uv_layer].uv
            p0x, p0y = u0.x % 1.0, u0.y % 1.0
            for i in range(1, len(loops) - 1):
                u1 = loops[i][uv_layer].uv
                u2 = loops[i + 1][uv_layer].uv
                tris_lines.append(
                    f"tri={p0x:.6f},{p0y:.6f},{u1.x % 1.0:.6f},{u1.y % 1.0:.6f},{u2.x % 1.0:.6f},{u2.y % 1.0:.6f}"
                )

        if not was_edit:
            bm.free()

        mask_name = f"{obj.name}_SmartUVMask"
        w, h = 1024, 1024
        mask_img = bpy.data.images.get(mask_name)
        if mask_img is None:
            mask_img = bpy.data.images.new(mask_name, width=w, height=h, alpha=True)
            mask_img.generated_color = (0.0, 0.0, 0.0, 1.0)
        else:
            w, h = mask_img.size[0], mask_img.size[1]

        tmp_dir = tempfile.gettempdir()
        job_file = os.path.join(tmp_dir, "ue_atlas_uvmask_job.txt")
        in_raw = os.path.join(tmp_dir, "ue_atlas_uvmask_in.rgba")
        out_raw = os.path.join(tmp_dir, "ue_atlas_uvmask_out.rgba")

        if self.action in ("ADD_WHITE", "SUB_BLACK"):
            cur_arr = np.empty(w * h * 4, dtype=np.float32)
            mask_img.pixels.foreach_get(cur_arr)
            cur_arr.tofile(in_raw)

        header = [
            f"width={w}",
            f"height={h}",
            f"mode={self.action}",
            f"out={out_raw}",
            f"in={in_raw}",
            "pad=2",
        ]
        with open(job_file, "w", encoding="utf-8") as fp:
            fp.write("\n".join(header + tris_lines))

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run([rust_exe, "--bake-uv-mask", job_file], capture_output=True, text=True, creationflags=flags)
        if proc.returncode != 0 or not os.path.isfile(out_raw):
            self.report({"ERROR"}, f"Rust UV Mask 베이킹 실패: {proc.stderr.strip()}")
            return {"CANCELLED"}

        out_arr = np.fromfile(out_raw, dtype=np.float32)
        if out_arr.size == w * h * 4:
            mask_img.pixels.foreach_set(out_arr)
            mask_img.update()
            try:
                mask_img.pack()
            except Exception:
                pass

        for p in (job_file, in_raw, out_raw):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass

        mat = _ensure_material(obj)
        _ensure_smart_uv_mask_nodes(mat, mask_img)
        if hasattr(context.scene.tool_settings, "image_paint"):
            context.scene.tool_settings.image_paint.canvas = mask_img
        if hasattr(obj.data, "use_paint_mask"):
            obj.data.use_paint_mask = True

        if context.screen:
            for area in context.screen.areas:
                if area.type in ("VIEW_3D", "IMAGE_EDITOR"):
                    area.tag_redraw()

        self.report(
            {"INFO"},
            f"Rust UV Mask ({self.action}) 완료: 선택된 {len(sel_faces)}개 면 ({len(tris_lines)} tris) 적용됨!",
        )
        return {"FINISHED"}


def _split_area(context, area, direction: str, factor: float):
    """Split an area and return the newly created area."""
    screen = context.window.screen
    before = set(screen.areas)
    with context.temp_override(window=context.window, area=area):
        bpy.ops.screen.area_split(direction=direction, factor=factor)
    after = set(screen.areas)
    diff = list(after - before)
    return diff[0] if diff else None


def _setup_substance_workspace(context):
    """Create or switch to the exact 6-pane Substance 3D Painter workspace layout."""
    sp_ws_name = "Substance Painter"
    cur_ws = context.window.workspace
    if cur_ws and cur_ws.name != sp_ws_name:
        context.scene["substance_prev_workspace"] = cur_ws.name

    existing = bpy.data.workspaces.get(sp_ws_name)
    if existing is not None:
        context.window.workspace = existing
        screen = context.window.screen
        for a in screen.areas:
            if a.type == "VIEW_3D":
                for sp in a.spaces:
                    if sp.type == "VIEW_3D":
                        sp.shading.type = "MATERIAL"
            a.tag_redraw()
        return

    if bpy.app.background:
        return

    try:
        bpy.ops.workspace.duplicate()
        new_ws = context.window.workspace
        new_ws.name = sp_ws_name
    except Exception:
        return

    screen = context.window.screen
    # Collapse existing areas down to 1 clean canvas
    guard = 0
    while len(screen.areas) > 1 and guard < 20:
        guard += 1
        target = min(screen.areas, key=lambda a: a.width * a.height)
        try:
            with context.temp_override(window=context.window, area=target):
                bpy.ops.screen.area_close()
        except Exception:
            break

    if not screen.areas:
        return

    root = screen.areas[0]
    root.ui_type = "VIEW_3D"

    # 1) Split Left Column (18%) vs Main+Right (82%)
    right_part = _split_area(context, root, "VERTICAL", 0.18)
    left_top = root
    if right_part is None:
        return

    # 2) Split Left Column into Brush Properties (top) & Asset Browser (bottom)
    left_bottom = _split_area(context, left_top, "HORIZONTAL", 0.48)
    try:
        left_top.ui_type = "PROPERTIES"
        for sp in left_top.spaces:
            if sp.type == "PROPERTIES":
                sp.context = "TOOL"
    except Exception:
        pass
    if left_bottom is not None:
        try:
            left_bottom.ui_type = "ASSETS"
        except Exception:
            pass

    # 3) Split Main+Right into Center (76%) vs Right Column (24%)
    right_col = _split_area(context, right_part, "VERTICAL", 0.76)
    center_left = right_part

    # 4) Split Center into 3D View (left 52%) + 2D UV/Paint View (right 48%)
    center_right = _split_area(context, center_left, "VERTICAL", 0.52)
    try:
        center_left.ui_type = "VIEW_3D"
        for sp in center_left.spaces:
            if sp.type == "VIEW_3D":
                sp.shading.type = "MATERIAL"
                sp.show_region_ui = False
                sp.show_region_toolbar = True
    except Exception:
        pass
    if center_right is not None:
        try:
            center_right.ui_type = "IMAGE_EDITOR"
            for sp in center_right.spaces:
                if sp.type == "IMAGE_EDITOR":
                    sp.mode = "PAINT"
                    sp.show_region_ui = False
        except Exception:
            pass

    # 5) Split Right Column into Texture Set List / Material (top 38%) + Layer Stack (bottom 62%)
    if right_col is not None:
        right_bottom = _split_area(context, right_col, "HORIZONTAL", 0.62)
        try:
            right_col.ui_type = "PROPERTIES"
            for sp in right_col.spaces:
                if sp.type == "PROPERTIES":
                    sp.context = "MATERIAL"
        except Exception:
            pass
        if right_bottom is not None:
            try:
                right_bottom.ui_type = "ShaderNodeTree"
                for sp in right_bottom.spaces:
                    if sp.type == "NODE_EDITOR":
                        sp.show_region_ui = True
            except Exception:
                pass

    for a in screen.areas:
        a.tag_redraw()


class PAINT_OT_swap_mask_color(bpy.types.Operator):
    """Swap Brush between White (1,1,1) and Black (0,0,0) like Substance Painter X key"""

    bl_idname = "paint.swap_mask_color"
    bl_label = "Swap White/Black (X)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        brush = getattr(getattr(context.scene.tool_settings, "image_paint", None), "brush", None)
        if brush is not None and hasattr(brush, "color"):
            c = brush.color
            lum = (c[0] + c[1] + c[2]) / 3.0
            brush.color = (0.0, 0.0, 0.0) if lum > 0.5 else (1.0, 1.0, 1.0)
        return {"FINISHED"}


class PAINT_OT_toggle_eraser_brush(bpy.types.Operator):
    """Toggle Brush Blend between MIX and ERASE_ALPHA like Substance Painter E key"""

    bl_idname = "paint.toggle_eraser_brush"
    bl_label = "Toggle Eraser (E)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        brush = getattr(getattr(context.scene.tool_settings, "image_paint", None), "brush", None)
        if brush is not None and hasattr(brush, "blend"):
            brush.blend = "MIX" if brush.blend == "ERASE_ALPHA" else "ERASE_ALPHA"
            self.report({"INFO"}, f"브러시 모드: {brush.blend}")
        return {"FINISHED"}


class PAINT_OT_enter_substance_mode(bpy.types.Operator):
    """Enter Substance Painter Mode: enable all Painter addons, Ucupaint layers, Material Preview & Texture Paint"""

    bl_idname = "paint.enter_substance_mode"
    bl_label = "섭페 모드 들어가기 / 토글"
    bl_description = "블렌더에서 섭페(Substance Painter) 모드로 진입해 레이어·스마트 마스크·브러시·Material 뷰를 한 번에 활성화합니다"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        entering = not getattr(scene, "substance_painter_mode", False)
        scene.substance_painter_mode = entering

        if not entering:
            prev_ws_name = scene.get("substance_prev_workspace", "")
            if prev_ws_name and prev_ws_name in bpy.data.workspaces:
                try:
                    context.window.workspace = bpy.data.workspaces[prev_ws_name]
                except Exception:
                    pass
            obj = getattr(context, "active_object", None)
            if obj is not None and obj.mode != "OBJECT":
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except Exception:
                    pass
            self.report({"INFO"}, "섭페 모드를 종료했습니다.")
            return {"FINISHED"}

        enabled_addons = _enable_installed_painter_addons()
        _setup_substance_workspace(context)

        obj = getattr(context, "active_object", None)
        if obj is not None and obj.type == "MESH":
            mat = _ensure_material(obj)
            if not obj.data.uv_layers:
                try:
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.select_all(action="SELECT")
                    bpy.ops.uv.smart_project(angle_limit=1.15192)
                except Exception:
                    pass
            _ensure_ucupaint_on_material(mat)
            if hasattr(obj.data, "use_paint_mask"):
                obj.data.use_paint_mask = True
            try:
                bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
            except Exception:
                pass

        self.report(
            {"INFO"},
            f"섭페 모드 활성화 완료! (활성 애드온 {len(enabled_addons)}개, Alt+L: 레이어창, Alt+Backspace: 선택 면 채우기)",
        )
        return {"FINISHED"}


class PAINT_OT_apply_smart_mask(bpy.types.Operator):
    """Apply Substance Painter-style Smart Mask (Edge Wear / AO Dirt / Rust Grunge)"""

    bl_idname = "paint.apply_smart_mask"
    bl_label = "Apply Smart Mask"
    bl_options = {"REGISTER", "UNDO"}

    mask_type: EnumProperty(
        name="Mask Type",
        items=[
            ("EDGE_WEAR", "Edge Wear (곡률 엣지 마모)", "Pointiness 기반 금속/엣지 마모 스마트 마스크"),
            ("AO_DIRT", "AO / Crevice Dirt (틈새 먼지)", "Ambient Occlusion 기반 틈새 먼지/음영 마스크"),
            ("RUST_GRUNGE", "Rust / Grunge Noise (녹/얼룩)", "Procedural Noise 기반 녹·얼룩 마스크"),
        ],
        default="EDGE_WEAR",
    )

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = context.active_object
        mat = _ensure_material(obj)
        _create_smart_mask_nodes(mat, self.mask_type)
        self.report({"INFO"}, f"스마트 마스크 '{self.mask_type}' 노드를 적용했습니다.")
        return {"FINISHED"}


class VIEW3D_PT_substance_painter_mode(bpy.types.Panel):
    bl_label = "Substance Mode (All-in-One)"
    bl_idname = "VIEW3D_PT_substance_painter_mode"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        is_on = getattr(scene, "substance_painter_mode", False)

        r0 = layout.row()
        r0.scale_y = 1.4
        r0.operator(
            PAINT_OT_enter_substance_mode.bl_idname,
            text="🎨 섭페 모드 ON (종료하기)" if is_on else "🎨 섭페 모드 들어가기",
            icon="BRUSH_DATA",
            depress=is_on,
        )

        box = layout.box()
        box.label(text="레이어 · 마스킹 (Alt+L / Alt+BS)", icon="RENDERLAYERS")
        r1 = box.row(align=True)
        if hasattr(bpy.ops.paint, "open_painter_layers_window"):
            r1.operator("paint.open_painter_layers_window", text="레이어 창", icon="RENDERLAYERS")
        if hasattr(bpy.ops.paint, "fill_selected_faces_mask"):
            r1.operator("paint.fill_selected_faces_mask", text="면 채우기", icon="FACESEL")

        box2 = layout.box()
        box2.label(text="Smart Layer UV Mask (Rust · 면 선택)", icon="UV_FACESEL")
        col_m = box2.column(align=True)
        m1 = col_m.operator(PAINT_OT_smart_uv_mask_from_selection.bl_idname, text="Black Mask (선택 면만 열기)", icon="MOD_MASK")
        m1.action = "REPLACE_WHITE"
        r_m = col_m.row(align=True)
        m2 = r_m.operator(PAINT_OT_smart_uv_mask_from_selection.bl_idname, text="+ 면 추가")
        m2.action = "ADD_WHITE"
        m3 = r_m.operator(PAINT_OT_smart_uv_mask_from_selection.bl_idname, text="- 면 빼기")
        m3.action = "SUB_BLACK"

        box3 = layout.box()
        box3.label(text="스마트 마스크 · 제너레이터", icon="MOD_MASK")
        col = box3.column(align=True)
        op1 = col.operator(PAINT_OT_apply_smart_mask.bl_idname, text="Edge Wear (엣지 마모)", icon="EDGESEL")
        op1.mask_type = "EDGE_WEAR"
        op2 = col.operator(PAINT_OT_apply_smart_mask.bl_idname, text="AO / Crevice Dirt (틈새 먼지)", icon="SHADING_RENDERED")
        op2.mask_type = "AO_DIRT"
        op3 = col.operator(PAINT_OT_apply_smart_mask.bl_idname, text="Rust / Grunge (녹/얼룩)", icon="TEXTURE")
        op3.mask_type = "RUST_GRUNGE"

        if hasattr(scene, "auto_uv_channel_mode"):
            box4 = layout.box()
            box4.label(text="PBR 채널 프리뷰", icon="NODE_MATERIAL")
            box4.prop(scene, "auto_uv_channel_mode", text="채널")

        box5 = layout.box()
        box5.label(text="Mesh Maps 베이킹 (섭페 스타일)", icon="RENDER_STILL")
        r_b = box5.row()
        r_b.scale_y = 1.25
        r_b.operator("paint.substance_bake_window", text="🔥 Bake Mesh Maps 창 열기", icon="RENDER_STILL")


class SubstanceBakeSettings(bpy.types.PropertyGroup):
    bake_normal: BoolProperty(name="Normal", default=True)
    bake_ws_normal: BoolProperty(name="World Space Normal", default=False)
    bake_id: BoolProperty(name="ID", default=False)
    bake_ao: BoolProperty(name="Ambient Occlusion", default=True)
    bake_curvature: BoolProperty(name="Curvature", default=True)
    bake_position: BoolProperty(name="Position", default=False)
    bake_thickness: BoolProperty(name="Thickness", default=False)

    output_size: EnumProperty(
        name="Output Size",
        items=[("512", "512", ""), ("1024", "1024", ""), ("2048", "2048", ""), ("4096", "4096", "")],
        default="1024",
    )
    samples: bpy.props.IntProperty(name="Samples", default=8, min=1, max=64)
    dilation: bpy.props.IntProperty(name="Dilation (px)", default=4, min=0, max=32)
    high_poly_obj: bpy.props.PointerProperty(name="High Poly Mesh", type=bpy.types.Object)
    ray_distance: bpy.props.FloatProperty(name="Max Ray Distance", default=0.1, min=0.001, max=5.0)
    live_preview: BoolProperty(name="구워지는 즉시 뷰포트 반영", default=True)
    progress_text: bpy.props.StringProperty(name="Status", default="대기 중")
    is_baking: BoolProperty(name="Is Baking", default=False)


def _bake_single_mesh_map(context, obj, map_type: str, cfg):
    """Bake one Substance-style Mesh Map (NORMAL / AO / CURVATURE / POSITION / THICKNESS / WS_NORMAL) and attach live."""
    scene = context.scene
    size = int(cfg.output_size)
    img_name = f"{obj.name}_Bake_{map_type}"
    img = bpy.data.images.get(img_name)
    if img is None or img.size[0] != size or img.size[1] != size:
        if img is not None:
            bpy.data.images.remove(img)
        img = bpy.data.images.new(img_name, width=size, height=size, alpha=False)
    if hasattr(img, "colorspace_settings"):
        img.colorspace_settings.name = "Non-Color"

    mat = _ensure_material(obj)
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links

    # Save current render engine & samples
    prev_engine = scene.render.engine
    prev_samples = scene.cycles.samples if hasattr(scene, "cycles") else 16
    prev_margin = scene.render.bake.margin
    prev_sel_to_act = scene.render.bake.use_selected_to_active
    prev_ray = scene.render.bake.cage_extrusion
    prev_mode = obj.mode

    if prev_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    scene.render.engine = "CYCLES"
    if hasattr(scene, "cycles"):
        scene.cycles.samples = cfg.samples
        try:
            scene.cycles.use_denoising = False
        except Exception:
            pass
    scene.render.bake.margin = cfg.dilation

    use_hi = cfg.high_poly_obj is not None and cfg.high_poly_obj != obj and cfg.high_poly_obj.type == "MESH"
    scene.render.bake.use_selected_to_active = use_hi
    if use_hi:
        scene.render.bake.cage_extrusion = cfg.ray_distance

    # Create or reuse target image node (selected & active for Cycles bake)
    tex_node = next((n for n in nodes if n.type == "TEX_IMAGE" and n.label == f"BakeMap_{map_type}"), None)
    if tex_node is None:
        tex_node = nodes.new("ShaderNodeTexImage")
        tex_node.label = f"BakeMap_{map_type}"
        tex_node.location = (-680, -120)
    tex_node.image = img
    for n in nodes:
        n.select = False
    tex_node.select = True
    nodes.active = tex_node

    # Temporary emit setup for Curvature / Position / Thickness / WS_Normal
    temp_nodes = []
    orig_surface_link = None
    out_node = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out_node is None:
        out_node = nodes.new("ShaderNodeOutputMaterial")

    try:
        if map_type in ("CURVATURE", "POSITION", "THICKNESS", "WS_NORMAL", "ID"):
            if out_node.inputs["Surface"].is_linked:
                orig_surface_link = out_node.inputs["Surface"].links[0].from_socket
            emit = nodes.new("ShaderNodeEmission")
            temp_nodes.append(emit)

            if map_type == "ID":
                obj_info = nodes.new("ShaderNodeObjectInfo")
                ramp = nodes.new("ShaderNodeValToRGB")
                ramp.color_ramp.elements[0].color = (0.95, 0.25, 0.25, 1.0)
                ramp.color_ramp.elements[1].color = (0.20, 0.75, 0.95, 1.0)
                temp_nodes.extend([obj_info, ramp])
                links.new(obj_info.outputs["Random"], ramp.inputs["Fac"])
                links.new(ramp.outputs["Color"], emit.inputs["Color"])
            elif map_type == "CURVATURE":
                geom = nodes.new("ShaderNodeNewGeometry")
                ramp = nodes.new("ShaderNodeValToRGB")
                ramp.color_ramp.elements[0].position = 0.45
                ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
                ramp.color_ramp.elements[1].position = 0.55
                ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
                temp_nodes.extend([geom, ramp])
                links.new(geom.outputs["Pointiness"], ramp.inputs["Fac"])
                links.new(ramp.outputs["Color"], emit.inputs["Color"])
            elif map_type == "POSITION":
                geom = nodes.new("ShaderNodeNewGeometry")
                temp_nodes.append(geom)
                links.new(geom.outputs["Position"], emit.inputs["Color"])
            elif map_type == "WS_NORMAL":
                geom = nodes.new("ShaderNodeNewGeometry")
                temp_nodes.append(geom)
                links.new(geom.outputs["Normal"], emit.inputs["Color"])
            elif map_type == "THICKNESS":
                ao = nodes.new("ShaderNodeAmbientOcclusion")
                ao.inside = True
                ao.samples = max(4, cfg.samples)
                ao.inputs["Distance"].default_value = 0.5
                temp_nodes.append(ao)
                links.new(ao.outputs["AO"], emit.inputs["Color"])

            links.new(emit.outputs["Emission"], out_node.inputs["Surface"])
            bake_type = "EMIT"
        elif map_type == "AO":
            bake_type = "AO"
        else:
            bake_type = "NORMAL"

        bpy.ops.object.select_all(action="DESELECT")
        if use_hi:
            cfg.high_poly_obj.select_set(True)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        bpy.ops.object.bake(type=bake_type)
        img.pack()
    finally:
        if orig_surface_link is not None:
            links.new(orig_surface_link, out_node.inputs["Surface"])
        for tn in temp_nodes:
            try:
                nodes.remove(tn)
            except Exception:
                pass
        scene.render.engine = prev_engine
        if hasattr(scene, "cycles"):
            scene.cycles.samples = prev_samples
        scene.render.bake.margin = prev_margin
        scene.render.bake.use_selected_to_active = prev_sel_to_act
        scene.render.bake.cage_extrusion = prev_ray

    # Live preview in UV Editor & Material
    if cfg.live_preview and context.screen:
        for area in context.screen.areas:
            if area.type == "IMAGE_EDITOR":
                for sp in area.spaces:
                    if sp.type == "IMAGE_EDITOR":
                        sp.image = img
                area.tag_redraw()
            elif area.type == "VIEW_3D":
                area.tag_redraw()
    return img


class PAINT_OT_substance_bake_run(bpy.types.Operator):
    """Run real-time Substance Painter-style Mesh Map baking with live step-by-step progress"""

    bl_idname = "paint.substance_bake_run"
    bl_label = "Bake Selected Textures"
    bl_options = {"REGISTER"}

    _timer = None
    _queue = []
    _total = 0
    _obj = None

    @classmethod
    def poll(cls, context):
        obj = getattr(context, "active_object", None)
        return obj is not None and obj.type == "MESH"

    def _build_queue(self, cfg):
        q = []
        if cfg.bake_normal: q.append("NORMAL")
        if cfg.bake_ws_normal: q.append("WS_NORMAL")
        if cfg.bake_id: q.append("ID")
        if cfg.bake_ao: q.append("AO")
        if cfg.bake_curvature: q.append("CURVATURE")
        if cfg.bake_position: q.append("POSITION")
        if cfg.bake_thickness: q.append("THICKNESS")
        return q

    def execute(self, context):
        cfg = context.scene.substance_bake_settings
        self._queue = self._build_queue(cfg)
        self._obj = context.active_object
        if not self._queue:
            self.report({"WARNING"}, "베이크할 Mesh Map을 1개 이상 선택하세요.")
            return {"CANCELLED"}
        if not self._obj.data.uv_layers:
            self.report({"WARNING"}, "먼저 오브젝트의 UV를 생성(Unwrap)해 주세요.")
            return {"CANCELLED"}

        self._total = len(self._queue)
        cfg.is_baking = True
        cfg.progress_text = f"베이킹 시작 (0/{self._total})..."

        # In background/headless tests, execute synchronously
        if bpy.app.background:
            for idx, mtype in enumerate(self._queue, start=1):
                cfg.progress_text = f"실시간 베이킹 중: {mtype} ({idx}/{self._total})"
                _bake_single_mesh_map(context, self._obj, mtype, cfg)
            cfg.is_baking = False
            cfg.progress_text = f"완료! ({self._total}개 Mesh Map 생성됨)"
            self.report({"INFO"}, cfg.progress_text)
            return {"FINISHED"}

        context.window_manager.progress_begin(0, self._total)
        self._timer = context.window_manager.event_timer_add(0.05, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        cfg = context.scene.substance_bake_settings
        if not self._queue:
            context.window_manager.event_timer_remove(self._timer)
            context.window_manager.progress_end()
            cfg.is_baking = False
            cfg.progress_text = f"✅ 베이킹 완료! ({self._total}개 Mesh Map 실시간 적용됨)"
            self.report({"INFO"}, cfg.progress_text)
            return {"FINISHED"}

        done = self._total - len(self._queue)
        mtype = self._queue.pop(0)
        cfg.progress_text = f"⏳ 실시간 베이킹: {mtype} ({done + 1}/{self._total})..."
        context.window_manager.progress_update(done)
        _bake_single_mesh_map(context, self._obj, mtype, cfg)
        return {"RUNNING_MODAL"}


class PAINT_OT_substance_bake_window(bpy.types.Operator):
    """Open Substance 3D Painter-style Bake Mesh Maps window (Ctrl+Shift+B)"""

    bl_idname = "paint.substance_bake_window"
    bl_label = "Bake Mesh Maps (Substance Style)"
    bl_description = "섭페와 동일한 Bake Mesh Maps 창을 열어 Normal/AO/Curvature/Position/Thickness를 실시간으로 굽습니다"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=440)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        cfg = context.scene.substance_bake_settings
        obj = getattr(context, "active_object", None)

        header = layout.row(align=True)
        header.label(text="Baking — Mesh Maps (Substance Style)", icon="RENDER_STILL")
        header.label(text=obj.name if obj else "No Mesh")
        layout.separator()

        split = layout.split(factor=0.45)
        left = split.box()
        left.label(text="Mesh Map Bakers", icon="IMAGE_DATA")
        left.prop(cfg, "bake_normal")
        left.prop(cfg, "bake_ws_normal")
        left.prop(cfg, "bake_id")
        left.prop(cfg, "bake_ao")
        left.prop(cfg, "bake_curvature")
        left.prop(cfg, "bake_position")
        left.prop(cfg, "bake_thickness")

        right = split.box()
        right.label(text="Common Parameters", icon="PREFERENCES")
        right.prop(cfg, "output_size", text="Output Size")
        right.prop(cfg, "samples", text="Samples")
        right.prop(cfg, "dilation", text="Dilation")
        right.prop(cfg, "high_poly_obj", text="High Poly")
        if cfg.high_poly_obj is not None:
            right.prop(cfg, "ray_distance", text="Max Ray")
        right.prop(cfg, "live_preview")

        layout.separator()
        status_row = layout.row()
        status_row.label(text=cfg.progress_text, icon="TIME" if cfg.is_baking else "CHECKMARK")

        btn_row = layout.row()
        btn_row.scale_y = 1.4
        btn_row.enabled = (obj is not None and obj.type == "MESH" and not cfg.is_baking)
        btn_row.operator(PAINT_OT_substance_bake_run.bl_idname, text="🔥 Bake Selected Textures (실시간)", icon="RENDER_STILL")


def _draw_view3d_header_substance_btn(self, context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "substance_painter_mode"):
        return
    is_on = scene.substance_painter_mode
    row = self.layout.row(align=True)
    row.operator(
        PAINT_OT_enter_substance_mode.bl_idname,
        text="섭페 모드",
        icon="BRUSH_DATA",
        depress=is_on,
    )
    row.operator(
        PAINT_OT_substance_bake_window.bl_idname,
        text="Bake",
        icon="RENDER_STILL",
    )


_CLASSES = (
    SubstanceBakeSettings,
    PAINT_OT_swap_mask_color,
    PAINT_OT_toggle_eraser_brush,
    PAINT_OT_smart_uv_mask_from_selection,
    PAINT_OT_enter_substance_mode,
    PAINT_OT_apply_smart_mask,
    PAINT_OT_substance_bake_run,
    PAINT_OT_substance_bake_window,
    VIEW3D_PT_substance_painter_mode,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.substance_painter_mode = BoolProperty(
        name="Substance Painter Mode",
        default=False,
        description="Activate all Substance Painter-style tools, layers, smart masks, and PBR Texture Paint view",
    )
    bpy.types.Scene.substance_bake_settings = bpy.props.PointerProperty(type=SubstanceBakeSettings)
    bpy.types.VIEW3D_HT_header.append(_draw_view3d_header_substance_btn)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new(
            PAINT_OT_enter_substance_mode.bl_idname,
            type="P",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        kmi_b = km.keymap_items.new(
            PAINT_OT_substance_bake_window.bl_idname,
            type="B",
            value="PRESS",
            ctrl=True,
            shift=True,
        )
        kmi_f8 = km.keymap_items.new(
            PAINT_OT_substance_bake_window.bl_idname,
            type="F8",
            value="PRESS",
        )
        km_tp = kc.keymaps.new(name="Image Paint", space_type="EMPTY")
        kmi_x = km_tp.keymap_items.new(PAINT_OT_swap_mask_color.bl_idname, type="X", value="PRESS")
        kmi_e = km_tp.keymap_items.new(PAINT_OT_toggle_eraser_brush.bl_idname, type="E", value="PRESS")
        _addon_keymaps.extend([(km, kmi), (km, kmi_b), (km, kmi_f8), (km_tp, kmi_x), (km_tp, kmi_e)])


def unregister():
    for km, kmi in _addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _addon_keymaps.clear()
    bpy.types.VIEW3D_HT_header.remove(_draw_view3d_header_substance_btn)
    if hasattr(bpy.types.Scene, "substance_bake_settings"):
        del bpy.types.Scene.substance_bake_settings
    if hasattr(bpy.types.Scene, "substance_painter_mode"):
        del bpy.types.Scene.substance_painter_mode
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
