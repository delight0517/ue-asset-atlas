bl_info = {
    "name": "Blender to Substance Painter Auto-Reimport",
    "author": "Antigravity",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar (N) > SP Link",
    "description": "Export FBX and automatically save + reload mesh in Substance 3D Painter",
    "category": "Import-Export",
}

import json
import os
import tempfile
import time
import bpy
from bpy.props import BoolProperty, StringProperty

TRIGGER_FILE = os.path.join(tempfile.gettempdir(), "sp_reimport_trigger.json")


def _default_fbx_path():
    if bpy.data.filepath:
        base = os.path.splitext(bpy.data.filepath)[0]
        return base + "_sp.fbx"
    return os.path.join(tempfile.gettempdir(), "blender_to_sp_export.fbx")


class EXPORT_OT_to_substance_painter(bpy.types.Operator):
    bl_idname = "export.to_substance_painter"
    bl_label = "Export & Update Painter"
    bl_description = "Export FBX and tell Substance 3D Painter to save and reload the mesh"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        raw_path = scene.sp_link_fbx_path.strip() or _default_fbx_path()
        fbx_path = bpy.path.abspath(raw_path)

        if not fbx_path.lower().endswith(".fbx"):
            fbx_path += ".fbx"

        os.makedirs(os.path.dirname(fbx_path), exist_ok=True)

        if scene.sp_link_selected_only and not context.selected_objects:
            self.report({"WARNING"}, "No objects selected! Select a mesh or uncheck 'Selected Only'.")
            return {"CANCELLED"}

        bpy.ops.export_scene.fbx(
            filepath=fbx_path,
            use_selection=scene.sp_link_selected_only,
            apply_unit_scale=True,
            apply_scale_options="FBX_SCALE_NONE",
            use_mesh_modifiers=True,
            mesh_smooth_type="FACE",
            use_tspace=True,
            add_leaf_bones=False,
        )

        payload = {
            "fbx_path": os.path.abspath(fbx_path),
            "timestamp": time.time(),
        }
        with open(TRIGGER_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f)

        self.report({"INFO"}, f"Exported & triggered Substance Painter: {os.path.basename(fbx_path)}")
        return {"FINISHED"}


class VIEW3D_PT_sp_link(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SP Link"
    bl_label = "Substance Painter Link"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        layout.prop(scene, "sp_link_fbx_path", text="FBX Path")
        layout.prop(scene, "sp_link_selected_only", text="Selected Only")
        layout.separator()
        row = layout.row()
        row.scale_y = 1.5
        row.operator("export.to_substance_painter", icon="EXPORT")


def register():
    bpy.types.Scene.sp_link_fbx_path = StringProperty(
        name="FBX Path",
        description="Target FBX path for Substance 3D Painter",
        default="",
        subtype="FILE_PATH",
    )
    bpy.types.Scene.sp_link_selected_only = BoolProperty(
        name="Selected Only",
        description="Export only selected objects",
        default=True,
    )
    bpy.utils.register_class(EXPORT_OT_to_substance_painter)
    bpy.utils.register_class(VIEW3D_PT_sp_link)


def unregister():
    bpy.utils.unregister_class(VIEW3D_PT_sp_link)
    bpy.utils.unregister_class(EXPORT_OT_to_substance_painter)
    del bpy.types.Scene.sp_link_selected_only
    del bpy.types.Scene.sp_link_fbx_path


if __name__ == "__main__":
    register()
