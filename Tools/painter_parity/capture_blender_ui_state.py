"""Capture Blender's live UI structure as compact JSON for Painter parity reviews.

Interactive use:
    blender --python capture_blender_ui_state.py -- //ui_state.json
Machine-readable stdout:
    blender --background --python capture_blender_ui_state.py -- --stdout

The report complements screenshots with editor types, normalized area geometry,
visible editor-specific settings, and Painter map/channel selections. It avoids
object data, file contents, and user-specific paths.
"""
import json
import sys
from pathlib import Path

import bpy


def _safe_attr(value, name, default=None):
    try:
        result = getattr(value, name)
        if isinstance(result, (str, int, float, bool)) or result is None:
            return result
        return str(result)
    except Exception:
        return default


def _area_settings(area):
    space = area.spaces.active
    data = {
        "type": area.type,
        "ui_type": _safe_attr(area, "ui_type"),
    }
    tools = getattr(space, "tools", None)
    active_tool = getattr(tools, "active", None) if tools is not None else None
    if active_tool is not None:
        data["active_tool"] = _safe_attr(active_tool, "idname")
    if area.type == "VIEW_3D":
        data.update({
            "shading": _safe_attr(getattr(space, "shading", None), "type"),
            "view_perspective": _safe_attr(getattr(space, "region_3d", None), "view_perspective"),
            "show_region_toolbar": _safe_attr(space, "show_region_toolbar"),
            "show_region_ui": _safe_attr(space, "show_region_ui"),
            "show_asset_shelf": _safe_attr(space, "show_region_asset_shelf"),
        })
    elif area.type == "IMAGE_EDITOR":
        image = getattr(space, "image", None)
        data.update({
            "ui_mode": _safe_attr(space, "ui_mode"),
            "display_channels": _safe_attr(space, "display_channels"),
            "image": getattr(image, "name", None),
            "image_size": list(image.size) if image is not None else None,
        })
    elif area.type == "NODE_EDITOR":
        data.update({
            "tree_type": _safe_attr(space, "tree_type"),
            "shader_type": _safe_attr(space, "shader_type"),
        })
    elif area.type == "PROPERTIES":
        data["context"] = _safe_attr(space, "context")
    elif area.type == "FILE_BROWSER":
        params = getattr(space, "params", None)
        data.update({
            "browse_mode": _safe_attr(params, "browse_mode"),
            "display_type": _safe_attr(params, "display_type"),
            "asset_library_ref": _safe_attr(params, "asset_library_ref"),
            "asset_library_reference": _safe_attr(params, "asset_library_reference"),
        })
    elif area.type == "DOPESHEET_EDITOR":
        data["mode"] = _safe_attr(space, "mode")
    return data


def _window_report(window, index):
    screen = window.screen
    width = max(1, int(_safe_attr(window, "width", 1) or 1))
    height = max(1, int(_safe_attr(window, "height", 1) or 1))
    areas = []
    for area in screen.areas:
        x, y, w, h = int(area.x), int(area.y), int(area.width), int(area.height)
        regions = []
        for region in area.regions:
            rx, ry = int(region.x), int(region.y)
            rw, rh = int(region.width), int(region.height)
            regions.append({
                "type": region.type,
                "visible": bool(rw and rh),
                "geometry_px": {"x": rx, "y": ry, "width": rw, "height": rh},
                "geometry_normalized": {
                    "x": round(rx / width, 5),
                    "y": round(ry / height, 5),
                    "width": round(rw / width, 5),
                    "height": round(rh / height, 5),
                },
            })
        areas.append({
            **_area_settings(area),
            "geometry_px": {"x": x, "y": y, "width": w, "height": h},
            "geometry_normalized": {
                "x": round(x / width, 5),
                "y": round(y / height, 5),
                "width": round(w / width, 5),
                "height": round(h / height, 5),
            },
            "regions": regions,
        })
    return {
        "index": index,
        "workspace": getattr(window.workspace, "name", None),
        "screen": getattr(screen, "name", None),
        "window_size_px": {"width": width, "height": height},
        "areas": areas,
    }


def _scene_report(scene):
    active = bpy.context.view_layer.objects.active
    report = {
        "active_object": getattr(active, "name", None),
        "selected_object_count": len(bpy.context.selected_objects),
    }
    for key in (
        "substance_painter_mode",
        "substance_view_mode",
        "substance_2d_channel",
        "substance_2d_baked_map",
    ):
        if hasattr(scene, key):
            report[key] = _safe_attr(scene, key)
    painter = getattr(scene, "open_painter", None)
    if painter is not None:
        for key in ("active_texture_set", "display_channel"):
            if hasattr(painter, key):
                report["open_painter_" + key] = _safe_attr(painter, key)
        try:
            index = int(painter.active_texture_set)
            report["open_painter_active_texture_set_name"] = painter.texture_sets[index].name
        except Exception:
            report["open_painter_active_texture_set_name"] = None
    return report


def _output_path():
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    if "--stdout" in args:
        return None
    if args:
        path_args = [arg for arg in args if not arg.startswith("--")]
        if path_args:
            return Path(bpy.path.abspath(path_args[0]))
    return Path(bpy.path.abspath("//atlas_ui_state.json"))


def main():
    scene = bpy.context.scene
    payload = {
        "schema": "atlas-blender-ui-state/v1",
        "blender_version": bpy.app.version_string,
        "scene": _scene_report(scene),
        "windows": [
            _window_report(window, index)
            for index, window in enumerate(bpy.context.window_manager.windows)
        ],
    }
    encoded = json.dumps(payload, indent=2, ensure_ascii=False)
    destination = _output_path()
    if destination is None:
        print("ATLAS_UI_STATE_JSON_BEGIN")
        print(encoded)
        print("ATLAS_UI_STATE_JSON_END")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(encoded + "\n", encoding="utf-8")
        print("ATLAS_UI_STATE_WRITTEN", str(destination), "windows", len(payload["windows"]))


if __name__ == "__main__":
    main()
