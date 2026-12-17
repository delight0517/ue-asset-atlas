"""Export saved Blender sources and stage reversible PangPang GLB replacements."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

SLOTS = {"crate", "barrel", "rock", "edgeRock", "palm", "flag", "lantern"}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def glb_check(path):
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError("Truncated GLB")
    magic, version, size, length, kind = struct.unpack_from("<4sIIII", data)
    if magic != b"glTF" or version != 2 or size != len(data) or kind != 0x4E4F534A or 20 + length > size:
        raise ValueError("Invalid GLB 2")
    doc = json.loads(data[20:20+length].decode("utf-8").rstrip())
    if not doc.get("meshes"):
        raise ValueError("GLB contains no meshes")
    if set(doc.get("extensionsUsed", [])) & {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"}:
        raise ValueError("Compressed GLB requires an unsupported decoder")

def atomic_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def plan(stage, game):
    stage, game = stage.resolve(strict=True), game.resolve(strict=True)
    if not (game / "world3d.js").is_file() or not (game / "index.html").is_file():
        raise ValueError("Expected PangPang game directory")
    models = (game / "models").resolve(strict=True)
    if not models.is_relative_to(game):
        raise ValueError("Models directory outside game")
    manifest = models / "manifest.json"
    current = read_json(manifest)
    if current.get("v") != 1 or not isinstance(current.get("models"), dict):
        raise ValueError("Unsupported game manifest")
    packet = read_json(stage / "stage.json")
    if packet.get("schema") != "atlas.pangpang.stage.v1":
        raise ValueError("Unsupported stage")
    entries = packet.get("models")
    if not isinstance(entries, dict) or not entries or set(entries) - SLOTS:
        raise ValueError("Invalid slots")
    changes = {}
    for slot, entry in sorted(entries.items()):
        if entry.get("file") != slot + ".glb":
            raise ValueError("Unexpected file name")
        path = (stage / entry["file"]).resolve(strict=True)
        if path.parent != stage or sha(path) != entry.get("sha256"):
            raise ValueError("Stage file changed or outside stage")
        glb_check(path)
        name = slot + "-" + sha(path)[:16] + ".glb"
        target = models / name
        if target.exists() and sha(target) != sha(path):
            raise ValueError("Version collision")
        changes[slot] = {"file": name, "sha256": sha(path)}
    proposal = {"manifest_sha256": sha(manifest), "changes": changes}
    token = hashlib.sha256(json.dumps(proposal, sort_keys=True).encode()).hexdigest()
    return proposal, token, models, current

def apply(stage, game, token):
    proposal, actual, models, current = plan(stage, game)
    if actual != token:
        raise ValueError("Plan changed; preview again")
    backup = models / (".atlas-backup-" + proposal["manifest_sha256"] + ".json")
    manifest = models / "manifest.json"
    if not backup.exists():
        with backup.open("xb") as f:
            f.write(manifest.read_bytes())
    for slot, entry in proposal["changes"].items():
        dest = models / entry["file"]
        if not dest.exists():
            with dest.open("xb") as out, (stage / (slot + ".glb")).open("rb") as src:
                shutil.copyfileobj(src, out)
        if sha(dest) != entry["sha256"]:
            raise ValueError("Copied file checksum mismatch")
        prior = current["models"].get(slot, {})
        current["models"][slot] = {**prior, "file": entry["file"]}
    if sha(manifest) != proposal["manifest_sha256"]:
        raise ValueError("Manifest changed during apply")
    atomic_json(manifest, current)
    return {"backup": str(backup), "manifest_sha256": sha(manifest)}

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)
    e = sub.add_parser("export")
    e.add_argument("--blender", type=Path, required=True)
    e.add_argument("--blend", type=Path, required=True)
    e.add_argument("--stage", type=Path, required=True)
    for name in ("plan", "apply"):
        q = sub.add_parser(name)
        q.add_argument("--stage", type=Path, required=True)
        q.add_argument("--game", type=Path, required=True)
        if name == "apply":
            q.add_argument("--token", required=True)
    r = sub.add_parser("restore")
    r.add_argument("--game", type=Path, required=True)
    r.add_argument("--backup-sha", required=True)
    r.add_argument("--expected-sha", required=True)
    a = p.parse_args()
    if a.command == "export":
        script = Path(__file__).resolve().parents[1] / "Integrations/Blender/pangpang_export.py"
        subprocess.run([str(a.blender), "--background", "--factory-startup", str(a.blend.resolve(strict=True)),
                        "--python-exit-code", "1", "--python", str(script), "--", "--stage", str(a.stage.resolve())], check=True, timeout=180)
        if not (a.stage / "stage.json").is_file():
            raise RuntimeError("Blender did not produce stage.json")
        print(a.stage / "stage.json")
    elif a.command == "plan":
        proposal, token, _, _ = plan(a.stage, a.game)
        print(json.dumps({"plan": proposal, "token": token}, indent=2))
    elif a.command == "apply":
        print(json.dumps(apply(a.stage, a.game, a.token), indent=2))
    else:
        if not re.fullmatch(r"[a-f0-9]{64}", a.backup_sha) or not re.fullmatch(r"[a-f0-9]{64}", a.expected_sha):
            raise ValueError("Invalid hash")
        models = (a.game.resolve(strict=True) / "models").resolve(strict=True)
        if not models.is_relative_to(a.game.resolve()):
            raise ValueError("Invalid models path")
        manifest = models / "manifest.json"
        backup = models / (".atlas-backup-" + a.backup_sha + ".json")
        if sha(manifest) != a.expected_sha or sha(backup) != a.backup_sha:
            raise ValueError("Manifest or backup changed")
        atomic_json(manifest, read_json(backup))
        print("Restored", manifest)

if __name__ == "__main__":
    main()
