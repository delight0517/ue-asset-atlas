"""Open-source Unreal Engine 5 Python Remote Execution client & FBX/ORM objectifier."""

from __future__ import annotations

import json
import socket
import uuid
from pathlib import Path

import importlib.util
import time

UE58_EDITOR_EXE = r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe"


def _load_remote_execution():
    engine_root = Path(UE58_EDITOR_EXE).parents[2]
    script = engine_root / "Plugins" / "Experimental" / "PythonScriptPlugin" / "Content" / "Python" / "remote_execution.py"
    if not script.is_file():
        raise FileNotFoundError(f"Unreal's supported Remote Execution client is missing: {script}")
    spec = importlib.util.spec_from_file_location("atlas_unreal_remote_execution", script)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load Unreal's supported Remote Execution client")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wait_for_remote_nodes(remote_exec, timeout: float) -> list[dict]:
    deadline = time.monotonic() + max(0.1, min(float(timeout), 10.0))
    while True:
        nodes = list(remote_exec.remote_nodes)
        if nodes or time.monotonic() >= deadline:
            return nodes
        time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))


def discover_ue_nodes(timeout: float = 1.2) -> list[dict]:
    """Discover editors through Epic's supported Remote Execution client."""
    remote_exec = _load_remote_execution().RemoteExecution()
    try:
        remote_exec.start()
        nodes = _wait_for_remote_nodes(remote_exec, timeout)
        return nodes
    finally:
        remote_exec.stop()


def _execution_summary(result: dict, expected_marker: str | None = None) -> dict:
    if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
        return {"ok": False, "error": "Unreal returned an unrecognized Remote Execution response"}
    output_rows = result.get("output") or []
    output_text = "\n".join(
        str(row.get("output", "")) for row in output_rows if isinstance(row, dict)
    )
    returned_text = str(result.get("result", ""))
    transcript = "\n".join(part for part in (returned_text, output_text) if part)
    if not result["success"]:
        return {
            "ok": False,
            "error": returned_text or "Unreal reported that the Python command failed",
            "output": output_text,
        }
    if expected_marker and expected_marker not in transcript:
        return {
            "ok": False,
            "error": f"Unreal did not report the required completion marker: {expected_marker}",
            "output": output_text,
            "result": returned_text,
        }
    return {"ok": True, "output": output_text, "result": returned_text}


def execute_ue_python(
    code: str,
    timeout: float = 15.0,
    target_node_id: str | None = None,
    expected_marker: str | None = None,
) -> dict:
    """Run a bounded command in one explicitly identified local UE 5.8 editor."""
    remote_exec = None
    try:
        module = _load_remote_execution()
        remote_exec = module.RemoteExecution()
        remote_exec.start()
        nodes = _wait_for_remote_nodes(remote_exec, min(timeout, 3.0))
        if target_node_id:
            matches = [node for node in nodes if node.get("node_id") == target_node_id]
            if len(matches) != 1:
                return {"ok": False, "error": "Selected Unreal editor node is no longer available; refresh status and select the intended editor."}
            target = matches[0]
        elif len(nodes) == 1:
            target = nodes[0]
        elif not nodes:
            return {
                "ok": False,
                "error": "No running Unreal Editor with Python Remote Execution was discovered. Enable Edit > Project Settings > Plugins > Python > Enable Remote Execution.",
            }
        else:
            return {
                "ok": False,
                "error": "Multiple Unreal Editors were discovered. Choose the intended node from unreal_get_status before sending an import.",
                "available_nodes": nodes,
            }
        remote_exec.open_command_connection(target["node_id"])
        result = remote_exec.run_command(
            code,
            unattended=True,
            exec_mode="ExecuteFile",
            raise_on_failure=False,
        )
        summary = _execution_summary(result, expected_marker)
        return {
            **summary,
            "node": target,
            "remote_result": result,
        }
    except Exception as exc:
        return {"ok": False, "error": f"Unreal Remote Execution failed: {exc}"}
    finally:
        if remote_exec is not None:
            try:
                remote_exec.stop()
            except Exception:
                pass


def build_ue5_import_and_objectify_script(
    object_name: str,
    fbx_path: str,
    textures: dict[str, str],
    ue_content_folder: str = "/Game/BlenderAssets",
    asset_type: str = "prop",
) -> str:
    """Generate UE 5.8 Python script to import FBX + PBR ORM textures, build Material, and spawn/Blueprint."""
    tex_json = json.dumps(textures)
    fbx_esc = fbx_path.replace("\\", "/")
    folder = f"{ue_content_folder.rstrip('/')}/{object_name}"
    return f'''import json
import unreal

obj_name = {json.dumps(object_name)}
fbx_path = {json.dumps(fbx_esc)}
dest_path = {json.dumps(folder)}
asset_type = {json.dumps(asset_type)}
textures = json.loads({json.dumps(tex_json)})

asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
editor_asset_lib = unreal.EditorAssetLibrary

# 1. Import FBX StaticMesh (or SkeletalMesh if character)
fbx_opts = unreal.FbxImportUI()
fbx_opts.import_mesh = True
fbx_opts.import_textures = False
fbx_opts.import_materials = False
fbx_opts.import_as_skeletal = (asset_type == "character")
fbx_opts.static_mesh_import_data.combine_meshes = True
fbx_opts.static_mesh_import_data.auto_generate_collision = True

mesh_task = unreal.AssetImportTask()
mesh_task.filename = fbx_path
mesh_task.destination_path = dest_path
mesh_task.destination_name = f"SM_{{obj_name}}" if asset_type != "character" else f"SK_{{obj_name}}"
mesh_task.replace_existing = True
mesh_task.automated = True
mesh_task.save = True
mesh_task.options = fbx_opts
asset_tools.import_asset_tasks([mesh_task])

# 2. Import PBR Textures (_BC, _N, _ORM)
imported_tex = {{}}
for key, suffix in (("base_color", "BC"), ("normal", "N"), ("orm", "ORM")):
    tpath = textures.get(key)
    if not tpath:
        continue
    t_task = unreal.AssetImportTask()
    t_task.filename = tpath.replace("\\\\", "/")
    t_task.destination_path = dest_path
    t_task.destination_name = f"T_{{obj_name}}_{{suffix}}"
    t_task.replace_existing = True
    t_task.automated = True
    t_task.save = True
    asset_tools.import_asset_tasks([t_task])
    t_asset = editor_asset_lib.load_asset(f"{{dest_path}}/T_{{obj_name}}_{{suffix}}")
    if t_asset is not None:
        if key in ("normal", "orm"):
            t_asset.srgb = False
            if key == "normal":
                t_asset.compression_settings = unreal.TextureCompressionSettings.TC_NORMALMAP
            editor_asset_lib.save_loaded_asset(t_asset)
        imported_tex[key] = t_asset

# 3. Create PBR Material M_<Name>
mat_factory = unreal.MaterialFactoryNew()
mat = asset_tools.create_asset(f"M_{{obj_name}}", dest_path, unreal.Material, mat_factory)
if mat is not None:
    mel = unreal.MaterialEditingLibrary
    if "base_color" in imported_tex:
        n_bc = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -400, -200)
        n_bc.texture = imported_tex["base_color"]
        mel.connect_material_property(n_bc, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    if "normal" in imported_tex:
        n_nm = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -400, 50)
        n_nm.texture = imported_tex["normal"]
        n_nm.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL
        mel.connect_material_property(n_nm, "RGB", unreal.MaterialProperty.MP_NORMAL)
    if "orm" in imported_tex:
        n_orm = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -400, 300)
        n_orm.texture = imported_tex["orm"]
        n_orm.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR
        mel.connect_material_property(n_orm, "R", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
        mel.connect_material_property(n_orm, "G", unreal.MaterialProperty.MP_ROUGHNESS)
        mel.connect_material_property(n_orm, "B", unreal.MaterialProperty.MP_METALLIC)
    mel.recompile_material(mat)
    editor_asset_lib.save_loaded_asset(mat)

# 4. Assign Material to Mesh & Spawn in Level
mesh_asset = editor_asset_lib.load_asset(f"{{dest_path}}/SM_{{obj_name}}")
if mesh_asset is not None and mat is not None:
    mesh_asset.set_material(0, mat)
    editor_asset_lib.save_loaded_asset(mesh_asset)
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = actor_sub.spawn_actor_from_object(mesh_asset, unreal.Vector(0, 0, 100))
    if actor is not None:
        actor.set_actor_label(obj_name)

print("UE5_OBJECTIFY_OK:", dest_path)
'''


def build_ue5_motion_import_script(
    bundle: dict,
    skeleton_asset_path: str,
    ue_content_folder: str,
    bundle_root: str | Path = ".",
) -> str:
    """Generate a guarded UE 5.8 import script with hash checks and no replacement."""
    from mixamo_pipeline import resolve_bundle_files

    if bundle.get("target") != "unreal":
        raise ValueError("An Unreal motion bundle is required")
    if not skeleton_asset_path.startswith("/Game/") or ".." in Path(skeleton_asset_path).parts:
        raise ValueError("skeleton_asset_path must be a safe Unreal content path beginning with /Game/")
    if not ue_content_folder.startswith("/Game/") or ".." in Path(ue_content_folder).parts:
        raise ValueError("ue_content_folder must be a safe Unreal content path beginning with /Game/")
    clips = resolve_bundle_files(bundle, bundle_root)
    if not clips:
        raise ValueError("A validated Unreal motion bundle with at least one clip is required")
    ue_bundle = {**bundle, "clips": clips}
    payload = json.dumps(ue_bundle, ensure_ascii=False)
    return f'''
import hashlib
import json
import os
import re
import uuid
import unreal

bundle = json.loads({json.dumps(payload)})
skeleton_path = {json.dumps(skeleton_asset_path)}
dest_base = {json.dumps(ue_content_folder.rstrip("/"))}
skeleton = unreal.EditorAssetLibrary.load_asset(skeleton_path)
if skeleton is None or not isinstance(skeleton, unreal.Skeleton):
    raise RuntimeError("Compatible Unreal Skeleton asset not found: " + skeleton_path)

# Verify every source before touching the target project's Content folder.
for clip in bundle["clips"]:
    source = clip["fbx_path"]
    if not os.path.isfile(source) or os.path.getsize(source) != clip["size_bytes"]:
        raise RuntimeError("Animation FBX missing or size changed for slot " + clip["slot"])
    digest = hashlib.sha256()
    with open(source, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != clip["sha256"]:
        raise RuntimeError("Animation FBX checksum changed for slot " + clip["slot"])

safe_character = re.sub(r"[^A-Za-z0-9_]+", "_", bundle["character"]).strip("_") or "Character"
run_folder = dest_base + "/AtlasMotion_" + safe_character + "_" + uuid.uuid4().hex[:8]
editor_lib = unreal.EditorAssetLibrary
asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
mapping = {{}}
planned = []
for clip in bundle["clips"]:
    slot = clip["slot"]
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", clip["name"]).strip("_") or slot
    asset_name = "A_" + safe + "_" + slot
    asset_path = run_folder + "/" + slot + "/" + asset_name
    if editor_lib.does_asset_exist(asset_path):
        raise RuntimeError("Refusing to replace existing animation: " + asset_path)
    planned.append((clip, slot, asset_name, asset_path))

created_assets = []
try:
    for clip, slot, asset_name, asset_path in planned:
        task = unreal.AssetImportTask()
        task.filename = clip["fbx_path"]
        task.destination_path = run_folder + "/" + slot
        task.destination_name = asset_name
        task.replace_existing = False
        task.automated = True
        task.save = True
        opts = unreal.FbxImportUI()
        opts.import_mesh = False
        opts.import_as_skeletal = True
        opts.import_animations = True
        opts.import_materials = False
        opts.import_textures = False
        opts.skeleton = skeleton
        task.options = opts
        asset_tools.import_asset_tasks([task])
        if editor_lib.does_asset_exist(asset_path):
            created_assets.append(asset_path)
        object_path = asset_path + "." + asset_name
        animation = editor_lib.load_asset(object_path)
        if animation is None:
            raise RuntimeError("Animation import failed for slot " + slot + ": " + clip["fbx_path"])
        imported_skeleton = animation.get_editor_property("skeleton")
        if imported_skeleton != skeleton:
            raise RuntimeError("Imported animation did not bind to the selected Skeleton for slot " + slot)
        mapping[slot] = object_path
except Exception as exc:
    cleanup_failures = []
    for asset_path in reversed(created_assets):
        try:
            if not editor_lib.delete_asset(asset_path):
                cleanup_failures.append(asset_path)
        except Exception:
            cleanup_failures.append(asset_path)
    if cleanup_failures:
        raise RuntimeError("Motion import failed; remove only these task-created partial assets manually: " + ", ".join(cleanup_failures) + " | " + str(exc))
    raise RuntimeError("Motion import failed; task-created partial assets were removed from " + run_folder + " | " + str(exc))

print("ATLAS_MOTION_IMPORT_OK:" + json.dumps({{"character": bundle["character"], "skeleton": skeleton_path, "mapping": mapping}}, ensure_ascii=False))
'''



