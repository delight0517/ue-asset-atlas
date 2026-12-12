from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from mixamo_pipeline import (
    build_bundle,
    build_roblox_controller_stub,
    build_roblox_player_starter,
    parse_action_map_json,
    resolve_bundle_files,
    suggest_slot,
    validate_action_map,
)
from ue_remote import _execution_summary, _load_remote_execution, build_ue5_motion_import_script
import server


class MixamoPipelineTests(unittest.TestCase):
    def test_action_suggestions_are_conservative(self):
        self.assertEqual(suggest_slot("Walking"), "walk")
        self.assertEqual(suggest_slot("Sword Slash"), "attack")
        self.assertIsNone(suggest_slot("Take 01"))

    def test_only_explicit_actions_are_selected(self):
        mapping = validate_action_map(
            ["Idle", "Walking", "Unrelated Take"],
            {"Idle": "idle", "Walking": "walk"},
        )
        self.assertEqual(mapping, {"Idle": "idle", "Walking": "walk"})

    def test_invalid_and_duplicate_slots_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "missing Blender actions"):
            validate_action_map(["Idle"], {"NotThere": "idle"})
        with self.assertRaisesRegex(ValueError, "unique gameplay slot"):
            validate_action_map(["Idle", "Standing"], {"Idle": "idle", "Standing": "idle"})
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            parse_action_map_json("{")

    def test_roblox_controller_contains_explicit_unpublished_ids(self):
        controller = build_roblox_controller_stub({
            "target": "roblox",
            "clips": [{"slot": "attack"}, {"slot": "block"}],
        })
        self.assertIn("local Controller = {}", controller)
        self.assertIn('["attack"] = ""', controller)
        self.assertIn("animator:LoadAnimation", controller)
        self.assertIn("Enum.AnimationPriority.Action", controller)
        self.assertIn("on the server before loading animations", controller)
        self.assertNotIn('Instance.new("Animator", humanoid)', controller)
        self.assertNotIn("rbxassetid://123", controller)
        starter = build_roblox_player_starter()
        self.assertIn('WaitForChild("Animator", 10)', starter)
        self.assertIn("BindableEvent", starter)
        self.assertIn("server authorizes", starter)

    def test_bundle_and_unreal_import_script_are_validated(self):
        with tempfile.TemporaryDirectory() as temp:
            fbx = Path(temp) / "attack.fbx"
            fbx.write_bytes(b"valid-fixture-placeholder")
            bundle = build_bundle("Hero", "unreal", [{
                "name": "Sword Slash",
                "slot": "attack",
                "fbx_path": str(fbx),
            }], bundle_root=temp)
            script = build_ue5_motion_import_script(bundle, "/Game/Characters/SK_Hero", "/Game/Atlas/Motion", bundle_root=temp)
            ast.parse(script)
            self.assertIn("ATLAS_MOTION_IMPORT_OK", script)
            self.assertIn("unreal.Skeleton", script)
            self.assertIn("import_animations = True", script)
            self.assertIn("replace_existing = False", script)
            self.assertIn("does_asset_exist", script)
            self.assertIn("ATLAS_MOTION_IMPORT_OK:", script)

    def test_generated_roblox_scripts_compile_with_luau(self):
        compiler = Path(r"C:\Users\delig\AppData\Local\Temp\Atlas-Luau-Validator-0.749\luau-compile.exe")
        if not compiler.is_file():
            self.skipTest("Local Luau compiler is unavailable")
        bundle = {"target": "roblox", "clips": [{"slot": "attack"}, {"slot": "block"}]}
        sources = {
            "RobloxAnimationController.lua": build_roblox_controller_stub(bundle),
            "AtlasPlayerMotion.client.lua": build_roblox_player_starter(),
        }
        with tempfile.TemporaryDirectory() as temp:
            for name, source in sources.items():
                path = Path(temp) / name
                path.write_text(source, encoding="utf-8")
                result = subprocess.run(
                    [str(compiler), str(path)],
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))

    def test_official_unreal_remote_execution_client_loads(self):
        try:
            client = _load_remote_execution()
        except FileNotFoundError:
            self.skipTest("Unreal Engine 5.8 Remote Execution client is unavailable")
        self.assertTrue(hasattr(client, "RemoteExecution"))
        self.assertTrue(hasattr(client.RemoteExecution, "open_command_connection"))

    def test_roblox_plugin_exposes_r15_import_action(self):
        plugin_path = Path(__file__).parent / "roblox_plugin" / "BlenderRobloxMCPBridge.lua"
        source = plugin_path.read_text(encoding="utf-8")
        self.assertIn("ImportFbxAnimationAsync", source)
        self.assertIn("Enum.HumanoidRigType.R15", source)
        self.assertIn("Animation imported onto the selected R15 rig", source)

    def test_bundle_is_relative_hash_checked_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "bundle"
            root.mkdir()
            fbx = root / "attack.fbx"
            fbx.write_bytes(b"fixture-fbx")
            bundle = build_bundle("Hero", "unreal", [{
                "name": "Attack",
                "slot": "attack",
                "fbx_path": str(fbx),
            }], bundle_root=root)
            self.assertEqual(bundle["schema_version"], 2)
            self.assertEqual(bundle["clips"][0]["fbx_path"], "attack.fbx")
            self.assertEqual(resolve_bundle_files(bundle, root)[0]["fbx_path"], str(fbx.resolve()))
            fbx.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "size does not match|SHA-256"):
                resolve_bundle_files(bundle, root)
            bundle["clips"][0]["fbx_path"] = "../outside.fbx"
            with self.assertRaisesRegex(ValueError, "relative and stay inside"):
                resolve_bundle_files(bundle, root)

    def test_unreal_completion_requires_reported_sentinel(self):
        result = {"success": True, "result": "", "output": [{"output": "done"}]}
        self.assertFalse(_execution_summary(result, "ATLAS_MOTION_IMPORT_OK:")["ok"])
        result["output"] = [{"output": "ATLAS_MOTION_IMPORT_OK:{}"}]
        self.assertTrue(_execution_summary(result, "ATLAS_MOTION_IMPORT_OK:")["ok"])

    def test_blender_exports_one_synthetic_action_fbx(self):
        candidates = [
            shutil.which("blender"),
            r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\blender.exe",
        ]
        blender = next((path for path in candidates if path and os.path.isfile(path)), None)
        if not blender:
            self.skipTest("Blender is not installed")
        atlas_root = Path(__file__).resolve().parents[2]
        bridge = atlas_root / "Integrations" / "Blender" / "blender_game_mcp_bridge.py"
        with tempfile.TemporaryDirectory() as temp:
            out_dir = Path(temp) / "bundle"
            script_path = Path(temp) / "blender_fixture.py"
            script_path.write_text(
                f"""
import importlib.util
import bpy

bridge_path = {str(bridge)!r}
spec = importlib.util.spec_from_file_location("atlas_blender_bridge", bridge_path)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
bpy.ops.wm.read_factory_settings(use_empty=True)

arm_data = bpy.data.armatures.new("MixamoFixtureRig")
arm = bpy.data.objects.new("MixamoFixtureRig", arm_data)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
bone = arm_data.edit_bones.new("root")
bone.head = (0, 0, 0)
bone.tail = (0, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.mesh.primitive_cube_add(size=1)
mesh = bpy.context.active_object
mesh.name = "MixamoFixtureMesh"
mesh.parent = arm
modifier = mesh.modifiers.new("Armature", "ARMATURE")
modifier.object = arm
group = mesh.vertex_groups.new(name="root")
group.add(list(range(len(mesh.data.vertices))), 1.0, "REPLACE")

arm.animation_data_create()
pose_bone = arm.pose.bones["root"]
bpy.context.scene.frame_set(1)
pose_bone.location = (0, 0, 0)
pose_bone.keyframe_insert(data_path="location", frame=1)
bpy.context.scene.frame_set(12)
pose_bone.location = (0.25, 0, 0)
pose_bone.keyframe_insert(data_path="location", frame=12)
action = arm.animation_data.action
action.name = "Walking"
payload = {{
    "type": "export_motion_bundle",
    "params": {{
        "character_name": "FixtureHero",
        "armature_name": arm.name,
        "target": "unreal",
        "output_dir": {str(out_dir)!r},
        "action_slots": {{"Walking": "walk"}},
    }},
}}
result = bridge._handle_command(payload)
assert result["status"] == "success", result
clip = result["result"]["clips"][0]
assert clip["slot"] == "walk" and __import__("os").path.getsize(clip["fbx_path"]) > 256
second = bridge._handle_command(payload)
assert second["status"] == "success", second
assert second["result"]["output_dir"] != result["result"]["output_dir"]
assert second["result"]["clips"][0]["fbx_path"] != clip["fbx_path"]
print("SYNTHETIC_ANIMATION_FBX_OK_NO_OVERWRITE")
""",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_path)],
                capture_output=True, text=True, timeout=25,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
            self.assertIn("SYNTHETIC_ANIMATION_FBX_OK_NO_OVERWRITE", proc.stdout)

    def test_unsupported_target_fails_before_blender_scan(self):
        original = server._send_blender_command
        try:
            server._send_blender_command = lambda *args, **kwargs: self.fail("Blender should not be called")
            result = server.mixamo_export_player_bundle("Hero", target="invalid")
            self.assertEqual(result["stage"], "target_validation")
        finally:
            server._send_blender_command = original

    def test_missing_or_empty_fbx_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / "missing.fbx"
            with self.assertRaisesRegex(ValueError, "missing or empty"):
                build_bundle("Hero", "unreal", [{
                    "name": "Attack",
                    "slot": "attack",
                    "fbx_path": str(missing),
                }])


if __name__ == "__main__":
    unittest.main()










