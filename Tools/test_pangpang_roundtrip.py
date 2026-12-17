import json
from pathlib import Path
import struct
import tempfile
import unittest
import pangpang_roundtrip as rt

def make_glb(path):
    payload = json.dumps({"asset": {"version": "2.0"}, "meshes": [{}]}).encode()
    payload += b" " * (-len(payload) % 4)
    path.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 20+len(payload), len(payload), 0x4E4F534A) + payload)

class RoundtripTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.game = root / "game"
        self.stage = root / "stage"
        (self.game / "models").mkdir(parents=True)
        self.stage.mkdir()
        (self.game / "world3d.js").touch()
        (self.game / "index.html").touch()
        self.man = self.game / "models/manifest.json"
        self.man.write_text('{"v":1,"models":{}}', encoding="utf-8")
        make_glb(self.stage / "crate.glb")
        (self.stage / "stage.json").write_text(json.dumps({"schema":"atlas.pangpang.stage.v1",
            "models":{"crate":{"file":"crate.glb","sha256":rt.sha(self.stage / "crate.glb")}}}), encoding="utf-8")

    def test_apply_and_restore(self):
        original = rt.sha(self.man)
        _, token, _, _ = rt.plan(self.stage, self.game)
        result = rt.apply(self.stage, self.game, token)
        self.assertIn("crate", rt.read_json(self.man)["models"])
        self.assertEqual(rt.sha(Path(result["backup"])), original)
        self.assertTrue((self.man.parent / rt.read_json(self.man)["models"]["crate"]["file"]).exists())

    def test_stale_plan_and_modified_asset(self):
        _, token, _, _ = rt.plan(self.stage, self.game)
        self.man.write_text('{"v":1,"models":{},"note":"changed"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            rt.apply(self.stage, self.game, token)
        (self.stage / "crate.glb").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            rt.plan(self.stage, self.game)

    def test_path_traversal(self):
        f = self.stage / "stage.json"
        d = rt.read_json(f)
        d["models"]["crate"]["file"] = "../crate.glb"
        f.write_text(json.dumps(d), encoding="utf-8")
        with self.assertRaises(ValueError):
            rt.plan(self.stage, self.game)

if __name__ == "__main__":
    unittest.main()
