from __future__ import annotations

bl_info = {
    "name": "Atlas Auto UV (Texture Guided)",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Atlas > Auto UV",
    "description": "Unwrap one mesh for a supplied texture, preserve old UVs, pack islands, and preview the image",
    "category": "UV",
}

import math
import os

from mathutils import Matrix

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup


def _unique_uv_name(mesh, base="AtlasUV"):
    if mesh.uv_layers.get(base) is None:
        return base
    index = 2
    while mesh.uv_layers.get(f"{base}_{index:02d}") is not None:
        index += 1
    return f"{base}_{index:02d}"


def _resolve_image(image_path):
    path = bpy.path.abspath(image_path).strip()
    if not path or not os.path.isfile(path):
        raise ValueError("Texture image file was not found. Choose an existing PNG/JPEG/TIFF image.")
    image = bpy.data.images.load(path, check_existing=True)
    width, height = int(image.size[0]), int(image.size[1])
    if width < 1 or height < 1:
        raise ValueError("Blender could not read the image dimensions.")
    return image, path, width, height


def _set_uv_editor_image(image):
    screens = []
    uv_screen = bpy.data.screens.get("UV Editing")
    if uv_screen is not None:
        screens.append(uv_screen)
    wm = getattr(bpy.context, "window_manager", None)
    if wm is not None:
        for window in wm.windows:
            screen = getattr(window, "screen", None)
            if screen is not None and screen not in screens:
                screens.append(screen)

    changed = 0
    for screen in screens:
        for area in screen.areas:
            if area.type == "IMAGE_EDITOR" and (screen.name == "UV Editing" or area == getattr(bpy.context, "area", None)):
                area.spaces.active.image = image
                area.tag_redraw()
                changed += 1
    return changed

def _connect_image_to_active_material(obj, image):
    mesh = obj.data
    slot_index = int(obj.active_material_index)
    old_material = obj.active_material
    appended_slot_index = -1
    created_material = old_material.copy() if old_material else bpy.data.materials.new(
        name=f"AtlasUV_{obj.name}_{image.name}"
    )
    try:
        created_material.name = f"AtlasUV_{obj.name}_{image.name}"
        created_material.use_nodes = True
        nodes = created_material.node_tree.nodes
        links = created_material.node_tree.links
        bsdf = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        color_input = bsdf.inputs.get("Base Color")
        if color_input is None:
            raise RuntimeError("This Blender version has no Principled Base Color input.")
        for link in list(color_input.links):
            links.remove(link)
        texture = nodes.new("ShaderNodeTexImage")
        texture.name = "Atlas Auto UV Texture"
        texture.label = "Atlas Auto UV Texture"
        texture.image = image
        texture.location = (bsdf.location.x - 280.0, bsdf.location.y)
        links.new(texture.outputs["Color"], color_input)

        if old_material is not None and 0 <= slot_index < len(obj.material_slots):
            obj.material_slots[slot_index].material = created_material
        else:
            mesh.materials.append(created_material)
            appended_slot_index = len(mesh.materials) - 1
            obj.active_material_index = appended_slot_index
        return created_material, old_material, slot_index, appended_slot_index
    except Exception:
        if created_material.users == 0:
            bpy.data.materials.remove(created_material)
        raise


def _restore_material(obj, new_material, old_material, old_slot_index, appended_slot_index):
    if old_material is not None and 0 <= old_slot_index < len(obj.material_slots):
        obj.material_slots[old_slot_index].material = old_material
        obj.active_material_index = old_slot_index
    elif appended_slot_index >= 0 and appended_slot_index < len(obj.data.materials):
        obj.data.materials.pop(index=appended_slot_index)
    if new_material is not None and new_material.users == 0:
        bpy.data.materials.remove(new_material)

def apply_texture_guided_uv(
    obj,
    image_path,
    method="AUTO",
    angle_limit_degrees=66.0,
    margin_pixels=8,
    assign_material=True,
):
    """Unwrap a temporary scale-correct mesh copy and commit only the new UV coordinates."""
    if obj is None or obj.type != "MESH" or obj.data is None:
        raise ValueError("Choose one mesh object.")
    if obj.mode != "OBJECT":
        raise ValueError("Switch the selected mesh to Object Mode before unwrapping.")
    if not obj.data.polygons:
        raise ValueError("The mesh has no faces to unwrap.")
    method = str(method).upper()
    if method not in {"AUTO", "SMART", "ANGLE", "CONFORMAL"}:
        raise ValueError("method must be AUTO, SMART, ANGLE, or CONFORMAL.")
    if not 1.0 <= float(angle_limit_degrees) <= 89.0:
        raise ValueError("The Smart UV angle must be between 1 and 89 degrees.")
    if not 0 <= int(margin_pixels) <= 128:
        raise ValueError("UV margin must be between 0 and 128 pixels.")

    image, resolved_path, image_width, image_height = _resolve_image(image_path)
    source_mesh = obj.data
    original_scale = obj.scale.copy()
    previous_active_index = source_mesh.uv_layers.active_index
    previous_selected = list(bpy.context.selected_objects)
    previous_active = bpy.context.view_layer.objects.active
    working_mesh = None
    working_uv = None
    committed_uv = None
    uv_name = None
    created_material = None
    old_material = None
    old_slot_index = int(obj.active_material_index)
    appended_slot_index = -1
    material_changed = False
    original_mode = obj.mode
    chosen_method = method

    try:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj

        # Unwrap with the object's non-uniform scale baked only into a temporary mesh copy.
        # This makes angle and texel-density calculations match the visible proportions,
        # without changing the user's original mesh vertices or object scale.
        working_mesh = source_mesh.copy()
        scale_matrix = Matrix.Diagonal((original_scale.x, original_scale.y, original_scale.z, 1.0))
        working_mesh.transform(scale_matrix, shape_keys=True)
        obj.data = working_mesh
        obj.scale = (1.0, 1.0, 1.0)

        working_uv = working_mesh.uv_layers.new(name=_unique_uv_name(working_mesh), do_init=False)
        uv_name = str(working_uv.name)
        working_mesh.uv_layers.active_index = len(working_mesh.uv_layers) - 1

        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")

        has_seams = any(edge.use_seam for edge in working_mesh.edges)
        if chosen_method == "AUTO":
            chosen_method = "ANGLE" if has_seams else "SMART"

        if chosen_method == "SMART":
            bpy.ops.uv.smart_project(
                angle_limit=math.radians(float(angle_limit_degrees)),
                island_margin=0.0,
                correct_aspect=False,
                scale_to_bounds=False,
            )
        else:
            unwrap_method = "ANGLE_BASED" if chosen_method == "ANGLE" else "CONFORMAL"
            bpy.ops.uv.unwrap(method=unwrap_method, margin=0.0, correct_aspect=False)

        bpy.ops.object.mode_set(mode="OBJECT")
        working_uv = working_mesh.uv_layers.get(uv_name)
        if working_uv is None:
            raise RuntimeError("Blender lost the new UV layer during unwrap.")

        # UV coordinates are normalized to image width/height. Compensate U before packing
        # so a non-square image does not stretch the mesh's geometric proportions.
        uv_aspect_u = float(image_height) / float(image_width)
        u_values = [float(loop.uv.x) for loop in working_uv.data]
        if u_values:
            center_u = (min(u_values) + max(u_values)) * 0.5
            for loop in working_uv.data:
                loop.uv.x = (float(loop.uv.x) - center_u) * uv_aspect_u + center_u

        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.uv.average_islands_scale()
        margin_fraction = float(margin_pixels) / float(min(image_width, image_height))
        bpy.ops.uv.pack_islands(
            rotate=True,
            scale=True,
            merge_overlap=False,
            margin_method="FRACTION",
            margin=margin_fraction,
            shape_method="CONCAVE",
        )
        bpy.ops.object.mode_set(mode="OBJECT")

        working_uv = working_mesh.uv_layers.get(uv_name)
        if working_uv is None:
            raise RuntimeError("Blender lost the new UV layer during packing.")
        out_of_bounds = [
            (float(loop.uv.x), float(loop.uv.y))
            for loop in working_uv.data
            if loop.uv.x < -0.0001 or loop.uv.x > 1.0001 or loop.uv.y < -0.0001 or loop.uv.y > 1.0001
        ]
        if out_of_bounds:
            raise RuntimeError("UV packing placed coordinates outside the 0–1 image tile.")

        uv_coordinates = [loop.uv.copy() for loop in working_uv.data]
        obj.data = source_mesh
        obj.scale = original_scale
        bpy.context.view_layer.update()
        if len(uv_coordinates) != len(source_mesh.loops):
            raise RuntimeError("The temporary unwrap no longer matches the source mesh loops.")
        committed_uv = source_mesh.uv_layers.new(name=uv_name, do_init=False)
        for source_loop, uv in zip(committed_uv.data, uv_coordinates):
            source_loop.uv = uv
        source_mesh.uv_layers.active_index = len(source_mesh.uv_layers) - 1
        if working_mesh.users == 0:
            bpy.data.meshes.remove(working_mesh)
        working_mesh = None

        if assign_material:
            created_material, old_material, old_slot_index, appended_slot_index = _connect_image_to_active_material(obj, image)
            material_changed = True

        editor_count = _set_uv_editor_image(image)
        return {
            "status": "success",
            "object": obj.name,
            "uv_map": uv_name,
            "method": chosen_method,
            "used_existing_seams": bool(has_seams and chosen_method == "ANGLE"),
            "image": resolved_path,
            "image_size": [image_width, image_height],
            "margin_pixels": int(margin_pixels),
            "image_aspect_corrected": True,
            "object_scale_accounted": True,
            "material": created_material.name if created_material else None,
            "uv_editor_backgrounds_set": editor_count,
            "previous_uv_maps_preserved": len(source_mesh.uv_layers) > 1,
            "faces_unwrapped": len(source_mesh.polygons),
        }
    except Exception:
        try:
            if obj.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        if obj.data != source_mesh:
            obj.data = source_mesh
        obj.scale = original_scale
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
        if material_changed:
            _restore_material(obj, created_material, old_material, old_slot_index, appended_slot_index)
        source_candidate = source_mesh.uv_layers.get(uv_name) if uv_name else None
        if source_candidate is not None:
            source_mesh.uv_layers.remove(source_candidate)
        source_mesh.uv_layers.active_index = min(previous_active_index, max(0, len(source_mesh.uv_layers) - 1))
        if working_mesh is not None and working_mesh.users == 0:
            bpy.data.meshes.remove(working_mesh)
        raise
    finally:
        try:
            if obj.mode != original_mode:
                bpy.ops.object.mode_set(mode=original_mode)
        except Exception:
            pass
        try:
            bpy.ops.object.select_all(action="DESELECT")
            for selected in previous_selected:
                if bpy.data.objects.get(selected.name) is not None:
                    selected.select_set(True)
            bpy.context.view_layer.objects.active = previous_active if previous_active and bpy.data.objects.get(previous_active.name) is not None else obj
        except Exception:
            pass


class AtlasAutoUVSettings(PropertyGroup):
    texture_path: StringProperty(
        name="Texture Image",
        subtype="FILE_PATH",
        description="Select the color texture that will appear behind UVs and be assigned to the active material",
    )
    method: EnumProperty(
        name="Unwrap",
        items=[
            ("AUTO", "Auto", "Use Angle Based when mesh seams exist; otherwise use Smart UV Project"),
            ("SMART", "Smart UV", "Automatically split and pack a general-purpose UV layout"),
            ("ANGLE", "Angle Based", "Use authored edge seams; organic meshes usually need good seam placement"),
            ("CONFORMAL", "Conformal", "Use conformal unwrap with authored edge seams"),
        ],
        default="AUTO",
    )
    angle_limit_degrees: FloatProperty(
        name="Smart Angle",
        default=66.0,
        min=1.0,
        max=89.0,
        precision=1,
        description="Angle threshold for Blender Smart UV Project",
    )
    margin_pixels: IntProperty(
        name="Island Margin (px)",
        default=8,
        min=0,
        max=128,
        description="Requested padding between UV islands, converted using the shorter image dimension",
    )
    assign_material: BoolProperty(
        name="Connect Image to Material",
        default=True,
        description="Create a material copy before connecting the image so the original material remains recoverable",
    )


class ATLASUV_OT_unwrap(Operator):
    bl_idname = "atlas_auto_uv.unwrap"
    bl_label = "Unwrap for This Texture"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.atlas_auto_uv_settings
        obj = context.view_layer.objects.active
        try:
            result = apply_texture_guided_uv(
                obj,
                settings.texture_path,
                settings.method,
                settings.angle_limit_degrees,
                settings.margin_pixels,
                settings.assign_material,
            )
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Created {result['uv_map']} with {result['method']} UVs for {os.path.basename(result['image'])}. Previous UV maps were kept.")
        return {"FINISHED"}


class ATLASUV_OT_recalc_outside_and_flip(Operator):
    bl_idname = "atlas_auto_uv.recalc_outside_and_flip"
    bl_label = "Recalculate Outside + Flip"
    bl_description = "Recalculate normals outside (Shift+N) and immediately flip selected faces"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.type != "MESH" or context.mode != "EDIT_MESH":
            self.report({"WARNING"}, "Edit Mode에서 메시 오브젝트를 선택한 상태로 실행하세요.")
            return {"CANCELLED"}
        try:
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.mesh.flip_normals()
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Recalculate Outside + Flip applied.")
        return {"FINISHED"}


class VIEW3D_PT_atlas_auto_uv(Panel):
    bl_label = "Atlas Auto UV"
    bl_idname = "VIEW3D_PT_atlas_auto_uv"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Atlas"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.atlas_auto_uv_settings
        layout.label(text="Image-guided UV unwrap", icon="UV")
        layout.prop(settings, "texture_path")
        layout.prop(settings, "method")
        if settings.method == "SMART":
            layout.prop(settings, "angle_limit_degrees")
        layout.prop(settings, "margin_pixels")
        layout.prop(settings, "assign_material")
        layout.operator(ATLASUV_OT_unwrap.bl_idname, icon="UV")

        obj = context.view_layer.objects.active
        if obj and obj.type == "MESH":
            layout.label(text=f"Mesh proportions: {obj.dimensions.x:.3f} × {obj.dimensions.y:.3f} × {obj.dimensions.z:.3f}")
        layout.label(text="Auto uses seams when present; otherwise Smart UV.")

        box = layout.box()
        box.label(text="Normals / Face Orientation", icon="NORMALS_FACE")
        space = context.space_data
        if space and space.type == "VIEW_3D" and hasattr(space, "overlay"):
            box.prop(
                space.overlay,
                "show_face_orientation",
                text="Show Face Orientation",
                toggle=True,
                icon="NORMALS_FACE",
            )
        box.operator(ATLASUV_OT_recalc_outside_and_flip.bl_idname, icon="FILE_REFRESH")


CLASSES = (
    AtlasAutoUVSettings,
    ATLASUV_OT_unwrap,
    ATLASUV_OT_recalc_outside_and_flip,
    VIEW3D_PT_atlas_auto_uv,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.atlas_auto_uv_settings = PointerProperty(type=AtlasAutoUVSettings)


def unregister():
    if hasattr(bpy.types.Scene, "atlas_auto_uv_settings"):
        del bpy.types.Scene.atlas_auto_uv_settings
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass


if __name__ == "__main__":
    register()
