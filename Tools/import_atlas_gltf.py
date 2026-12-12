"""Import an Atlas GLB into Unreal with its materials already wired.

Runs inside Unreal's Python (editor or commandlet). Unreal's built-in Interchange glTF
importer creates the material instances, sets sRGB/compression and converts the OpenGL
normal convention; this script only picks the destination, saves and writes a report.
Importing the same file to the same folder again updates the assets in place.

Environment: ATLAS_GLB (required), ATLAS_DEST (/Game/... folder), ATLAS_REPORT (json path).
"""

import json
import os
import re

import unreal


def _describe(path):
    asset = unreal.EditorAssetLibrary.load_asset(path)
    entry = {"path": path.split(".")[0], "class": asset.get_class().get_name()}
    if isinstance(asset, unreal.Texture2D):
        entry["srgb"] = bool(asset.get_editor_property("srgb"))
        entry["compression"] = str(asset.get_editor_property("compression_settings"))
        entry["flip_green"] = bool(asset.get_editor_property("flip_green_channel"))
    elif isinstance(asset, unreal.MaterialInstanceConstant):
        parent = asset.get_editor_property("parent")
        entry["parent"] = parent.get_path_name() if parent else ""
        entry["textures"] = {
            str(p.parameter_info.name): p.parameter_value.get_name()
            for p in asset.get_editor_property("texture_parameter_values")
            if p.parameter_value
        }
    elif isinstance(asset, unreal.StaticMesh):
        entry["slots"] = [
            {
                "slot": str(m.material_slot_name),
                "material": m.material_interface.get_name() if m.material_interface else "",
            }
            for m in asset.get_editor_property("static_materials")
        ]
    return entry


def import_glb(glb_path, destination=""):
    if not os.path.isfile(glb_path):
        raise RuntimeError("GLB not found: " + glb_path)
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", os.path.splitext(os.path.basename(glb_path))[0]).strip("_")
    destination = destination or "/Game/AtlasImport/" + (stem or "Asset")
    if not destination.startswith("/Game/") or ".." in destination:
        raise RuntimeError("Destination must be a /Game/ content folder: " + destination)

    task = unreal.AssetImportTask()
    task.filename = glb_path
    task.destination_path = destination
    task.automated = True
    task.replace_existing = True
    task.save = True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    library = unreal.EditorAssetLibrary
    paths = library.list_assets(destination, recursive=True, include_folder=False)
    if not paths:
        raise RuntimeError("Unreal imported nothing from " + glb_path)
    library.save_directory(destination, only_if_is_dirty=True, recursive=True)
    return {"glb": glb_path, "destination": destination, "assets": [_describe(p) for p in sorted(paths)]}


if __name__ == "__main__":
    report = import_glb(os.environ["ATLAS_GLB"], os.environ.get("ATLAS_DEST", ""))
    text = json.dumps(report, indent=2)
    if os.environ.get("ATLAS_REPORT"):
        with open(os.environ["ATLAS_REPORT"], "w", encoding="utf-8") as stream:
            stream.write(text)
    print("ATLAS_GLB_IMPORT_OK " + text)
