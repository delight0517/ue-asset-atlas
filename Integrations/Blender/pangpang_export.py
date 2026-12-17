"""Run inside Blender with --python pangpang_export.py -- --stage DIR."""
import bpy
import hashlib
import json
import re
import sys
from pathlib import Path
from mathutils import Matrix, Vector

SLOTS = {"crate", "barrel", "rock", "edgeRock", "palm", "flag", "lantern"}

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2 or args[0] != "--stage":
        raise ValueError("Expected -- --stage DIR")
    stage = Path(args[1]).resolve()
    if not bpy.data.filepath:
        raise ValueError("Save the source blend before exporting")
    source = Path(bpy.data.filepath).resolve(strict=True)
    if stage.exists() and any(stage.iterdir()):
        raise ValueError("Stage must be empty")
    collections = []
    for col in bpy.data.collections:
        if col.name.startswith("PP__"):
            slot = col.name[4:]
            if slot not in SLOTS:
                raise ValueError("Unsupported slot " + slot)
            root = bpy.data.objects.get(col.name)
            if root is None or root.name not in col.all_objects:
                raise ValueError("Missing root object " + col.name)
            objects = [o for o in col.all_objects if o.type == "MESH"]
            if not objects:
                raise ValueError("No meshes in " + col.name)
            collections.append((slot, root, objects))
    if not collections:
        raise ValueError("No PP__ collections found")
    stage.mkdir(parents=True, exist_ok=True)
    rows = {}
    selected = list(bpy.context.selected_objects)
    active = bpy.context.view_layer.objects.active
    try:
        for slot, root, objects in sorted(collections):
            # Translate only the top-level parents so child transforms follow once.
            members = set(root.users_collection)
            all_objects = set(bpy.data.collections["PP__" + slot].all_objects)
            tops = [o for o in all_objects if o.parent not in all_objects]
            original = {o: o.matrix_world.copy() for o in tops}
            offset = Matrix.Translation(-root.matrix_world.translation)
            try:
                for o in tops:
                    o.matrix_world = offset @ original[o]
                bpy.context.view_layer.update()
                bpy.ops.object.select_all(action="DESELECT")
                for o in objects:
                    o.select_set(True)
                bpy.context.view_layer.objects.active = objects[0]
                target = stage / (slot + ".glb")
                bpy.ops.export_scene.gltf(filepath=str(target), export_format="GLB",
                    use_selection=True, export_yup=True, export_apply=True)
            finally:
                for o, matrix in original.items():
                    o.matrix_world = matrix
                bpy.context.view_layer.update()
            rows[slot] = {"file": target.name, "sha256": digest(target)}
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for o in selected:
            o.select_set(True)
        bpy.context.view_layer.objects.active = active
    manifest = {"schema": "atlas.pangpang.stage.v1", "source": str(source),
                "source_sha256": digest(source), "models": rows}
    (stage / "stage.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

if __name__ == "__main__":
    main()
