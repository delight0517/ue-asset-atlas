bl_info = {
    "name": "UE Asset Atlas ZIP Drop Importer",
    "author": "UE Asset Atlas",
    "version": (1, 0, 2),
    "blender": (4, 1, 0),
    "location": "3D View > Sidebar > Asset Atlas",
    "description": "Drop asset ZIPs, import FBX scenes and automatically map PBR textures",
    "category": "Import-Export",
    "license": "SPDX:GPL-3.0-or-later",
}

import os
import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

import bpy
from bpy.props import CollectionProperty, StringProperty
from bpy.types import Operator, Panel, FileHandler
from bpy_extras.io_utils import ImportHelper
from mathutils import Vector

ASSET_ROOT_SUFFIX = "_Assets"
ASSET_COLLECTION_NAME = "Imported Assets"
SUPPORTED_TEXTURES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".bmp", ".exr", ".dds", ".webp"}
MAX_ARCHIVE_ENTRIES = 2000
MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024


def _safe_name(value):
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value)).strip("._ ")
    return value[:80] or "Asset"


def _unique_folder(parent, base):
    parent = Path(parent)
    candidate = parent / _safe_name(base)
    index = 2
    while candidate.exists():
        candidate = parent / f"{_safe_name(base)}_{index:02d}"
        index += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def _blend_asset_root():
    blend_path = bpy.data.filepath
    if not blend_path:
        raise RuntimeError("먼저 현재 Blender 파일을 저장하세요.")
    blend_path = Path(bpy.path.abspath(blend_path)).resolve()
    folder = blend_path.parent / f"{blend_path.stem}{ASSET_ROOT_SUFFIX}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _supported_member(info):
    suffix = Path(info.filename.replace("\\", "/")).suffix.lower()
    return suffix == ".fbx" or suffix in SUPPORTED_TEXTURES


def _extract_zip(zip_path):
    zip_path = Path(zip_path)
    if not zip_path.is_file() or not zipfile.is_zipfile(zip_path):
        raise RuntimeError(f"ZIP 파일을 열 수 없습니다: {zip_path.name}")

    with zipfile.ZipFile(zip_path) as archive:
        infos = [item for item in archive.infolist() if not item.is_dir()]
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise RuntimeError(f"파일 수 제한({MAX_ARCHIVE_ENTRIES})을 초과했습니다.")
        total_size = sum(item.file_size for item in infos)
        if total_size > MAX_UNPACKED_BYTES:
            raise RuntimeError("압축 해제 용량이 2 GiB 제한을 넘습니다.")

        accepted = []
        ignored = 0
        for info in infos:
            raw_name = info.filename.replace("\\", "/")
            member = PurePosixPath(raw_name)
            mode = (info.external_attr >> 16) & 0xFFFF
            if member.is_absolute() or any(part in ("", ".", "..") for part in member.parts) or ":" in raw_name:
                raise RuntimeError(f"안전하지 않은 ZIP 경로가 있어 중단했습니다: {info.filename}")
            if stat.S_ISLNK(mode):
                raise RuntimeError(f"ZIP에 심볼릭 링크가 있어 중단했습니다: {info.filename}")
            if info.flag_bits & 0x1:
                raise RuntimeError("암호화된 ZIP은 지원하지 않습니다.")
            if _supported_member(info):
                accepted.append((info, member))
            else:
                ignored += 1

        fbx_items = [(info, member) for info, member in accepted if member.suffix.lower() == ".fbx"]
        if not fbx_items:
            raise RuntimeError("ZIP 안에서 FBX 모델을 찾지 못했습니다.")
        if len(fbx_items) > 50:
            raise RuntimeError("ZIP 하나에는 FBX를 최대 50개까지 넣을 수 있습니다.")

        asset_folder = _unique_folder(_blend_asset_root(), zip_path.stem)
        for info, member in accepted:
            clean_parts = [_safe_name(part) for part in member.parts]
            target = asset_folder.joinpath(*clean_parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info, "r") as source, open(target, "wb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)

    return asset_folder, [asset_folder.joinpath(*[_safe_name(part) for part in member.parts]) for _, member in fbx_items], ignored



def _atlas_texture_key(path):
    stem = Path(path).stem.lower()
    stem = re.sub(r"^(t_|tex_|texture_)", "", stem)
    suffixes = (("_ambientocclusion","ao"),("_ambient_occlusion","ao"),("_occlusion","ao"),("_basecolor","base_color"),("_base_color","base_color"),("_albedo","base_color"),("_diffuse","base_color"),("_roughness","roughness"),("_metallic","metallic"),("_metalness","metallic"),("_normaldx","normal_dx"),("_normalgl","normal"),("_normal","normal"),("_nrm","normal"),("_rough","roughness"),("_metal","metallic"),("_ao","ao"),("_orm","orm"),("_arm","arm"),("_mra","mra"),("_color","base_color"),("_diff","base_color"),("_bc","base_color"),("_n","normal"),("_r","roughness"),("_m","metallic"))
    for suffix, role in suffixes:
        if stem.endswith(suffix):
            return stem[:-len(suffix)].strip("_.- "), role
    return None, None

def _atlas_normalize_key(value):
    value = re.sub(r"^(m_|mi_|material_|t_|tex_|texture_)", "", value.lower())
    return re.sub(r"[^a-z0-9]+", "", value)

def _atlas_material_maps(material, asset_name, image_paths):
    groups = {}
    for path in sorted(image_paths):
        key, role = _atlas_texture_key(path)
        if role:
            groups.setdefault(key, {})[role] = path
    if not groups:
        return {}
    mat_key, asset_key = _atlas_normalize_key(material.name), _atlas_normalize_key(asset_name)
    selected = [maps for key, maps in groups.items() if _atlas_normalize_key(key) and (_atlas_normalize_key(key) in mat_key or mat_key in _atlas_normalize_key(key) or _atlas_normalize_key(key) == asset_key)]
    if not selected and len(groups) == 1:
        selected = list(groups.values())
    merged = {}
    for item in selected:
        merged.update(item)
    return merged

def _atlas_image(path, non_color):
    image = bpy.data.images.load(str(path), check_existing=True)
    try:
        image.colorspace_settings.name = "Non-Color" if non_color else "sRGB"
    except TypeError:
        pass
    return image

def _atlas_link_pbr_maps(material, asset_name, image_paths):
    if not material or not material.use_nodes:
        return
    maps = _atlas_material_maps(material, asset_name, image_paths)
    if not maps:
        return
    nodes, links = material.node_tree.nodes, material.node_tree.links
    for node in list(nodes):
        if node.get("ue_asset_atlas_role"):
            nodes.remove(node)
    bsdf = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None) or nodes.new("ShaderNodeBsdfPrincipled")
    output = next((node for node in nodes if node.type == "OUTPUT_MATERIAL"), None) or nodes.new("ShaderNodeOutputMaterial")
    if not bsdf.outputs["BSDF"].is_linked:
        links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    def tex(role, y, non_color):
        path = maps.get(role)
        if not path: return None
        node = nodes.new("ShaderNodeTexImage")
        node.label = "Asset Atlas: " + role.replace("_", " ").title()
        node["ue_asset_atlas_role"] = role
        node.image = _atlas_image(path, non_color)
        node.location = (bsdf.location.x - 420, bsdf.location.y + y)
        return node
    base = tex("base_color", 260, False)
    if base: links.new(base.outputs["Color"], bsdf.inputs["Base Color"])
    normal = tex("normal", 60, True) or tex("normal_dx", 60, True)
    if normal:
        nmap = nodes.new("ShaderNodeNormalMap")
        nmap["ue_asset_atlas_role"] = "normal_map"
        nmap.location = (bsdf.location.x - 200, bsdf.location.y - 40)
        links.new(normal.outputs["Color"], nmap.inputs["Color"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    for role, socket, y in (("roughness","Roughness",-150),("metallic","Metallic",-280)):
        node = tex(role, y, True)
        if node: links.new(node.outputs["Color"], bsdf.inputs[socket])
    packed_role = next((r for r in ("orm","arm","mra") if r in maps), None)
    ao_node, ao_output = None, "Color"
    if packed_role:
        packed = tex(packed_role, -430, True)
        sep = nodes.new("ShaderNodeSeparateColor")
        sep.mode = "RGB"; sep["ue_asset_atlas_role"] = "packed_channels"
        sep.location = (bsdf.location.x - 200, bsdf.location.y - 430)
        links.new(packed.outputs["Color"], sep.inputs["Color"])
        ao_chan, rough_chan, metal_chan = (("Blue","Green","Red") if packed_role == "mra" else ("Red","Green","Blue"))
        ao_node, ao_output = (None if maps.get("ao") else sep), ao_chan
        if not maps.get("roughness"): links.new(sep.outputs[rough_chan], bsdf.inputs["Roughness"])
        if not maps.get("metallic"): links.new(sep.outputs[metal_chan], bsdf.inputs["Metallic"])
    else:
        ao_node = tex("ao", -560, True)
    if ao_node:
        mix = nodes.new("ShaderNodeMixRGB")
        mix.blend_type = "MULTIPLY"; mix.inputs["Fac"].default_value = 1.0
        mix.label = "Asset Atlas: AO × Base Color"; mix["ue_asset_atlas_role"] = "ao_multiply"
        mix.location = (bsdf.location.x - 200, bsdf.location.y + 260)
        color = bsdf.inputs["Base Color"]
        old = color.links[0].from_socket if color.is_linked else None
        if old: links.new(old, mix.inputs["Color1"])
        else: mix.inputs["Color1"].default_value = color.default_value
        links.new(ao_node.outputs[ao_output], mix.inputs["Color2"])
        links.new(mix.outputs["Color"], color)
    material.node_tree.update_tag()

def _atlas_link_imported_materials(objects, asset_folder, fbx_path):
    image_paths = [p for p in asset_folder.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_TEXTURES]
    for obj in objects:
        if obj.type == "MESH":
            for slot in obj.material_slots:
                _atlas_link_pbr_maps(slot.material, Path(fbx_path).stem, image_paths)

def _fbx_import(filepath):
    if hasattr(bpy.ops.wm, "fbx_import"):
        bpy.ops.wm.fbx_import(filepath=str(filepath), use_anim=True, use_custom_normals=True)
    elif hasattr(bpy.ops.import_scene, "fbx"):
        bpy.ops.import_scene.fbx(filepath=str(filepath), use_anim=True, use_custom_normals=True)
    else:
        raise RuntimeError("이 Blender 설치에서 FBX 가져오기를 사용할 수 없습니다.")


def _collection_get_or_create(name, parent=None):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
    if parent is None:
        parent = bpy.context.scene.collection
    if parent.children.get(collection.name) is None:
        parent.children.link(collection)
    return collection


def _world_bounds(objects):
    points = []
    for obj in objects:
        if obj.type not in {"MESH", "CURVE", "FONT", "SURFACE", "META"}:
            continue
        try:
            points.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
        except (AttributeError, TypeError, ValueError):
            continue
    if not points:
        return None
    return Vector((min(point.x for point in points), min(point.y for point in points), min(point.z for point in points))), Vector((max(point.x for point in points), max(point.y for point in points), max(point.z for point in points)))


def _move_to_collection(objects, collection):
    for obj in objects:
        for old_collection in list(obj.users_collection):
            if old_collection != collection:
                old_collection.objects.unlink(obj)
        if collection.objects.get(obj.name) is None:
            collection.objects.link(obj)


def _next_placement_x(context, spacing):
    existing = _world_bounds(list(bpy.context.scene.objects))
    cursor = context.scene.cursor.location
    if existing:
        return max(cursor.x, existing[1].x + spacing)
    return cursor.x


def _import_archive(context, archive_path, placement_x, spacing):
    asset_folder, fbx_files, ignored = _extract_zip(archive_path)
    root_collection = _collection_get_or_create(ASSET_COLLECTION_NAME)
    imported_objects = []
    for index, fbx_path in enumerate(fbx_files, start=1):
        before = set(bpy.data.objects)
        _fbx_import(fbx_path)
        new_objects = [obj for obj in bpy.data.objects if obj not in before]
        _atlas_link_imported_materials(new_objects, asset_folder, fbx_path)
        if not new_objects:
            raise RuntimeError(f"FBX를 가져왔지만 오브젝트가 생성되지 않았습니다: {fbx_path.name}")

        collection_name = _safe_name(asset_folder.name if len(fbx_files) == 1 else f"{asset_folder.name}_{fbx_path.stem}")
        if bpy.data.collections.get(collection_name):
            collection_name = _safe_name(f"{collection_name}_{index:02d}")
        asset_collection = bpy.data.collections.new(collection_name)
        root_collection.children.link(asset_collection)
        _move_to_collection(new_objects, asset_collection)

        bounds = _world_bounds(new_objects)
        if bounds:
            minimum, maximum = bounds
            desired_minimum = Vector((placement_x, context.scene.cursor.location.y, context.scene.cursor.location.z))
            delta = desired_minimum - minimum
            for obj in new_objects:
                if obj.parent is None:
                    obj.location += delta
            width = max(maximum.x - minimum.x, 0.25)
            placement_x += width + spacing
        imported_objects.extend(new_objects)

    return imported_objects, ignored, asset_folder, placement_x


class ATLAS_OT_import_zip_assets(Operator, ImportHelper):
    bl_idname = "atlas.import_zip_assets"
    bl_label = "ZIP 에셋 가져오기"
    bl_description = "ZIP에서 FBX와 텍스처를 안전하게 풀고 현재 씬에 배치합니다"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={"HIDDEN"})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={"SKIP_SAVE", "HIDDEN"})
    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE", "HIDDEN"})

    def invoke(self, context, event):
        if self.filepath:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        paths = []
        if self.filepath and os.path.isfile(self.filepath):
            paths.append(self.filepath)
        if self.directory and self.files:
            paths.extend(os.path.join(self.directory, item.name) for item in self.files)
        paths = list(dict.fromkeys(paths))
        if not paths:
            self.report({"ERROR"}, "가져올 ZIP 파일을 선택하거나 3D 뷰에 드롭하세요.")
            return {"CANCELLED"}

        spacing = 2.0
        placement_x = _next_placement_x(context, spacing)
        successes = []
        errors = []
        ignored_total = 0
        for archive_path in paths:
            try:
                imported, ignored, asset_folder, placement_x = _import_archive(context, archive_path, placement_x, spacing)
                ignored_total += ignored
                successes.append(f"{Path(archive_path).name}: {len(imported)}개 오브젝트 → {asset_folder.name}")
            except Exception as exc:
                errors.append(f"{Path(archive_path).name}: {exc}")

        if successes:
            try:
                organized = bpy.ops.atlas.organize_textures()
                if "FINISHED" not in organized:
                    errors.append("텍스처 경로 정리가 완료되지 않았습니다.")
            except Exception as exc:
                errors.append(f"텍스처 정리: {exc}")
            message = "가져오기 완료 — " + "; ".join(successes)
            if ignored_total:
                message += f" (지원하지 않는 파일 {ignored_total}개 건너뜀)"
            self.report({"INFO"}, message[:240])
        if errors:
            self.report({"WARNING"}, "일부 ZIP 실패: " + "; ".join(errors)[:220])
        return {"FINISHED"} if successes else {"CANCELLED"}


class ATLAS_FH_zip_assets(FileHandler):
    bl_idname = "ATLAS_FH_zip_assets"
    bl_label = "Asset Atlas ZIP 에셋"
    bl_import_operator = "atlas.import_zip_assets"
    bl_file_extensions = ".zip"

    @classmethod
    def poll_drop(cls, context):
        return bool(context.area and context.area.type == "VIEW_3D" and context.region and context.region.type == "WINDOW")


class ATLAS_OT_organize_textures(Operator):
    bl_idname = "atlas.organize_textures"
    bl_label = "텍스처 파일 정리"
    bl_description = "현재 씬에서 참조하는 외부 텍스처를 Blend 옆 정리 폴더로 복사하고 경로를 다시 연결합니다"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            asset_root = _blend_asset_root()
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        texture_root = asset_root / "Textures"
        copied = 0
        already_organized = 0
        missing = []
        for image in list(bpy.data.images):
            if image.source != "FILE" or not image.filepath:
                continue
            source = Path(bpy.path.abspath(image.filepath)).resolve()
            if not source.is_file():
                missing.append(image.name)
                continue
            if asset_root == source or asset_root in source.parents:
                already_organized += 1
                continue

            parent_name = source.parent.parent.name if source.parent.name.lower().endswith(".fbm") else source.parent.name
            group = texture_root / _safe_name(parent_name)
            group.mkdir(parents=True, exist_ok=True)
            target = group / _safe_name(source.name)
            if target.exists():
                if target.stat().st_size == source.stat().st_size and _file_hash(target) == _file_hash(source):
                    already_organized += 1
                else:
                    target = group / f"{source.stem}_{_file_hash(source)[:8]}{source.suffix.lower()}"
                    if not target.exists():
                        shutil.copy2(source, target)
                        copied += 1
            else:
                shutil.copy2(source, target)
                copied += 1

            image.filepath = bpy.path.relpath(str(target))
            image.reload()

        message = f"텍스처 정리: 복사 {copied}, 이미 정리됨 {already_organized}, 원본 누락 {len(missing)}"
        if missing:
            message += " — " + ", ".join(missing[:4])
        self.report({"INFO"}, message[:240])
        return {"FINISHED"}


def _file_hash(path):
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ATLAS_PT_zip_asset_drop(Panel):
    bl_label = "Asset Atlas"
    bl_idname = "ATLAS_PT_zip_asset_drop"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Atlas"

    def draw(self, context):
        layout = self.layout
        layout.operator(ATLAS_OT_import_zip_assets.bl_idname, icon="IMPORT")
        layout.operator(ATLAS_OT_organize_textures.bl_idname, icon="FILE_FOLDER")
        layout.label(text="1. Explorer에서 ZIP을 3D 뷰로 드롭")
        layout.label(text="2. FBX와 텍스처 자동 추출")
        layout.label(text="3. Imported Assets 컬렉션에 배치")


_CLASSES = (ATLAS_OT_import_zip_assets, ATLAS_FH_zip_assets, ATLAS_OT_organize_textures, ATLAS_PT_zip_asset_drop)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass


if __name__ == "__main__":
    register()






