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
import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Matrix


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
    atlas_size: EnumProperty(
        name="Atlas Size",
        items=[
            ("1024", "1024", "1K shared atlas texture"),
            ("2048", "2048", "2K shared atlas texture"),
            ("4096", "4096", "4K shared atlas texture"),
        ],
        default="2048",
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


def _classify_tex_channel(tex_node) -> str:
    img = tex_node.image
    name = (img.name if img else "").lower()
    if any(k in name for k in ("normal", "norm", "nrm")):
        return "normal"
    if any(k in name for k in ("roughness", "rough")):
        return "roughness"
    if any(k in name for k in ("metallic", "metalness", "metal")):
        return "metallic"
    if any(k in name for k in ("emissive", "emission", "emit")):
        return "emissive"
    return "base_color"


class OBJECT_OT_pack_shared_atlas(Operator):
    """Repack selected objects' UVs tightly into [0,1] and bake them into ONE shared texture atlas"""

    bl_idname = "object.pack_shared_atlas"
    bl_label = "Pack Selected -> 1 Atlas"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == "MESH" and o.data.uv_layers]
        if len(objs) < 2:
            self.report({"ERROR"}, "Select 2 or more mesh objects with UVs to pack into one shared atlas.")
            return {"CANCELLED"}

        settings = context.scene.seam_autobake_settings
        atlas_res = int(settings.atlas_size)
        scene = context.scene
        orig_mode = context.active_object.mode if context.active_object else "OBJECT"
        if orig_mode != "OBJECT":
            bpy.ops.object.mode_set(False, mode="OBJECT")

        # 1. Snapshot each object's active UV and record its source texture per channel
        obj_info = []
        all_channels = set()
        for obj in objs:
            mesh = obj.data
            active_uv = mesh.uv_layers.active
            if active_uv.name == SNAPSHOT_UV_NAME:
                other = next((u for u in mesh.uv_layers if u.name != SNAPSHOT_UV_NAME), None)
                if other is None:
                    self.report({"ERROR"}, f"{obj.name} has only snapshot UV.")
                    return {"CANCELLED"}
                active_uv = other
                mesh.uv_layers.active = other

            if SNAPSHOT_UV_NAME in mesh.uv_layers:
                mesh.uv_layers.remove(mesh.uv_layers[SNAPSHOT_UV_NAME])
            _get_or_create_snapshot_uv(mesh)

            chan_nodes = {}
            for mat in mesh.materials:
                if mat and mat.use_nodes:
                    for node in mat.node_tree.nodes:
                        if node.type == "TEX_IMAGE" and node.image is not None:
                            ch = _classify_tex_channel(node)
                            if ch not in chan_nodes:
                                chan_nodes[ch] = (mat, node)
                                all_channels.add(ch)
            obj_info.append((obj, active_uv.name, chan_nodes))

        if not all_channels:
            self.report({"ERROR"}, "No linked image textures found on selected objects.")
            return {"CANCELLED"}

        # 2. Multi-object tight UV pack_islands (eliminates wasted empty space!)
        bpy.ops.object.select_all(False, action="DESELECT")
        for obj, _uv_name, _cn in obj_info:
            obj.select_set(True)
        context.view_layer.objects.active = obj_info[0][0]
        bpy.ops.object.mode_set(False, mode="EDIT")
        bpy.ops.mesh.select_all(False, action="SELECT")
        bpy.ops.uv.select_all(False, action="SELECT")
        bpy.ops.uv.pack_islands(False, margin=settings.uv_margin, rotate=True, scale=True)
        bpy.ops.object.mode_set(False, mode="OBJECT")

        # 3. Bake each channel across all selected objects into ONE shared PNG
        if bpy.data.filepath:
            out_dir = os.path.join(os.path.dirname(bpy.data.filepath), "shared_atlas")
        else:
            out_dir = os.path.join(tempfile.gettempdir(), "blender_shared_atlas")
        os.makedirs(out_dir, exist_ok=True)

        orig_engine = scene.render.engine
        orig_samples = scene.cycles.samples if hasattr(scene, "cycles") else 128
        orig_margin = scene.render.bake.margin
        orig_clear = scene.render.bake.use_clear
        orig_s2a = scene.render.bake.use_selected_to_active

        baked_images = {}
        try:
            scene.render.engine = "CYCLES"
            scene.cycles.samples = 1
            scene.render.bake.margin = settings.bake_margin
            scene.render.bake.use_selected_to_active = False

            for ch in sorted(all_channels):
                atlas_img = bpy.data.images.new(
                    name=f"Atlas_{ch}",
                    width=atlas_res,
                    height=atlas_res,
                    alpha=True,
                )
                try:
                    atlas_img.colorspace_settings.name = "sRGB" if ch in ("base_color", "emissive") else "Non-Color"
                except Exception:
                    pass

                first_baked = False
                for obj, new_uv_name, chan_nodes in obj_info:
                    if ch not in chan_nodes:
                        continue
                    mat, tex_node = chan_nodes[ch]
                    nt = mat.node_tree
                    nodes = nt.nodes
                    links = nt.links
                    out_node = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
                    if out_node is None:
                        continue

                    orig_surf = out_node.inputs["Surface"].links[0].from_socket if out_node.inputs["Surface"].is_linked else None
                    orig_vec = tex_node.inputs["Vector"].links[0].from_socket if tex_node.inputs["Vector"].is_linked else None

                    uv_old = nodes.new("ShaderNodeUVMap")
                    uv_old.uv_map = SNAPSHOT_UV_NAME
                    emit = nodes.new("ShaderNodeEmission")
                    emit.inputs["Strength"].default_value = 1.0
                    bake_node = nodes.new("ShaderNodeTexImage")
                    bake_node.image = atlas_img

                    try:
                        links.new(uv_old.outputs["UV"], tex_node.inputs["Vector"])
                        links.new(tex_node.outputs["Color"], emit.inputs["Color"])
                        links.new(emit.outputs["Emission"], out_node.inputs["Surface"])

                        for n in nodes:
                            n.select = False
                        bake_node.select = True
                        nodes.active = bake_node

                        bpy.ops.object.select_all(False, action="DESELECT")
                        obj.select_set(True)
                        context.view_layer.objects.active = obj
                        obj.data.uv_layers.active = obj.data.uv_layers[new_uv_name]

                        scene.render.bake.use_clear = not first_baked
                        bpy.ops.object.bake(False, type="EMIT")
                        first_baked = True
                    finally:
                        nodes.remove(bake_node)
                        nodes.remove(emit)
                        nodes.remove(uv_old)
                        if orig_vec is not None:
                            links.new(orig_vec, tex_node.inputs["Vector"])
                        if orig_surf is not None:
                            links.new(orig_surf, out_node.inputs["Surface"])

                out_path = os.path.join(out_dir, f"Atlas_Shared_{ch}.png")
                atlas_img.filepath_raw = out_path
                atlas_img.file_format = "PNG"
                atlas_img.save()
                baked_images[ch] = atlas_img
        finally:
            scene.render.engine = orig_engine
            if hasattr(scene, "cycles"):
                scene.cycles.samples = orig_samples
            scene.render.bake.margin = orig_margin
            scene.render.bake.use_clear = orig_clear
            scene.render.bake.use_selected_to_active = orig_s2a

        # 4. Create ONE shared Principled BSDF material and assign to all selected objects
        shared_mat = bpy.data.materials.new(name="M_Shared_Atlas")
        shared_mat.use_nodes = True
        nt = shared_mat.node_tree
        nodes = nt.nodes
        links = nt.links
        nodes.clear()
        out_n = nodes.new("ShaderNodeOutputMaterial")
        out_n.location = (400, 0)
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (100, 0)
        links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

        y_off = 250
        for ch, img in baked_images.items():
            t_node = nodes.new("ShaderNodeTexImage")
            t_node.image = img
            t_node.location = (-360, y_off)
            y_off -= 260
            if ch == "base_color":
                links.new(t_node.outputs["Color"], bsdf.inputs["Base Color"])
            elif ch == "metallic":
                links.new(t_node.outputs["Color"], bsdf.inputs["Metallic"])
            elif ch == "roughness":
                links.new(t_node.outputs["Color"], bsdf.inputs["Roughness"])
            elif ch == "normal":
                nrm = nodes.new("ShaderNodeNormalMap")
                nrm.location = (-120, -220)
                links.new(t_node.outputs["Color"], nrm.inputs["Color"])
                links.new(nrm.outputs["Normal"], bsdf.inputs["Normal"])
            elif ch == "emissive" and "Emission Color" in bsdf.inputs:
                links.new(t_node.outputs["Color"], bsdf.inputs["Emission Color"])

        for obj, new_uv_name, _cn in obj_info:
            obj.data.materials.clear()
            obj.data.materials.append(shared_mat)
            if settings.remove_snapshot and SNAPSHOT_UV_NAME in obj.data.uv_layers:
                obj.data.uv_layers.remove(obj.data.uv_layers[SNAPSHOT_UV_NAME])
            obj.data.uv_layers.active = obj.data.uv_layers[new_uv_name]
            obj.select_set(True)

        if orig_mode != "OBJECT":
            bpy.ops.object.mode_set(False, mode=orig_mode)

        self.report(
            {"INFO"},
            f"Packed {len(objs)} objects into 1 shared atlas ({len(baked_images)} map(s), {atlas_res}px)!",
        )
        return {"FINISHED"}


# --- Selected faces -> own material/texture ---------------------------------

_SPLIT_CHANNELS = ("Base Color", "Metallic", "Roughness", "Normal")


def _principled(mat):
    if mat is None or not mat.use_nodes:
        return None
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def _bake_split_channel(temp_obj, sources, channel, image):
    """Bake one Principled input of every source material into ``image``."""
    temps = []
    for index, source in enumerate(sources):
        mat = source.copy() if source else bpy.data.materials.new("_split_src")
        mat.use_nodes = True
        temps.append(mat)
        temp_obj.data.materials[index] = mat
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = _principled(mat)
        output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
        if output is None:
            output = nodes.new("ShaderNodeOutputMaterial")
        # Existing textures keep sampling the old UV layout while we write the new one.
        old_uv = nodes.new("ShaderNodeUVMap")
        old_uv.uv_map = SNAPSHOT_UV_NAME
        for node in nodes:
            if node.type == "TEX_IMAGE" and not node.inputs["Vector"].is_linked:
                links.new(old_uv.outputs["UV"], node.inputs["Vector"])
            elif node.type == "NORMAL_MAP":
                node.uv_map = SNAPSHOT_UV_NAME
        if channel != "Normal":
            emit = nodes.new("ShaderNodeEmission")
            socket = bsdf.inputs[channel] if bsdf else None
            if socket is not None and socket.is_linked:
                links.new(socket.links[0].from_socket, emit.inputs["Color"])
            else:
                if socket is None:
                    value = tuple(source.diffuse_color) if source else (0.8, 0.8, 0.8, 1.0)
                elif channel == "Base Color":
                    value = tuple(socket.default_value)
                else:
                    value = (socket.default_value,) * 3 + (1.0,)
                emit.inputs["Color"].default_value = value
            links.new(emit.outputs["Emission"], output.inputs["Surface"])
        target = nodes.new("ShaderNodeTexImage")
        target.image = image
        for node in nodes:
            node.select = False
        target.select = True
        nodes.active = target
    try:
        bpy.ops.object.bake(type="NORMAL" if channel == "Normal" else "EMIT")
    finally:
        for index, mat in enumerate(temps):
            temp_obj.data.materials[index] = sources[index]
            bpy.data.materials.remove(mat)


def _store_image(image):
    """Save next to the .blend, or pack into it while the file is still unsaved."""
    if bpy.data.filepath:
        folder = os.path.join(os.path.dirname(bpy.data.filepath), "split_textures")
        os.makedirs(folder, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in image.name)
        image.filepath_raw = os.path.join(folder, f"{safe}.png")
        image.file_format = "PNG"
        image.save()
    else:
        image.pack()


def _split_faces_to_texture(context, obj, size, method, margin, bake_margin):
    mesh = obj.data
    face_ids = [p.index for p in mesh.polygons if p.select and not p.hide]
    if not face_ids:
        raise ValueError("Select at least one face first.")
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    uv_name = mesh.uv_layers.active.name
    if SNAPSHOT_UV_NAME in mesh.uv_layers:
        mesh.uv_layers.remove(mesh.uv_layers[SNAPSHOT_UV_NAME])
    _get_or_create_snapshot_uv(mesh)
    mesh.uv_layers.active = mesh.uv_layers[uv_name]

    bpy.ops.object.mode_set(mode="EDIT")
    if method == "AUTO":
        bm = bmesh.from_edit_mesh(mesh)
        has_seams = any(e.seam for e in bm.edges if any(f.select for f in e.link_faces))
        method = "ANGLE_BASED" if has_seams else "SMART"
    if method == "SMART":
        bpy.ops.uv.smart_project(angle_limit=1.15192, island_margin=margin)
    else:
        bpy.ops.uv.unwrap(method=method, margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")

    used = sorted({mesh.polygons[i].material_index for i in face_ids})
    sources = [mesh.materials[i] if i < len(mesh.materials) else None for i in used]
    label = f"{obj.name}_Part"

    # Bake from a throwaway copy holding only the selected faces.
    temp_mesh = mesh.copy()
    bm = bmesh.new()
    bm.from_mesh(temp_mesh)
    bm.faces.ensure_lookup_table()
    keep = set(face_ids)
    for face in bm.faces:
        face.material_index = used.index(face.material_index) if face.index in keep else 0
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keep], context="FACES")
    bm.to_mesh(temp_mesh)
    bm.free()
    temp_mesh.materials.clear()
    for source in sources:
        temp_mesh.materials.append(source)
    temp_mesh.uv_layers.active = temp_mesh.uv_layers[uv_name]
    temp_obj = obj.copy()
    temp_obj.data = temp_mesh
    temp_obj.modifiers.clear()
    context.collection.objects.link(temp_obj)

    scene = context.scene
    engine, samples = scene.render.engine, scene.cycles.samples
    bake = scene.render.bake
    bake_state = (bake.margin, bake.use_clear, bake.use_selected_to_active, bake.target)
    images = {}
    try:
        for other in context.selected_objects:
            other.select_set(False)
        temp_obj.hide_render = False
        temp_obj.select_set(True)
        context.view_layer.objects.active = temp_obj
        scene.render.engine = "CYCLES"
        scene.cycles.samples = 1
        bake.margin, bake.use_clear = bake_margin, True
        bake.use_selected_to_active, bake.target = False, "IMAGE_TEXTURES"
        bsdfs = [_principled(m) for m in sources]
        for channel in _SPLIT_CHANNELS:
            textured = any(b and b.inputs[channel].is_linked for b in bsdfs)
            if channel != "Base Color" and not textured:
                continue
            image = bpy.data.images.new(f"T_{label}_{channel.replace(' ', '')}", size, size, alpha=True)
            if channel != "Base Color":
                image.colorspace_settings.name = "Non-Color"
            _bake_split_channel(temp_obj, sources, channel, image)
            _store_image(image)
            images[channel] = image
    finally:
        scene.render.engine, scene.cycles.samples = engine, samples
        bake.margin, bake.use_clear, bake.use_selected_to_active, bake.target = bake_state
        bpy.data.objects.remove(temp_obj)
        bpy.data.meshes.remove(temp_mesh)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        mesh.uv_layers.remove(mesh.uv_layers[SNAPSHOT_UV_NAME])
        mesh.uv_layers.active = mesh.uv_layers[uv_name]

    material = bpy.data.materials.new(f"M_{label}")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    bsdf = _principled(material)
    source_bsdf = next((b for b in (_principled(m) for m in sources) if b), None)
    if source_bsdf:
        for channel in ("Metallic", "Roughness"):
            bsdf.inputs[channel].default_value = source_bsdf.inputs[channel].default_value
    for row, (channel, image) in enumerate(images.items()):
        texture = nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.location = (bsdf.location.x - 600, bsdf.location.y - 280 * row)
        if channel == "Normal":
            normal = nodes.new("ShaderNodeNormalMap")
            normal.uv_map = uv_name
            normal.location = (bsdf.location.x - 250, texture.location.y)
            links.new(texture.outputs["Color"], normal.inputs["Color"])
            links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
        else:
            links.new(texture.outputs["Color"], bsdf.inputs[channel])
        if channel == "Base Color":
            nodes.active = texture  # Texture Paint / UV editor target

    # An empty slot list would otherwise hand the new material to every face.
    if not mesh.materials:
        mesh.materials.append(None)
    mesh.materials.append(material)
    slot = len(mesh.materials) - 1
    for index in face_ids:
        mesh.polygons[index].material_index = slot
    obj.active_material_index = slot
    return material, images


class MESH_OT_faces_to_new_texture(Operator):
    """Give the selected faces their own material and texture, re-unwrapped to fill it"""

    bl_idname = "mesh.faces_to_new_texture"
    bl_label = "Selected Faces -> New Texture"
    bl_options = {"REGISTER", "UNDO"}

    method: EnumProperty(
        name="Unwrap",
        items=[
            ("AUTO", "Auto", "Angle Based if the selection has seams, otherwise Smart UV"),
            ("SMART", "Smart UV", ""),
            ("ANGLE_BASED", "Angle Based", ""),
            ("CONFORMAL", "Conformal", ""),
        ],
        default="AUTO",
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        obj = context.active_object
        settings = context.scene.seam_autobake_settings
        if obj.data.users > 1:
            self.report({"ERROR"}, "This mesh is shared by several objects. Make it single-user first.")
            return {"CANCELLED"}
        others = [o for o in context.objects_in_mode_unique_data if o != obj]
        bpy.ops.object.mode_set(mode="OBJECT")
        try:
            material, images = _split_faces_to_texture(
                context,
                obj,
                int(settings.atlas_size),
                self.method,
                settings.uv_margin,
                settings.bake_margin,
            )
        except (ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            for other in others:
                other.select_set(True)
            if obj.mode != "EDIT":
                bpy.ops.object.mode_set(mode="EDIT")
        base = images.get("Base Color")
        for area in context.screen.areas if context.screen else ():
            if area.type == "IMAGE_EDITOR" and base:
                area.spaces.active.image = base
        self.report({"INFO"}, f"Made '{material.name}' with {len(images)} texture(s) for the selected faces.")
        return {"FINISHED"}


# --- Several objects -> one UV space ----------------------------------------

SHARED_UV_NAME = "UV_Shared"


def _has_image_texture(obj):
    return any(
        node.type == "TEX_IMAGE" and node.image is not None
        for mat in obj.data.materials
        if mat and mat.use_nodes
        for node in mat.node_tree.nodes
    )


class OBJECT_OT_unwrap_selected_together(Operator):
    """Unwrap every selected mesh with one method and pack them into one shared UV square"""

    bl_idname = "object.unwrap_selected_together"
    bl_label = "Unwrap Selected Together"
    bl_options = {"REGISTER", "UNDO"}

    method: EnumProperty(
        name="Unwrap",
        items=[
            ("SMART", "Smart UV", "Automatic cuts"),
            ("ANGLE_BASED", "Angle Based", "Uses your seams"),
            ("CONFORMAL", "Conformal", "Uses your seams"),
        ],
        default="SMART",
    )

    def execute(self, context):
        objs, seen = [], set()
        for obj in context.selected_objects:
            if obj.type == "MESH" and obj.data.polygons and obj.data not in seen:
                seen.add(obj.data)
                objs.append(obj)
        if len(objs) < 2:
            self.report({"ERROR"}, "Select 2 or more mesh objects.")
            return {"CANCELLED"}

        margin = context.scene.seam_autobake_settings.uv_margin
        start_mode = context.mode
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if context.view_layer.objects.active not in objs:
            context.view_layer.objects.active = objs[0]

        kept = []
        for obj in objs:
            layers = obj.data.uv_layers
            # Textured meshes keep their old layout, so nothing on screen breaks.
            if _has_image_texture(obj) and layers:
                layer = layers.get(SHARED_UV_NAME) or layers.new(name=SHARED_UV_NAME)
                kept.append(obj.name)
            else:
                layer = layers.active or layers.new(name="UVMap")
            layers.active = layer

        # Unwrap with object scale baked into temporary mesh copies, so one texel
        # covers the same world size on every object.
        originals = [(obj, obj.data, obj.scale.copy()) for obj in objs]
        try:
            for obj, mesh, scale in originals:
                temp = mesh.copy()
                temp.transform(Matrix.Diagonal((*scale, 1.0)), shape_keys=True)
                obj.data = temp
                obj.scale = (1.0, 1.0, 1.0)
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.reveal()
            bpy.ops.mesh.select_all(action="SELECT")
            if self.method == "SMART":
                bpy.ops.uv.smart_project(angle_limit=1.15192, island_margin=margin)
            else:
                bpy.ops.uv.unwrap(method=self.method, margin=margin)
            bpy.ops.uv.select_all(action="SELECT")
            bpy.ops.uv.average_islands_scale()
            bpy.ops.uv.pack_islands(margin=margin, rotate=True, scale=True)
            bpy.ops.object.mode_set(mode="OBJECT")
            for obj, mesh, _scale in originals:
                source = obj.data.uv_layers.active
                target = mesh.uv_layers[source.name]
                for new, old in zip(source.data, target.data):
                    old.uv = new.uv.copy()
        finally:
            if context.object and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            for obj, mesh, scale in originals:
                temp = obj.data
                obj.data = mesh
                obj.scale = scale
                if temp != mesh:
                    bpy.data.meshes.remove(temp)

        if start_mode == "EDIT_MESH":
            bpy.ops.object.mode_set(mode="EDIT")
        message = f"Unwrapped {len(objs)} objects into one UV square."
        if kept:
            message += f" Textured objects got a new '{SHARED_UV_NAME}' map; old textures are unchanged."
        self.report({"INFO"}, message)
        return {"FINISHED"}


def _draw_uv_menu(self, context):
    self.layout.separator()
    self.layout.operator(MESH_OT_faces_to_new_texture.bl_idname)
    self.layout.operator(OBJECT_OT_unwrap_selected_together.bl_idname)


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

        sel_meshes = [o for o in context.selected_objects if o.type == "MESH" and o.data.uv_layers]
        row_atlas = layout.row()
        row_atlas.scale_y = 1.25
        row_atlas.enabled = len(sel_meshes) >= 2
        row_atlas.operator(
            OBJECT_OT_pack_shared_atlas.bl_idname,
            text=f"Pack {len(sel_meshes)} -> 1 Atlas",
            icon="UV_ISLANDSEL",
        )

        layout.separator()
        col = layout.column(align=True)
        col.operator(OBJECT_OT_unwrap_selected_together.bl_idname, text="선택 오브젝트 함께 펴기", icon="UV")
        col.operator(MESH_OT_faces_to_new_texture.bl_idname, text="선택 면 → 새 텍스처", icon="FACESEL")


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
        col.prop(settings, "atlas_size", text="Atlas Size")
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
    OBJECT_OT_pack_shared_atlas,
    MESH_OT_faces_to_new_texture,
    OBJECT_OT_unwrap_selected_together,
    VIEW3D_PT_seam_autobake,
    VIEW3D_PT_seam_autobake_advanced,
)


addon_keymaps = []


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.seam_autobake_settings = bpy.props.PointerProperty(type=SeamAutoBakeSettings)
    bpy.types.IMAGE_MT_uvs.append(_draw_uv_menu)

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
    bpy.types.IMAGE_MT_uvs.remove(_draw_uv_menu)
    del bpy.types.Scene.seam_autobake_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
