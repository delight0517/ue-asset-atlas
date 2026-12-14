"""Mixamo bridge: prepare an upload FBX (headless) and bring the rigged FBX back.

As a Blender add-on it adds View3D > N panel > Atlas > "Mixamo 결과 가져오기".
The Substance Painter plug-in runs the same file headless:
    blender -b --factory-startup --python atlas_mixamo_bridge.py -- --job job.json
Mixamo has no public upload API, so uploading itself stays manual on mixamo.com.
"""

bl_info = {
    "name": "Atlas Mixamo Bridge",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 1, 0),
    "location": "View3D > Sidebar > Atlas > Mixamo",
    "description": "Prepare a Mixamo upload FBX and import the rigged result",
    "category": "Import-Export",
}

import glob
import json
import math
import os
import re
import sys

import bmesh
import bpy
from bpy.props import StringProperty
from bpy.types import Operator, Panel
from mathutils import Matrix, Vector

MAX_TEXTURE = 2048
MANY_FACES = 100_000


# ---------------------------------------------------------------- prepare (headless)

def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def _import_mesh(path: str) -> list:
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    else:
        raise RuntimeError(f"지원하지 않는 메시 형식: {ext}")
    return [o for o in bpy.data.objects if o not in before]


def _single_mesh(objects: list):
    """Join every mesh, bake parent transforms into it and drop everything else."""
    meshes = [o for o in objects if o.type == "MESH" and o.data.polygons]
    if not meshes:
        raise RuntimeError("메시가 없습니다")
    for obj in meshes:
        world = obj.matrix_world.copy()
        for mod in list(obj.modifiers):
            obj.modifiers.remove(mod)
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        obj.parent = None
        obj.data.transform(world)
        if world.determinant() < 0:
            obj.data.flip_normals()
        obj.matrix_world = Matrix.Identity(4)
    for obj in list(bpy.data.objects):
        if obj not in meshes:
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    return meshes[0], len(meshes)


def _bounds(points):
    lo = Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    hi = Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    return lo, hi


def _turn(obj, degrees: float):
    if degrees % 360:
        obj.data.transform(Matrix.Rotation(math.radians(degrees), 4, "Z"))


def _auto_turn(obj, issues: list) -> int:
    """Degrees about Z that put the arms along X and the toes toward -Y."""
    points = [v.co.copy() for v in obj.data.vertices]
    lo, hi = _bounds(points)
    height = hi.z - lo.z
    base = 90 if (hi.y - lo.y) > (hi.x - lo.x) * 1.15 else 0
    turned = [Matrix.Rotation(math.radians(base), 4, "Z") @ p for p in points]
    feet = [p.y for p in turned if p.z - lo.z <= height * 0.04]
    shins = [p.y for p in turned if height * 0.10 <= p.z - lo.z <= height * 0.22]
    if feet and shins:
        lean = (min(feet) + max(feet)) / 2 - (min(shins) + max(shins)) / 2
        if abs(lean) > height * 0.012:
            return base + (180 if lean > 0 else 0)
    issues.append("정면 방향을 확신할 수 없습니다. Mixamo 미리보기에서 뒤를 보면 '정면 회전'을 180°로 바꿔 다시 보내세요.")
    return base


def _pose(obj):
    points = [v.co for v in obj.data.vertices]
    lo, hi = _bounds(points)
    height, width = hi.z - lo.z, hi.x - lo.x
    center = (lo.x + hi.x) / 2

    def band(near, far):
        found = [p.z for p in points if width * near <= abs(p.x - center) <= width * far]
        return (min(found) + max(found)) / 2 if found else None

    ratio = width / height if height else 0.0
    hand, forearm = band(0.46, 0.51), band(0.34, 0.38)
    if hand is None or forearm is None or ratio < 0.45:
        return "unknown", ratio, 0.0
    # Downward slope of the arm, so big heads, plumes and short legs do not matter.
    angle = math.degrees(math.atan2(forearm - hand, width * 0.12))
    if -20 <= angle <= 20:
        return "T", ratio, angle
    if 20 < angle <= 65:
        return "A", ratio, angle
    return "unknown", ratio, angle


def _loose_parts(mesh, height: float) -> int:
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=max(height, 1e-6) * 1e-5)
    seen, parts = set(), 0
    for vert in bm.verts:
        if vert in seen:
            continue
        parts += 1
        stack = [vert]
        seen.add(vert)
        while stack:
            for edge in stack.pop().link_edges:
                for other in edge.verts:
                    if other not in seen:
                        seen.add(other)
                        stack.append(other)
    bm.free()
    return parts


def _apply_textures(obj, textures: dict, tex_dir: str, issues: list) -> int:
    """One embeddable base-color material per slot, matched by Texture Set name."""
    os.makedirs(tex_dir, exist_ok=True)
    by_key = {_key(k): v for k, v in textures.items() if v and os.path.isfile(v)}
    used, missing = 0, []
    slots = obj.material_slots
    for index, slot in enumerate(slots):
        name = slot.material.name if slot.material else f"slot{index}"
        path = by_key.get(_key(name)) or by_key.get(_key(re.sub(r"\.\d{3}$", "", name)))
        if not path and len(slots) == 1 and len(by_key) == 1:
            path = next(iter(by_key.values()))
        if not path:
            missing.append(name)
            continue
        image = bpy.data.images.load(path, check_existing=False)
        largest = max(image.size)
        if largest > MAX_TEXTURE:
            image.scale(*(max(1, round(s * MAX_TEXTURE / largest)) for s in image.size))
        target = os.path.join(tex_dir, os.path.basename(path))
        image.filepath_raw, image.file_format = target, "PNG"
        image.save()
        material = bpy.data.materials.new(f"{name}_mixamo")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        node = nodes.new("ShaderNodeTexImage")
        node.image = image
        bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
        material.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
        slot.material = material
        used += 1
    if missing:
        issues.append("BaseColor가 없어 회색으로 올라가는 재질: " + ", ".join(missing))
    return used


def prepare(job: dict) -> dict:
    out_dir = job["out_dir"]
    name = re.sub(r'[<>:"/\\|?*]+', "_", job.get("name") or "character").strip(" .") or "character"
    os.makedirs(out_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj, mesh_count = _single_mesh(_import_mesh(job["mesh"]))
    obj.name = obj.data.name = name
    issues: list = []

    rotate = job.get("rotate", "auto")
    degrees = _auto_turn(obj, issues) if rotate == "auto" else int(rotate)
    _turn(obj, degrees)

    lo, hi = _bounds([v.co for v in obj.data.vertices])
    height = hi.z - lo.z
    if height <= 0 or height < max(hi.x - lo.x, hi.y - lo.y) * 0.6:
        issues.append("세로보다 가로가 훨씬 깁니다. 서 있는 사람형 캐릭터인지, 위쪽 축이 맞는지 확인하세요.")
    scale = 1.0
    if height > 0 and not 0.5 <= height <= 2.5:
        scale = 1.75 / height
        issues.append(f"키 {height:.3g} m → 1.75 m로 크기를 맞췄습니다.")
    obj.data.transform(
        Matrix.Scale(scale, 4) @ Matrix.Translation((-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z))
    )
    obj.data.update()
    height *= scale

    pose, ratio, arm_angle = _pose(obj)
    if pose == "unknown":
        issues.append("T/A 포즈로 보이지 않습니다(팔이 내려갔거나 사람형이 아님). 자동 리깅이 실패할 수 있습니다.")
    parts = _loose_parts(obj.data, height)
    if parts > 1:
        issues.append(f"서로 떨어진 메시 조각이 {parts}개입니다(하나로 합쳐 보냈지만 붙어 있지 않으면 리깅이 어긋날 수 있음).")
    faces = len(obj.data.polygons)
    if faces > MANY_FACES:
        issues.append(f"면이 {faces:,}개입니다. 업로드가 느리거나 실패하면 줄여 주세요.")

    textured = _apply_textures(obj, job.get("textures") or {}, os.path.join(out_dir, "textures"), issues)

    fbx = os.path.join(out_dir, f"{name}_mixamo.fbx")
    obj.select_set(True)
    bpy.ops.export_scene.fbx(
        filepath=fbx,
        use_selection=True,
        object_types={"MESH"},
        apply_scale_options="FBX_SCALE_ALL",
        path_mode="COPY",
        embed_textures=True,
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        bake_anim=False,
    )
    report = {
        "ok": os.path.isfile(fbx),
        "fbx": fbx,
        "height_m": round(height, 3),
        "rotated_deg": degrees % 360,
        "pose": pose,
        "width_over_height": round(ratio, 3),
        "arm_down_deg": round(arm_angle, 1),
        "source_meshes": mesh_count,
        "loose_parts": parts,
        "faces": faces,
        "textured_materials": textured,
        "size_mb": round(os.path.getsize(fbx) / 1048576, 2),
        "issues": issues,
    }
    return report


def _cli(argv: list) -> int:
    job_path = argv[argv.index("--job") + 1]
    with open(job_path, "r", encoding="utf-8") as f:
        job = json.load(f)
    try:
        report = prepare(job)
    except Exception as exc:  # the caller only sees the report file
        report = {"ok": False, "error": str(exc)}
    with open(job["report"], "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("ATLAS_MIXAMO", json.dumps(report, ensure_ascii=True))
    return 0 if report["ok"] else 1


# ---------------------------------------------------------------- import (add-on)

def _latest_download() -> str:
    folder = os.path.join(os.path.expanduser("~"), "Downloads")
    files = glob.glob(os.path.join(folder, "*.fbx"))
    return max(files, key=os.path.getmtime) if files else folder + os.sep


class ATLAS_OT_mixamo_import(Operator):
    bl_idname = "atlas.mixamo_import"
    bl_label = "Mixamo 결과 가져오기"
    bl_description = "Mixamo에서 받은 리깅 FBX를 가져옵니다 (다운로드 폴더의 최신 FBX가 미리 선택됨)"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.fbx", options={"HIDDEN"})

    def invoke(self, context, event):
        self.filepath = _latest_download()
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if not os.path.isfile(self.filepath):
            self.report({"ERROR"}, "FBX 파일을 고르세요")
            return {"CANCELLED"}
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=self.filepath, ignore_leaf_bones=True)
        new = [o for o in bpy.data.objects if o not in before]
        rigs = [o for o in new if o.type == "ARMATURE"]
        if not rigs:
            self.report({"WARNING"}, "가져왔지만 뼈대가 없습니다. Mixamo에서 'With Skin'으로 받았는지 확인하세요")
        else:
            self.report({"INFO"}, f"뼈 {len(rigs[0].data.bones)}개 리그를 가져왔습니다")
        return {"FINISHED"}


class ATLAS_PT_mixamo(Panel):
    bl_label = "Mixamo"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Atlas"

    def draw(self, context):
        self.layout.operator(ATLAS_OT_mixamo_import.bl_idname, icon="ARMATURE_DATA")
        self.layout.operator("wm.url_open", text="mixamo.com 열기").url = "https://www.mixamo.com/"


_CLASSES = (ATLAS_OT_mixamo_import, ATLAS_PT_mixamo)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__" and "--job" in sys.argv:
    sys.exit(_cli(sys.argv))
