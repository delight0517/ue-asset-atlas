bl_info = {
    "name": "Blend File Drop to Collection",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 1, 0),
    "location": "3D Viewport Drag-and-Drop (.blend) / File > Import",
    "description": "Drag & drop any .blend file onto the 3D Viewport to append all objects inside one clean Collection folder",
    "category": "Import-Export",
}

import os
import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import FileHandler, Operator


class WM_OT_import_blend_to_collection(Operator):
    """Append all objects from a .blend file into a single new Collection folder"""

    bl_idname = "wm.import_blend_to_collection"
    bl_label = "Append .blend Objects into Collection"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    include_cameras_lights: BoolProperty(
        name="Include Cameras & Lights",
        default=False,
        description="Also append Camera and Light objects from the dropped .blend file",
    )

    def invoke(self, context, event):
        if self.filepath:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        path = bpy.path.abspath(self.filepath)
        if not path or not os.path.isfile(path) or not path.lower().endswith(".blend"):
            self.report({"ERROR"}, "Select a valid .blend file.")
            return {"CANCELLED"}

        if bpy.data.filepath and os.path.normcase(os.path.abspath(bpy.data.filepath)) == os.path.normcase(os.path.abspath(path)):
            self.report({"WARNING"}, "Cannot import the currently open .blend file into itself.")
            return {"CANCELLED"}

        col_name = os.path.splitext(os.path.basename(path))[0] or "ImportedBlend"
        target_col = bpy.data.collections.new(col_name)
        context.scene.collection.children.link(target_col)

        with bpy.data.libraries.load(path, link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)

        bpy.ops.object.select_all(False, action="DESELECT")
        imported = []
        for obj in data_to.objects:
            if obj is None:
                continue
            if not self.include_cameras_lights and obj.type in {"CAMERA", "LIGHT"}:
                bpy.data.objects.remove(obj, do_unlink=True)
                continue
            target_col.objects.link(obj)
            obj.select_set(True)
            imported.append(obj)

        if imported:
            first_mesh = next((o for o in imported if o.type == "MESH"), imported[0])
            context.view_layer.objects.active = first_mesh

        self.report(
            {"INFO"},
            f"Imported {len(imported)} object(s) from '{os.path.basename(path)}' into Collection '{target_col.name}'.",
        )
        return {"FINISHED"}


class FILEHANDLER_FH_blend_drop_collection(FileHandler):
    bl_idname = "FILEHANDLER_FH_blend_drop_collection"
    bl_label = "Append All Objects into Collection (.blend)"
    bl_import_operator = "wm.import_blend_to_collection"
    bl_file_extensions = ".blend"

    @classmethod
    def poll_drop(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"


def menu_func_import(self, context):
    self.layout.operator(WM_OT_import_blend_to_collection.bl_idname, text="Append .blend into Collection (.blend)")


classes = (WM_OT_import_blend_to_collection, FILEHANDLER_FH_blend_drop_collection)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
