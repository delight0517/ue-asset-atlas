"""Import a proceduralSnapshot JSON into an editable Blender scene."""
import argparse
import base64
import json
from pathlib import Path
import sys
import tempfile

import bpy
from mathutils import Matrix, Vector

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--snapshot", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.out.exists():
        raise ValueError("Output already exists")
    data = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    if data.get("schema") != "atlas.pangpang.procedural.v1":
        raise ValueError("Unsupported snapshot")
    slots = data["slots"]
    if set(slots) != {"crate", "barrel", "rock", "edgeRock", "palm", "flag", "lantern"}:
        raise ValueError("Incomplete slot set")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    images = {}
    def material(spec, name):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        color = spec["color"]
        def linear(n):
            v = n / 255
            return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        bsdf.inputs["Base Color"].default_value = tuple(linear((color >> k) & 255) for k in (16, 8, 0)) + (1,)
        bsdf.inputs["Roughness"].default_value = spec["roughness"]
        bsdf.inputs["Metallic"].default_value = spec["metallic"]
        tex = spec.get("texture")
        if tex:
            if not tex.startswith("data:image/png;base64,"):
                raise ValueError("Expected embedded PNG")
            if tex not in images:
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "texture.png"
                    path.write_bytes(base64.b64decode(tex.split(",", 1)[1], validate=True))
                    image = bpy.data.images.load(str(path), check_existing=False)
                    image.pack()
                    images[tex] = image
            node = mat.node_tree.nodes.new("ShaderNodeTexImage")
            node.image = images[tex]
            mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
        return mat
    for index, (slot, parts) in enumerate(slots.items()):
        col = bpy.data.collections.new("PP__" + slot)
        bpy.context.scene.collection.children.link(col)
        root = bpy.data.objects.new(col.name, None)
        col.objects.link(root)
        root.location = ((index % 4) * 4, (index // 4) * 4, 0)
        for n, part in enumerate(parts):
            mat = Matrix([part["matrix"][i:i+4] for i in range(0, 16, 4)]).transposed()
            pos = part["positions"]
            vertices = []
            for i in range(0, len(pos), 3):
                v = mat @ Vector(pos[i:i+3])
                vertices.append((v.x, -v.z, v.y))
            indices = part["indices"] or list(range(len(vertices)))
            faces = [indices[i:i+3] for i in range(0, len(indices), 3)]
            mesh = bpy.data.meshes.new(slot + "_" + str(n))
            mesh.from_pydata(vertices, [], faces)
            mesh.update()
            obj = bpy.data.objects.new(mesh.name, mesh)
            col.objects.link(obj)
            obj.parent = root
            for m, spec in enumerate(part["materials"]):
                mesh.materials.append(material(spec, slot + "_mat_" + str(m)))
            for group in part["groups"]:
                if len(mesh.materials) > 1:
                    for face in mesh.polygons[group["start"] // 3:(group["start"] + group["count"]) // 3]:
                        face.material_index = group["materialIndex"]
            if part.get("uv"):
                uv = mesh.uv_layers.new(name="UVMap")
                coords = part["uv"]
                for loop in mesh.loops:
                    i = loop.vertex_index * 2
                    uv.data[loop.index].uv = coords[i:i+2]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out.resolve()))

if __name__ == "__main__":
    main()
