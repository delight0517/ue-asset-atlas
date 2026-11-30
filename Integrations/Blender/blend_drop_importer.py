bl_info = {
    "name": "Blend File Drop to Collection",
    "author": "UE Asset Atlas",
    "version": (1, 1, 0),
    "blender": (4, 1, 0),
    "location": "3D Viewport Drag-and-Drop (.blend) / File > Import",
    "description": "Drag & drop any .blend file to append its exact Collection hierarchy, names, and modifiers",
    "category": "Import-Export",
}

import os
import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import FileHandler, Operator


def _collect_all_objects(col, out_set):
    for obj in col.objects:
        out_set.add(obj)
    for child in col.children:
        _collect_all_objects(child, out_set)


def _prune_cameras_lights(col):
    for obj in list(col.objects):
        if obj.type in {"CAMERA", "LIGHT"}:
            col.objects.unlink(obj)
            if obj.users == 0:
                bpy.data.objects.remove(obj)
    for child in list(col.children):
        _prune_cameras_lights(child)


class WM_OT_import_blend_to_collection(Operator):
    """Append a .blend file preserving its exact Collection hierarchy, names, and modifiers"""

    bl_idname = "wm.import_blend_to_collection"
    bl_label = "Append .blend Objects into Collection"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    include_cameras_lights: BoolProperty(
        name="Include Cameras & Lights",
        default=False,
        description="Also keep Camera and Light objects from the dropped .blend file",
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
        wrapper_col = bpy.data.collections.new(col_name)
        context.scene.collection.children.link(wrapper_col)

        before_scenes = set(bpy.data.scenes.keys())
        with bpy.data.libraries.load(path, link=False) as (data_from, data_to):
            data_to.scenes = list(data_from.scenes)

        new_scenes = [s for s in data_to.scenes if s is not None and s.name not in before_scenes]
        imported_objs = set()

        for src_scene in new_scenes:
            src_root = src_scene.collection
            # Preserve exact nested sub-collections & names
            for child_col in list(src_root.children):
                src_root.children.unlink(child_col)
                wrapper_col.children.link(child_col)
                _collect_all_objects(child_col, imported_objs)

            # Preserve any root-level objects in the source Scene Collection
            for obj in list(src_root.objects):
                src_root.objects.unlink(obj)
                wrapper_col.objects.link(obj)
                imported_objs.add(obj)

            bpy.data.scenes.remove(src_scene, do_unlink=True)

        if not self.include_cameras_lights:
            _prune_cameras_lights(wrapper_col)

        imported_objs = set()
        _collect_all_objects(wrapper_col, imported_objs)

        bpy.ops.object.select_all(False, action="DESELECT")
        obj_list = list(imported_objs)
        for obj in obj_list:
            obj.select_set(True)

        if obj_list:
            first_mesh = next((o for o in obj_list if o.type == "MESH"), obj_list[0])
            context.view_layer.objects.active = first_mesh

        self.report(
            {"INFO"},
            f"Imported '{os.path.basename(path)}' into '{wrapper_col.name}' ({len(wrapper_col.children)} folder(s), {len(obj_list)} object(s)).",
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
