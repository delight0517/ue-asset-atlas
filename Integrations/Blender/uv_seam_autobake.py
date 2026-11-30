bl_info = {
    "name": "Seam Re-Unwrap & Auto-Bake Textures",
    "author": "Open Source Bridge",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "3D Viewport > Sidebar (N) > Seam Bake",
    "description": "Edit seams and re-unwrap while automatically re-baking existing PNG/image textures to match the new UV layout",
    "category": "UV",
}

import os
import tempfile
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from bpy.types import Operator, Panel, PropertyGroup


SNAPSHOT_UV_NAME = "_Old_UV_Snapshot"


def _get_or_create_snapshot_uv(mesh):
    if SNAPSHOT_UV_NAME in mesh.uv_layers:
        return mesh.uv_layers[SNAPSHOT_UV_NAME]
    active_uv = mesh.uv_layers.active
    if active_uv is None:
        return None
    src_uvs = [loop.uv.copy() for loop in active_uv.data]
    snap = mesh.uv_layers.new(name=SNAPSHOT_UV_NAME, do_init=False)
    for i, uv in enumerate(src_uvs):
        snap.data[i].uv = uv
    return snap


def _build_output_path(orig_img, obj_name: str, slot_idx: int) -> str:
    if orig_img.filepath:
        abs_path = bpy.path.abspath(orig_img.filepath)
        base_dir = os.path.dirname(abs_path)
        stem = os.path.splitext(os.path.basename(abs_path))[0]
        if stem.endswith("_repacked"):
            return os.path.join(base_dir, f"{stem}.png")
        return os.path.join(base_dir, f"{stem}_repacked.png")

    if bpy.data.filepath:
        base_dir = os.path.join(os.path.dirname(bpy.data.filepath), "repacked_textures")
    else:
        base_dir = os.path.join(tempfile.gettempdir(), "blender_seam_autobake")
    os.makedirs(base_dir, exist_ok=True)
    safe_img = "".join(c if c.isalnum() or c in "._-" else "_" for c in orig_img.name)
    return os.path.join(base_dir, f"{obj_name}_{slot_idx}_{safe_img}_repacked.png")


def _bake_image_node(context, obj, mat, tex_node, old_uv_name: str, new_uv_name: str, margin: int) -> str | None:
    orig_img = tex_node.image
    if orig_img is None:
        return None

    if not orig_img.has_data:
        try:
            orig_img.reload()
        except Exception:
            pass

    w, h = orig_img.size[0], orig_img.size[1]
    if w <= 0 or h <= 0:
        w, h = 1024, 1024

    orig_colorspace = "sRGB"
    try:
        orig_colorspace = orig_img.colorspace_settings.name
    except Exception:
        pass

    out_path = _build_output_path(orig_img, obj.name, list(obj.data.materials).index(mat))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    target_img = bpy.data.images.new(
        name=f"{orig_img.name}_repacked",
        width=w,
        height=h,
        alpha=True,
        float_buffer=(orig_img.depth > 32),
    )
    try:
        target_img.colorspace_settings.name = orig_colorspace
    except Exception:
        pass

    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links

    # Find Material Output node
    out_node = next((n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if out_node is None:
        out_node = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out_node is None:
        bpy.data.images.remove(target_img)
        return None

    # Save existing surface link on Material Output
    orig_surface_from = None
    if out_node.inputs["Surface"].is_linked:
        orig_surface_from = out_node.inputs["Surface"].links[0].from_socket

    # Save existing vector link on source tex_node
    orig_vec_from = None
    if tex_node.inputs["Vector"].is_linked:
        orig_vec_from = tex_node.inputs["Vector"].links[0].from_socket

    # Temporary nodes for 1:1 EMIT transfer
    uv_old_node = nodes.new("ShaderNodeUVMap")
    uv_old_node.uv_map = old_uv_name

    emit_node = nodes.new("ShaderNodeEmission")
    emit_node.inputs["Strength"].default_value = 1.0

    bake_target_node = nodes.new("ShaderNodeTexImage")
    bake_target_node.image = target_img

    try:
        links.new(uv_old_node.outputs["UV"], tex_node.inputs["Vector"])
        links.new(tex_node.outputs["Color"], emit_node.inputs["Color"])
        links.new(emit_node.outputs["Emission"], out_node.inputs["Surface"])

        for n in nodes:
            n.select = False
        bake_target_node.select = True
        nodes.active = bake_target_node

        obj.data.uv_layers.active = obj.data.uv_layers[new_uv_name]
        bpy.ops.object.bake(False, type="EMIT")

        target_img.filepath_raw = out_path
        target_img.file_format = "PNG"
        target_img.save()

        # Relink original tex_node to the newly baked image
        tex_node.image = target_img
        return out_path
    finally:
        # Remove temporary nodes and restore original wiring
        nodes.remove(bake_target_node)
        nodes.remove(emit_node)
        nodes.remove(uv_old_node)

        if orig_vec_from is not None:
            links.new(orig_vec_from, tex_node.inputs["Vector"])
        if orig_surface_from is not None:
            links.new(orig_surface_from, out_node.inputs["Surface"])


class SeamAutoBakeSettings(PropertyGroup):
    unwrap_method: EnumProperty(
        name="Unwrap Method",
        items=[
            ("ANGLE_BASED", "Angle Based", "Standard organic/general UV unwrap"),
            ("CONFORMAL", "Conformal", "Better for hard-surface / architectural meshes"),
        ],
        default="ANGLE_BASED",
    )
    uv_margin: FloatProperty(
        name="Island Margin",
        default=0.02,
        min=0.0,
        max=0.25,
        precision=3,
    )
    bake_margin: IntProperty(
        name="Bake Margin (px)",
        default=16,
        min=0,
        max=64,
    )
    remove_snapshot: BoolProperty(
        name="Clean Up Temp UV",
        default=True,
        description="Remove the temporary old UV layer after auto-baking finishes",
    )


class UV_OT_snapshot_old_uv(Operator):
    """Save the current UV layout as a snapshot before manually editing/unwrapping"""

    bl_idname = "uv.snapshot_old_uv"
    bl_label = "Snapshot Current UV"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH" or not obj.data.uv_layers:
            self.report({"ERROR"}, "Active object must be a mesh with a UV map.")
            return {"CANCELLED"}

        if SNAPSHOT_UV_NAME in obj.data.uv_layers:
            obj.data.uv_layers.remove(obj.data.uv_layers[SNAPSHOT_UV_NAME])
        _get_or_create_snapshot_uv(obj.data)
        self.report({"INFO"}, f"Saved UV snapshot '{SNAPSHOT_UV_NAME}'. Now edit seams/unwrap and run Auto-Bake.")
        return {"FINISHED"}


class OBJECT_OT_seam_unwrap_autobake(Operator):
    """Re-unwrap using current seams and automatically re-bake all linked image textures to the new UV layout"""

    bl_idname = "object.seam_unwrap_autobake"
    bl_label = "Re-Unwrap & Auto-Bake Textures"
    bl_options = {"REGISTER", "UNDO"}

    skip_unwrap: BoolProperty(
        name="Skip Unwrap (Bake Only)",
        default=False,
        description="Only re-bake from the saved UV snapshot to the current UV without running Unwrap again",
    )

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a mesh object first.")
            return {"CANCELLED"}

        mesh = obj.data
        if not mesh.uv_layers:
            self.report({"ERROR"}, "Mesh has no UV map to transfer textures from.")
            return {"CANCELLED"}

        settings = context.scene.seam_autobake_settings
        orig_mode = obj.mode
        scene = context.scene

        # Ensure we are in Object Mode to safely copy UV data
        if orig_mode != "OBJECT":
            bpy.ops.object.mode_set(False, mode="OBJECT")

        active_uv = mesh.uv_layers.active
        new_uv_name = active_uv.name
        if new_uv_name == SNAPSHOT_UV_NAME:
            other = next((u for u in mesh.uv_layers if u.name != SNAPSHOT_UV_NAME), None)
            if other is None:
                self.report({"ERROR"}, "No target UV layer found besides snapshot.")
                return {"CANCELLED"}
            new_uv_name = other.name
            mesh.uv_layers.active = other

        snap_uv = _get_or_create_snapshot_uv(mesh)
        if snap_uv is None:
            self.report({"ERROR"}, "Failed to snapshot existing UV.")
            return {"CANCELLED"}

        if not self.skip_unwrap:
            mesh.uv_layers.active = mesh.uv_layers[new_uv_name]
            bpy.ops.object.mode_set(False, mode="EDIT")
            bpy.ops.mesh.select_all(False, action="SELECT")
            bpy.ops.uv.unwrap(False, method=settings.unwrap_method, margin=settings.uv_margin)
            bpy.ops.object.mode_set(False, mode="OBJECT")

        # Collect unique image texture nodes across all material slots
        tex_tasks = []
        seen_images = set()
        for mat in mesh.materials:
            if mat is None or not mat.use_nodes:
                continue
            for node in mat.node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image is not None:
                    key = (mat.name, node.name, node.image.name)
                    if key not in seen_images:
                        seen_images.add(key)
                        tex_tasks.append((mat, node))

        if not tex_tasks:
            if settings.remove_snapshot and SNAPSHOT_UV_NAME in mesh.uv_layers:
                mesh.uv_layers.remove(mesh.uv_layers[SNAPSHOT_UV_NAME])
            if orig_mode != "OBJECT":
                bpy.ops.object.mode_set(False, mode=orig_mode)
            self.report({"WARNING"}, "Re-unwrapped UVs, but no linked image textures were found to bake.")
            return {"FINISHED"}

        # Save scene render/bake settings
        orig_engine = scene.render.engine
        orig_samples = scene.cycles.samples if hasattr(scene, "cycles") else 128
        orig_margin = scene.render.bake.margin
        orig_clear = scene.render.bake.use_clear
        orig_selected_to_active = scene.render.bake.use_selected_to_active

        saved_paths = []
        try:
            scene.render.engine = "CYCLES"
            scene.cycles.samples = 1
            scene.render.bake.margin = settings.bake_margin
            scene.render.bake.use_clear = True
            scene.render.bake.use_selected_to_active = False

            # Ensure only target object is selected and active
            bpy.ops.object.select_all(False, action="DESELECT")
            obj.select_set(True)
            context.view_layer.objects.active = obj

            for mat, tex_node in tex_tasks:
                out_path = _bake_image_node(
                    context,
                    obj,
                    mat,
                    tex_node,
                    SNAPSHOT_UV_NAME,
                    new_uv_name,
                    settings.bake_margin,
                )
                if out_path:
                    saved_paths.append(out_path)
        finally:
            scene.render.engine = orig_engine
            if hasattr(scene, "cycles"):
                scene.cycles.samples = orig_samples
            scene.render.bake.margin = orig_margin
            scene.render.bake.use_clear = orig_clear
            scene.render.bake.use_selected_to_active = orig_selected_to_active

            if settings.remove_snapshot and SNAPSHOT_UV_NAME in mesh.uv_layers:
                mesh.uv_layers.remove(mesh.uv_layers[SNAPSHOT_UV_NAME])
            mesh.uv_layers.active = mesh.uv_layers[new_uv_name]

            if orig_mode != "OBJECT":
                bpy.ops.object.mode_set(False, mode=orig_mode)

        self.report({"INFO"}, f"Re-unwrapped & auto-baked {len(saved_paths)} texture(s) cleanly.")
        return {"FINISHED"}


class VIEW3D_PT_seam_autobake(Panel):
    bl_label = "Seam Auto-Bake"
    bl_idname = "VIEW3D_PT_seam_autobake"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object

        if obj and obj.type == "MESH":
            seam_cnt = sum(1 for e in obj.data.edges if e.use_seam)
            tex_cnt = sum(
                1
                for m in obj.data.materials
                if m and m.use_nodes
                for n in m.node_tree.nodes
                if n.type == "TEX_IMAGE" and n.image is not None
            )
            row_info = layout.row(align=True)
            row_info.label(text=f"Seams: {seam_cnt}", icon="UV")
            row_info.label(text=f"Tex: {tex_cnt}", icon="IMAGE_DATA")
        else:
            layout.label(text="Select a mesh", icon="INFO")

        row = layout.row()
        row.scale_y = 1.35
        row.enabled = bool(obj and obj.type == "MESH" and obj.data.uv_layers)
        op = row.operator(
            OBJECT_OT_seam_unwrap_autobake.bl_idname,
            text="Re-Unwrap & Bake",
            icon="UV_SYNC_SELECT",
        )
        op.skip_unwrap = False


class VIEW3D_PT_seam_autobake_advanced(Panel):
    bl_label = "Settings & Manual"
    bl_idname = "VIEW3D_PT_seam_autobake_advanced"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"
    bl_parent_id = "VIEW3D_PT_seam_autobake"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.seam_autobake_settings

        col = layout.column(align=True)
        col.prop(settings, "unwrap_method", text="Method")
        col.prop(settings, "uv_margin", text="Island Margin")
        col.prop(settings, "bake_margin", text="Bake Margin")
        col.prop(settings, "remove_snapshot", text="Clean Temp UV")

        layout.separator()
        col2 = layout.column(align=True)
        col2.operator(UV_OT_snapshot_old_uv.bl_idname, text="Snapshot UV", icon="BOOKMARKS")
        op2 = col2.operator(
            OBJECT_OT_seam_unwrap_autobake.bl_idname,
            text="Bake Snapshot Only",
            icon="RENDER_STILL",
        )
        op2.skip_unwrap = True


classes = (
    SeamAutoBakeSettings,
    UV_OT_snapshot_old_uv,
    OBJECT_OT_seam_unwrap_autobake,
    VIEW3D_PT_seam_autobake,
    VIEW3D_PT_seam_autobake_advanced,
)


addon_keymaps = []


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.seam_autobake_settings = bpy.props.PointerProperty(type=SeamAutoBakeSettings)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new(
            OBJECT_OT_seam_unwrap_autobake.bl_idname,
            type="U",
            value="PRESS",
            ctrl=True,
            alt=True,
            shift=True,
        )
        kmi.properties.skip_unwrap = False
        addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()
    del bpy.types.Scene.seam_autobake_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
