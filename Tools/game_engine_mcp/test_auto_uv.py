"""Focused source and live-Blender checks for Atlas Auto UV."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
MCP_DIR = ROOT / "Tools" / "game_engine_mcp"
sys.path.insert(0, str(MCP_DIR))
import server  # noqa: E402


class AutoUVTests(unittest.TestCase):
    def test_mcp_tool_validates_and_sends_texture_request(self):
        with tempfile.TemporaryDirectory(prefix="atlas-auto-uv-tool-") as temp_dir:
            texture = Path(temp_dir) / "sample.png"
            texture.write_bytes(b"synthetic png path fixture")
            sent = {}
            old_sender = server._send_blender_command

            def fake_sender(command, params=None, timeout=60.0):
                sent.update(command=command, params=params, timeout=timeout)
                return {"status": "success", "result": {"object": "Cube"}}

            server._send_blender_command = fake_sender
            try:
                result = server.blender_auto_uv_from_image(
                    "Cube", str(texture), "SMART", 66.0, 8, True
                )
            finally:
                server._send_blender_command = old_sender
            self.assertEqual(result["status"], "success")
            self.assertEqual(sent["command"], "auto_uv_from_image")
            self.assertEqual(sent["params"]["object_name"], "Cube")
            self.assertEqual(Path(sent["params"]["image_path"]), texture.resolve())
            self.assertEqual(sent["params"]["method"], "SMART")
            self.assertEqual(sent["timeout"], 120.0)

            bad = server.blender_auto_uv_from_image(
                "Cube", str(Path(temp_dir) / "missing.png")
            )
            self.assertEqual(bad["status"], "error")
            unsupported = Path(temp_dir) / "sample.bmp"
            unsupported.write_bytes(b"fixture")
            bad_type = server.blender_auto_uv_from_image("Cube", str(unsupported))
            self.assertEqual(bad_type["status"], "error")

    def test_real_blender_unwrap_image_material_and_bridge_route(self):
        blender_exe = server.BLENDER52_EXE
        if not Path(blender_exe).is_file():
            self.skipTest("Blender is not installed on this machine")

        addon_path = ROOT / "Integrations" / "Blender" / "atlas_auto_uv.py"
        bridge_path = ROOT / "Integrations" / "Blender" / "blender_game_mcp_bridge.py"
        with tempfile.TemporaryDirectory(prefix="atlas-auto-uv-blender-") as temp_dir:
            probe_path = Path(temp_dir) / "probe_auto_uv.py"
            probe_path.write_text(
                f"""
import importlib.util
import sys
from pathlib import Path
import bpy

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

bpy.ops.wm.read_factory_settings(use_empty=True)
addon = load_module("atlas_auto_uv", Path({json.dumps(str(addon_path))}))
addon.register()
assert hasattr(bpy.types.Scene, "atlas_auto_uv_settings")
assert hasattr(bpy.ops.atlas_auto_uv, "unwrap")

bridge = load_module("blender_game_mcp_bridge", Path({json.dumps(str(bridge_path))}))

texture_path = Path({json.dumps(str(Path(temp_dir) / "supplied_texture.png"))})
image = bpy.data.images.new("SuppliedTexture", width=128, height=64, alpha=True)
image.pixels[:] = [0.15, 0.55, 0.9, 1.0] * (128 * 64)
image.filepath_raw = str(texture_path)
image.file_format = "PNG"
image.save()
assert texture_path.is_file() and texture_path.stat().st_size > 0

bpy.ops.mesh.primitive_cube_add(size=2.0)
cube = bpy.context.active_object
cube.name = "AutoUV_Direct"
old_uv = cube.data.uv_layers.new(name="ExistingUV")
for loop in old_uv.data:
    loop.uv = (0.25, 0.75)
original_material = bpy.data.materials.new("OriginalMaterial")
original_material.use_nodes = True
cube.data.materials.append(original_material)
cube.active_material_index = 0
cube.scale = (2.0, 1.0, 0.5)
bpy.context.view_layer.update()
source_vertices = [tuple(v.co) for v in cube.data.vertices]
source_dimensions = tuple(cube.dimensions)

response = bridge._handle_command({{
    "type": "auto_uv_from_image",
    "params": {{
        "object_name": cube.name,
        "image_path": str(texture_path),
        "method": "AUTO",
        "angle_limit_degrees": 66,
        "margin_pixels": 4,
        "assign_material": True,
    }},
}})
assert response["status"] == "success", response
result = response["result"]
assert result["method"] == "SMART", result
assert result["image_size"] == [128, 64], result
assert result["object_scale_accounted"] is True, result
assert tuple(round(v, 5) for v in cube.scale) == (2.0, 1.0, 0.5)
assert [tuple(v.co) for v in cube.data.vertices] == source_vertices
assert all(abs(a-b) < 1e-5 for a, b in zip(cube.dimensions, source_dimensions)), (source_dimensions, tuple(cube.dimensions), tuple(cube.scale))
assert cube.data.uv_layers.get(result["uv_map"]) is not None
assert cube.data.uv_layers.get("ExistingUV") is not None
assert result["previous_uv_maps_preserved"] is True
assert result["uv_editor_backgrounds_set"] >= 1, result
uv_screen = bpy.data.screens.get("UV Editing")
assert uv_screen is not None
uv_editor = next(a for a in uv_screen.areas if a.type == "IMAGE_EDITOR" and a.ui_type == "UV")
assert uv_editor.spaces.active.image == image
assert cube.active_material is not original_material
assert bpy.data.materials.get(original_material.name) is not None
new_material = cube.active_material
principled = next(n for n in new_material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
base_color = principled.inputs["Base Color"]
assert base_color.is_linked
assert base_color.links[0].from_node.type == "TEX_IMAGE"
assert base_color.links[0].from_node.image == image
uv_layer = cube.data.uv_layers.get(result["uv_map"])
for loop in uv_layer.data:
    assert -0.0001 <= loop.uv.x <= 1.0001
    assert -0.0001 <= loop.uv.y <= 1.0001

before = [layer.name for layer in cube.data.uv_layers]
try:
    addon.apply_texture_guided_uv(cube, str(texture_path) + ".missing")
except ValueError:
    pass
else:
    raise AssertionError("missing image should fail closed")
assert [layer.name for layer in cube.data.uv_layers] == before

print("ATLAS_AUTO_UV_BLENDER_E2E_OK")
""".replace("{{", "{").replace("}}", "}"),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [
                    blender_exe,
                    "--background",
                    "--factory-startup",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(probe_path),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(
                proc.returncode,
                0,
                "Blender probe failed.\nSTDOUT:\n"
                + proc.stdout[-8000:]
                + "\nSTDERR:\n"
                + proc.stderr[-8000:],
            )
            self.assertIn("ATLAS_AUTO_UV_BLENDER_E2E_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
