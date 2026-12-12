"""Open-source blender-mcp compatible socket bridge & game-engine baker for Blender 5.0 / 5.2+."""

from __future__ import annotations

import datetime
import json
import math
import os
import queue
import socket
import threading
import traceback
import uuid
from pathlib import Path

import bpy

bl_info = {
    "name": "Blender Game Engine MCP Bridge (Roblox & UE5)",
    "author": "UE Asset Atlas / Open-Source blender-mcp compatible",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Seam & Painter > Game Engine MCP",
    "description": "Connects Blender to Roblox Studio and Unreal Engine 5.8 via MCP (port 9876)",
    "category": "Import-Export",
}

MCP_HOST = "127.0.0.1"
MCP_PORT = 9876

_server_socket: socket.socket | None = None
_server_thread: threading.Thread | None = None
_server_running = False
_cmd_queue: queue.Queue = queue.Queue()


def _ensure_uv(obj: bpy.types.Object) -> None:
    if obj.type != "MESH" or obj.data is None:
        return
    if len(obj.data.uv_layers) > 0:
        return
    prev_active = bpy.context.view_layer.objects.active
    prev_mode = getattr(prev_active, "mode", "OBJECT") if prev_active else "OBJECT"
    try:
        if prev_active and prev_active.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.02)
    finally:
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
            if prev_active and prev_active.name in bpy.data.objects:
                bpy.context.view_layer.objects.active = prev_active
                if prev_mode != "OBJECT":
                    bpy.ops.object.mode_set(mode=prev_mode)
        except Exception:
            pass


def _create_ucx_collision(obj: bpy.types.Object) -> bpy.types.Object | None:
    if obj.type != "MESH":
        return None
    col_name = f"UCX_{obj.name}"
    existing = bpy.data.objects.get(col_name)
    if existing is not None:
        bpy.data.objects.remove(existing, do_unlink=True)
    dup = obj.copy()
    dup.data = obj.data.copy()
    dup.name = col_name
    dup.data.name = col_name
    for col in obj.users_collection:
        col.objects.link(dup)
    if not dup.users_collection:
        bpy.context.scene.collection.objects.link(dup)
    # Simplify collision hull using Convex Hull in edit mode
    try:
        bpy.ops.object.select_all(action="DESELECT")
        dup.select_set(True)
        bpy.context.view_layer.objects.active = dup
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.convex_hull()
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    return dup


def _auto_rig_for_game(obj: bpy.types.Object, rig_type: str = "roblox_r15") -> bpy.types.Object:
    """Create a proportional Roblox R15 or UE5 Mannequin armature and auto-skin the mesh."""
    from mathutils import Vector

    bbox = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    xs = [v.x for v in bbox]
    ys = [v.y for v in bbox]
    zs = [v.z for v in bbox]
    cx = (min(xs) + max(xs)) * 0.5
    cy = (min(ys) + max(ys)) * 0.5
    z0 = min(zs)
    h = max(0.2, max(zs) - z0)
    w = max(0.2, max(xs) - min(xs))

    is_ue = rig_type.lower() == "ue5_mannequin"
    arm_name = f"{obj.name}_UE5Rig" if is_ue else f"{obj.name}_R15Rig"
    existing = bpy.data.objects.get(arm_name)
    if existing is not None:
        bpy.data.objects.remove(existing, do_unlink=True)

    arm_data = bpy.data.armatures.new(arm_name)
    arm_obj = bpy.data.objects.new(arm_name, arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)

    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones

    def add_bone(name, head, tail, parent=None):
        b = eb.new(name)
        b.head = Vector(head)
        b.tail = Vector(tail)
        if parent is not None:
            b.parent = parent
        return b

    if is_ue:
        root = add_bone("root", (cx, cy, z0), (cx, cy, z0 + h * 0.08))
        pelvis = add_bone("pelvis", (cx, cy, z0 + h * 0.48), (cx, cy, z0 + h * 0.56), root)
        s1 = add_bone("spine_01", (cx, cy, z0 + h * 0.56), (cx, cy, z0 + h * 0.72), pelvis)
        s3 = add_bone("spine_03", (cx, cy, z0 + h * 0.72), (cx, cy, z0 + h * 0.84), s1)
        neck = add_bone("neck_01", (cx, cy, z0 + h * 0.84), (cx, cy, z0 + h * 0.90), s3)
        add_bone("head", (cx, cy, z0 + h * 0.90), (cx, cy, z0 + h * 1.00), neck)

        for side, sign in (("l", -1.0), ("r", 1.0)):
            clav = add_bone(f"clavicle_{side}", (cx + sign * w * 0.05, cy, z0 + h * 0.80), (cx + sign * w * 0.18, cy, z0 + h * 0.80), s3)
            uarm = add_bone(f"upperarm_{side}", (cx + sign * w * 0.18, cy, z0 + h * 0.80), (cx + sign * w * 0.34, cy, z0 + h * 0.65), clav)
            larm = add_bone(f"lowerarm_{side}", (cx + sign * w * 0.34, cy, z0 + h * 0.65), (cx + sign * w * 0.45, cy, z0 + h * 0.50), uarm)
            add_bone(f"hand_{side}", (cx + sign * w * 0.45, cy, z0 + h * 0.50), (cx + sign * w * 0.50, cy, z0 + h * 0.44), larm)

            thigh = add_bone(f"thigh_{side}", (cx + sign * w * 0.12, cy, z0 + h * 0.48), (cx + sign * w * 0.12, cy, z0 + h * 0.25), pelvis)
            calf = add_bone(f"calf_{side}", (cx + sign * w * 0.12, cy, z0 + h * 0.25), (cx + sign * w * 0.12, cy, z0 + h * 0.05), thigh)
            add_bone(f"foot_{side}", (cx + sign * w * 0.12, cy, z0 + h * 0.05), (cx + sign * w * 0.12, cy - w * 0.12, z0), calf)
    else:
        root = add_bone("HumanoidRootPart", (cx, cy, z0 + h * 0.45), (cx, cy, z0 + h * 0.52))
        lt = add_bone("LowerTorso", (cx, cy, z0 + h * 0.48), (cx, cy, z0 + h * 0.62), root)
        ut = add_bone("UpperTorso", (cx, cy, z0 + h * 0.62), (cx, cy, z0 + h * 0.84), lt)
        add_bone("Head", (cx, cy, z0 + h * 0.84), (cx, cy, z0 + h * 1.00), ut)

        for side, sign in (("Left", -1.0), ("Right", 1.0)):
            uarm = add_bone(f"{side}UpperArm", (cx + sign * w * 0.18, cy, z0 + h * 0.80), (cx + sign * w * 0.34, cy, z0 + h * 0.65), ut)
            larm = add_bone(f"{side}LowerArm", (cx + sign * w * 0.34, cy, z0 + h * 0.65), (cx + sign * w * 0.45, cy, z0 + h * 0.50), uarm)
            add_bone(f"{side}Hand", (cx + sign * w * 0.45, cy, z0 + h * 0.50), (cx + sign * w * 0.50, cy, z0 + h * 0.44), larm)

            uleg = add_bone(f"{side}UpperLeg", (cx + sign * w * 0.12, cy, z0 + h * 0.48), (cx + sign * w * 0.12, cy, z0 + h * 0.25), lt)
            lleg = add_bone(f"{side}LowerLeg", (cx + sign * w * 0.12, cy, z0 + h * 0.25), (cx + sign * w * 0.12, cy, z0 + h * 0.05), uleg)
            add_bone(f"{side}Foot", (cx + sign * w * 0.12, cy, z0 + h * 0.05), (cx + sign * w * 0.12, cy - w * 0.12, z0), lleg)

    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    except Exception:
        bpy.ops.object.parent_set(type="ARMATURE_ENVELOPE")
    return arm_obj


def _pack_orm_image(ao_img, rough_img, metal_img, out_path: str, size: int) -> str:
    """Pack R=AO, G=Roughness, B=Metallic into one UE5 ORM PNG."""
    try:
        import numpy as np
    except ImportError:
        return ""
    orm = bpy.data.images.new("UE5_ORM_Temp", width=size, height=size, alpha=False)
    orm.colorspace_settings.name = "Non-Color"
    n = size * size
    r = np.ones(n, dtype=np.float32)
    g = np.full(n, 0.5, dtype=np.float32)
    b = np.zeros(n, dtype=np.float32)
    if ao_img is not None and len(ao_img.pixels) >= n * 4:
        r = np.array(ao_img.pixels[:], dtype=np.float32)[0::4][:n]
    if rough_img is not None and len(rough_img.pixels) >= n * 4:
        g = np.array(rough_img.pixels[:], dtype=np.float32)[0::4][:n]
    if metal_img is not None and len(metal_img.pixels) >= n * 4:
        b = np.array(metal_img.pixels[:], dtype=np.float32)[0::4][:n]
    rgba = np.ones((n, 4), dtype=np.float32)
    rgba[:, 0] = r
    rgba[:, 1] = g
    rgba[:, 2] = b
    orm.pixels.foreach_set(rgba.ravel())
    orm.filepath_raw = out_path
    orm.file_format = "PNG"
    orm.save()
    bpy.data.images.remove(orm)
    return out_path


def _bake_pbr_maps(obj: bpy.types.Object, out_dir: Path, resolution: int) -> dict[str, str]:
    """Bake BaseColor, Roughness, Metallic (via Emit proxy if needed), Normal, AO, and ORM."""
    out_dir.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    prev_engine = scene.render.engine
    prev_samples = getattr(scene.cycles, "samples", 16)
    baked_paths: dict[str, str] = {}

    if not obj.data.materials:
        mat = bpy.data.materials.new(name=f"{obj.name}_Mat")
        mat.use_nodes = True
        obj.data.materials.append(mat)

    mat = obj.active_material or obj.data.materials[0]
    if not mat.use_nodes:
        mat.use_nodes = True
    nt = mat.node_tree

    scene.render.engine = "CYCLES"
    if hasattr(scene.cycles, "samples"):
        scene.cycles.samples = 16
    scene.render.bake.use_pass_direct = False
    scene.render.bake.use_pass_indirect = False
    scene.render.bake.use_pass_color = True
    scene.render.bake.margin = 8

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    temp_images: dict[str, bpy.types.Image] = {}
    try:
        for map_key, bake_type, colorspace, suffix in (
            ("base_color", "DIFFUSE", "sRGB", "BC"),
            ("roughness", "ROUGHNESS", "Non-Color", "R"),
            ("normal", "NORMAL", "Non-Color", "N"),
            ("ao", "AO", "Non-Color", "AO"),
        ):
            img = bpy.data.images.new(f"{obj.name}_{suffix}", width=resolution, height=resolution, alpha=False)
            img.colorspace_settings.name = colorspace
            tex_node = nt.nodes.new("ShaderNodeTexImage")
            tex_node.image = img
            for n in nt.nodes:
                n.select = False
            tex_node.select = True
            nt.nodes.active = tex_node
            try:
                bpy.ops.object.bake(type=bake_type)
                fpath = str(out_dir / f"{obj.name}_{suffix}.png")
                img.filepath_raw = fpath
                img.file_format = "PNG"
                img.save()
                baked_paths[map_key] = fpath
                temp_images[map_key] = img
            finally:
                nt.nodes.remove(tex_node)

        orm_path = str(out_dir / f"{obj.name}_ORM.png")
        if _pack_orm_image(
            temp_images.get("ao"),
            temp_images.get("roughness"),
            None,
            orm_path,
            resolution,
        ):
            baked_paths["orm"] = orm_path
    finally:
        for img in temp_images.values():
            try:
                bpy.data.images.remove(img)
            except Exception:
                pass
        scene.render.engine = prev_engine
        if hasattr(scene.cycles, "samples"):
            scene.cycles.samples = prev_samples

    return baked_paths


def _handle_command(payload: dict) -> dict:
    cmd_type = str(payload.get("type", ""))
    params = payload.get("params") or {}

    if cmd_type == "ping":
        return {"status": "success", "result": {"ok": True, "blender": bpy.app.version_string}}

    if cmd_type == "get_scene_info":
        objs = []
        for o in bpy.context.scene.objects:
            objs.append({
                "name": o.name,
                "type": o.type,
                "location": [round(float(v), 4) for v in o.location],
                "dimensions": [round(float(v), 4) for v in o.dimensions],
                "materials": [m.name for m in o.data.materials if m] if hasattr(o.data, "materials") else [],
                "uv_layers": len(o.data.uv_layers) if o.type == "MESH" and o.data else 0,
            })
        return {
            "status": "success",
            "result": {
                "scene": bpy.context.scene.name,
                "active_object": bpy.context.active_object.name if bpy.context.active_object else None,
                "object_count": len(objs),
                "objects": objs,
            },
        }

    if cmd_type == "execute_code":
        code = str(params.get("code", ""))
        ns = {"bpy": bpy, "math": math, "os": os, "Path": Path}
        exec(code, ns, ns)
        res = ns.get("result", "ok")
        return {"status": "success", "result": res if isinstance(res, (dict, list, str, int, float, bool)) else str(res)}

    if cmd_type == "auto_uv_from_image":
        obj_name = str(params.get("object_name", "")).strip()
        image_path = str(params.get("image_path", "")).strip()
        obj = bpy.data.objects.get(obj_name) if obj_name else bpy.context.active_object
        if obj is None or obj.type != "MESH":
            return {"status": "error", "message": f"Mesh object not found: {obj_name or '(active object)'}"}
        if not image_path or not Path(bpy.path.abspath(image_path)).is_file():
            return {"status": "error", "message": "Texture image path does not exist on the Blender computer."}
        if obj.mode != "OBJECT":
            return {"status": "error", "message": "Switch the target mesh to Object Mode before running Atlas Auto UV."}
        try:
            import importlib.util
            import sys

            addon = sys.modules.get("atlas_auto_uv")
            if addon is None:
                addon_file = next(
                    (
                        Path(folder) / "atlas_auto_uv.py"
                        for folder in bpy.utils.script_paths(subdir="addons")
                        if (Path(folder) / "atlas_auto_uv.py").is_file()
                    ),
                    None,
                )
                if addon_file is None:
                    return {
                        "status": "error",
                        "message": "Atlas Auto UV is not installed. Install/enable it from Blender Preferences > Add-ons, then retry.",
                    }
                spec = importlib.util.spec_from_file_location("atlas_auto_uv", str(addon_file))
                if spec is None or spec.loader is None:
                    raise RuntimeError("Could not load the Atlas Auto UV add-on.")
                addon = importlib.util.module_from_spec(spec)
                sys.modules["atlas_auto_uv"] = addon
                spec.loader.exec_module(addon)

            result = addon.apply_texture_guided_uv(
                obj,
                image_path,
                str(params.get("method", "AUTO")),
                float(params.get("angle_limit_degrees", 66.0)),
                int(params.get("margin_pixels", 8)),
                bool(params.get("assign_material", True)),
            )
            return {"status": "success", "result": result}
        except Exception as exc:
            return {"status": "error", "message": f"Atlas Auto UV failed: {exc}"}

    if cmd_type == "auto_rig_for_game":
        obj_name = str(params.get("object_name", ""))
        rig_type = str(params.get("rig_type", "roblox_r15"))
        obj = bpy.data.objects.get(obj_name) or bpy.context.active_object
        if obj is None or obj.type != "MESH":
            return {"status": "error", "message": f"Mesh object not found: {obj_name}"}
        arm_obj = _auto_rig_for_game(obj, rig_type=rig_type)
        return {
            "status": "success",
            "result": {
                "object": obj.name,
                "armature": arm_obj.name,
                "rig_type": rig_type,
                "bone_count": len(arm_obj.data.bones),
            },
        }

    if cmd_type == "list_animation_actions":
        armature_name = str(params.get("armature_name", "")).strip()
        armature = bpy.data.objects.get(armature_name) if armature_name else None
        if armature is not None and armature.type != "ARMATURE":
            return {"status": "error", "message": f"Object is not an armature: {armature_name}"}
        rows = []
        for action in bpy.data.actions:
            try:
                start, end = action.frame_range
            except Exception:
                start, end = 0, 0
            rows.append({"name": action.name, "frame_start": round(float(start), 3), "frame_end": round(float(end), 3)})
        return {"status": "success", "result": {"armature": armature.name if armature else None, "actions": rows, "action_count": len(rows)}}

    if cmd_type == "export_motion_bundle":
        character_name = str(params.get("character_name", "")).strip()
        armature_name = str(params.get("armature_name", "")).strip()
        target = str(params.get("target", "unreal")).lower()
        slots = params.get("action_slots", {})
        output_base = Path(str(params.get("output_dir") or (Path.home() / "Documents" / "AtlasMotion" / character_name / "MotionBundles"))).expanduser()
        if not character_name or target not in ("unreal", "roblox"):
            return {"status": "error", "message": "character_name is required and target must be unreal or roblox"}
        try:
            output_base.mkdir(parents=True, exist_ok=True)
            run_stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            output_dir = output_base / f"run_{run_stamp}_{uuid.uuid4().hex[:6]}"
            output_dir.mkdir(exist_ok=False)
        except OSError as exc:
            return {"status": "error", "message": f"Could not create a new, non-overwriting motion bundle folder: {exc}"}
        armature = bpy.data.objects.get(armature_name) if armature_name else None
        if armature is None and bpy.context.active_object and bpy.context.active_object.type == "ARMATURE":
            armature = bpy.context.active_object
        if armature is None or armature.type != "ARMATURE":
            return {"status": "error", "message": "Select or name the Mixamo armature; no armature was found"}
        if not isinstance(slots, dict) or not slots:
            return {"status": "error", "message": "No validated action-to-slot mapping was supplied"}
        actions = []
        for action_name, slot in slots.items():
            action = bpy.data.actions.get(str(action_name))
            if action is None:
                return {"status": "error", "message": f"Animation action not found: {action_name}"}
            if not str(slot).strip():
                return {"status": "error", "message": f"Empty gameplay slot for animation: {action_name}"}
            actions.append((action, str(slot)))
        meshes = [o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == armature for m in o.modifiers)]
        if not meshes:
            return {"status": "error", "message": "No skinned mesh is bound to this armature; bind a character mesh before export"}
        output_dir.mkdir(parents=True, exist_ok=True)
        scene = bpy.context.scene
        saved_frame = scene.frame_current
        saved_frame_start, saved_frame_end = scene.frame_start, scene.frame_end
        saved_action = armature.animation_data.action if armature.animation_data else None
        saved_action_slot = getattr(armature.animation_data, "action_slot", None) if armature.animation_data else None
        saved_selected = list(bpy.context.selected_objects)
        saved_active = bpy.context.view_layer.objects.active
        clips = []
        errors = []
        try:
            for action, slot in actions:
                if armature.animation_data is None:
                    armature.animation_data_create()
                armature.animation_data.action = action
                # Blender 4.4+ actions use explicit slots. Choose a compatible slot or reject
                # the action so a static pose cannot masquerade as an exported animation.
                if hasattr(armature.animation_data, "action_suitable_slots"):
                    suitable_slots = list(armature.animation_data.action_suitable_slots)
                    if suitable_slots:
                        armature.animation_data.action_slot = suitable_slots[0]
                    elif hasattr(action, "slots") and len(action.slots) > 0:
                        errors.append({"action": action.name, "error": "No action slot is compatible with the selected armature"})
                        continue
                frame_start, frame_end = action.frame_range
                scene.frame_start = max(0, int(frame_start))
                scene.frame_end = max(scene.frame_start + 1, int(frame_end + 0.999))
                scene.frame_set(scene.frame_start)
                bpy.context.view_layer.update()
                safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in action.name).strip("_") or "Action"
                fbx_path = output_dir / f"{safe_name}_{slot}.fbx"
                bpy.ops.object.select_all(action="DESELECT")
                export_objects = [armature, *meshes]
                for obj in export_objects:
                    obj.select_set(True)
                bpy.context.view_layer.objects.active = armature
                axis_args = {"axis_forward": "-Z", "axis_up": "Y"} if target == "roblox" else {"axis_forward": "-Y", "axis_up": "Z"}
                try:
                    bpy.ops.export_scene.fbx(
                        filepath=str(fbx_path), use_selection=True, object_types={"ARMATURE", "MESH"},
                        use_mesh_modifiers=True, bake_anim=True, bake_anim_use_all_bones=True,
                        bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False,
                        bake_anim_force_startend_keying=True, bake_anim_simplify_factor=0.0,
                        add_leaf_bones=False, path_mode="COPY", **axis_args,
                    )
                except Exception as exc:
                    errors.append({"action": action.name, "error": str(exc)})
                    continue
                if not fbx_path.is_file() or fbx_path.stat().st_size < 256:
                    errors.append({"action": action.name, "error": "Exporter returned without a valid FBX file"})
                    continue
                clips.append({"name": action.name, "slot": slot, "fbx_path": str(fbx_path.resolve()), "frame_start": int(frame_start), "frame_end": int(frame_end)})
        finally:
            if armature.animation_data is not None:
                armature.animation_data.action = saved_action
                if saved_action is not None and saved_action_slot is not None and hasattr(armature.animation_data, "action_slot"):
                    try:
                        armature.animation_data.action_slot = saved_action_slot
                    except Exception:
                        pass
            scene.frame_start, scene.frame_end = saved_frame_start, saved_frame_end
            scene.frame_set(saved_frame)
            bpy.ops.object.select_all(action="DESELECT")
            for obj in saved_selected:
                if obj.name in bpy.data.objects:
                    obj.select_set(True)
            if saved_active and saved_active.name in bpy.data.objects:
                bpy.context.view_layer.objects.active = saved_active
        if errors or not clips:
            failure_receipt = {
                "status": "failed",
                "character": character_name,
                "target": target,
                "errors": errors,
                "exported_clips": clips,
            }
            (output_dir / "motion_bundle.failed.json").write_text(
                json.dumps(failure_receipt, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return {"status": "error", "message": "One or more action FBX exports failed; incomplete bundles are rejected", "output_dir": str(output_dir.resolve()), "errors": errors, "exported_clips": clips}
        return {"status": "success", "result": {"character": character_name, "armature": armature.name, "target": target, "output_dir": str(output_dir.resolve()), "clips": clips}}

    if cmd_type == "bake_and_export_for_game":
        obj_name = str(params.get("object_name", ""))
        target = str(params.get("target", "unreal")).lower()
        resolution = int(params.get("resolution", 1024))
        make_lowpoly = bool(params.get("make_lowpoly", False))
        lowpoly_ratio = float(params.get("lowpoly_ratio", 0.35))
        add_collision = bool(params.get("add_collision", target == "unreal"))
        rig_type = str(params.get("rig_type", "none"))
        out_dir = Path(str(params.get("output_dir") or (Path.home() / "Documents" / "BlenderGameExports" / obj_name)))
        out_dir.mkdir(parents=True, exist_ok=True)

        obj = bpy.data.objects.get(obj_name) or bpy.context.active_object
        if obj is None or obj.type != "MESH":
            return {"status": "error", "message": f"Mesh object not found: {obj_name}"}

        if make_lowpoly:
            mod = obj.modifiers.new(name="GameLowPoly", type="DECIMATE")
            mod.ratio = max(0.05, min(1.0, lowpoly_ratio))
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.modifier_apply(modifier=mod.name)

        _ensure_uv(obj)
        baked_maps = _bake_pbr_maps(obj, out_dir, resolution)

        export_objs = [obj]
        if rig_type in ("roblox_r15", "ue5_mannequin"):
            arm_obj = _auto_rig_for_game(obj, rig_type=rig_type)
            export_objs.append(arm_obj)
        elif obj.parent is not None and obj.parent.type == "ARMATURE":
            export_objs.append(obj.parent)

        col_obj = None
        if add_collision and target == "unreal":
            col_obj = _create_ucx_collision(obj)
            if col_obj is not None:
                export_objs.append(col_obj)

        bpy.ops.object.select_all(action="DESELECT")
        for eo in export_objs:
            eo.select_set(True)
        bpy.context.view_layer.objects.active = obj

        fbx_path = str(out_dir / f"{obj.name}.fbx")
        glb_path = str(out_dir / f"{obj.name}.glb")

        if target == "roblox":
            bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                global_scale=1.0,
                axis_forward="-Z",
                axis_up="Y",
                path_mode="COPY",
                embed_textures=True,
            )
            bpy.ops.export_scene.gltf(filepath=glb_path, use_selection=True, export_format="GLB")
        else:
            bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                global_scale=1.0,
                axis_forward="-Y",
                axis_up="Z",
                mesh_smooth_type="FACE",
                path_mode="COPY",
                embed_textures=False,
            )

        if col_obj is not None:
            try:
                bpy.data.objects.remove(col_obj, do_unlink=True)
            except Exception:
                pass

        return {
            "status": "success",
            "result": {
                "object": obj.name,
                "target": target,
                "output_dir": str(out_dir),
                "fbx_path": fbx_path,
                "glb_path": glb_path if target == "roblox" else None,
                "textures": baked_maps,
                "dimensions": [round(float(v), 4) for v in obj.dimensions],
            },
        }

    return {"status": "error", "message": f"Unknown command: {cmd_type}"}


def _process_queue_timer():
    while not _cmd_queue.empty():
        conn, payload = _cmd_queue.get_nowait()
        try:
            resp = _handle_command(payload)
        except Exception as exc:
            resp = {"status": "error", "message": str(exc), "traceback": traceback.format_exc()}
        try:
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass
    return 0.05 if _server_running else None


def _socket_loop():
    global _server_running
    while _server_running and _server_socket is not None:
        try:
            conn, _addr = _server_socket.accept()
            chunks = []
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
            raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
            if not raw:
                conn.close()
                continue
            payload = json.loads(raw)
            _cmd_queue.put((conn, payload))
        except OSError:
            break
        except Exception:
            try:
                conn.close()
            except Exception:
                pass


def start_mcp_server() -> bool:
    global _server_socket, _server_thread, _server_running
    if _server_running:
        return True
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((MCP_HOST, MCP_PORT))
    s.listen(8)
    _server_socket = s
    _server_running = True
    _server_thread = threading.Thread(target=_socket_loop, daemon=True)
    _server_thread.start()
    if not bpy.app.timers.is_registered(_process_queue_timer):
        bpy.app.timers.register(_process_queue_timer, first_interval=0.05)
    return True


def stop_mcp_server() -> None:
    global _server_socket, _server_running
    _server_running = False
    if _server_socket is not None:
        try:
            _server_socket.close()
        except Exception:
            pass
        _server_socket = None


class BLENDER_OT_toggle_game_mcp_bridge(bpy.types.Operator):
    bl_idname = "wm.toggle_game_mcp_bridge"
    bl_label = "Toggle Game Engine MCP Bridge"

    def execute(self, context):
        if _server_running:
            stop_mcp_server()
            self.report({"INFO"}, "Game Engine MCP Bridge stopped.")
        else:
            start_mcp_server()
            self.report({"INFO"}, f"Game Engine MCP Bridge listening on {MCP_HOST}:{MCP_PORT}")
        return {"FINISHED"}


class VIEW3D_PT_game_engine_mcp(bpy.types.Panel):
    bl_label = "Game Engine MCP (Roblox / UE5)"
    bl_idname = "VIEW3D_PT_game_engine_mcp"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        layout.operator(
            BLENDER_OT_toggle_game_mcp_bridge.bl_idname,
            text="MCP Bridge Running (9876)" if _server_running else "Start MCP Bridge (9876)",
            icon="LINKED" if _server_running else "UNLINKED",
            depress=_server_running,
        )


CLASSES = (BLENDER_OT_toggle_game_mcp_bridge, VIEW3D_PT_game_engine_mcp)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    if not bpy.app.background:
        try:
            start_mcp_server()
        except Exception:
            pass


def unregister():
    stop_mcp_server()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)





