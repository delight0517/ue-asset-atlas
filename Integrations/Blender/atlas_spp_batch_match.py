"""Drop several Substance Painter .spp files on the 3D view and texture the objects already in the scene.

Each .spp is matched by the object names it carries. Objects sharing a mesh (Alt+D), objects inside
instanced collections and ``.001`` copies are textured too. No mesh is imported. Anything unmatched or
ambiguous is listed in the text block ``SPP 매칭 결과``.

Textures come from a Painter export of the .spp (the existing Live Link plug-in). This module reuses the
material builder of ``substance_painter_export``.
"""

bl_info = {
    "name": "Atlas .spp Batch Match",
    "version": (1, 0, 0),
    "blender": (4, 1, 0),
    "location": "3D View drag & drop / File > Import",
    "category": "Import-Export",
}

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time

import bpy
from bpy.props import CollectionProperty, StringProperty
from bpy.types import FileHandler, Operator, OperatorFileListElement

REPORT_NAME = "SPP 매칭 결과"
# Names Blender gives new primitives: "Cube.007" must never fall back to "Cube".
GENERIC = {"cube", "plane", "sphere", "uvsphere", "icosphere", "cylinder", "cone", "torus", "circle",
           "grid", "suzanne", "mesh", "object", "material"}
EXPORT_TIMEOUT = 240.0


# ---------------------------------------------------------------- reading a .spp

def read_spp_names(path: str) -> dict:
    """Object names and source mesh of a .spp (an HDF5 file whose scene block stores them as plain text)."""
    with open(path, "rb") as handle:
        data = handle.read()
    if not data.startswith(b"\x89HDF"):
        raise ValueError("Substance Painter 프로젝트 파일이 아닙니다")

    objects: list[str] = []
    for scene in re.finditer(rb"paint/scene\.assbin", data):
        start = data.find(b"RootNode", scene.start(), scene.start() + 4096)
        if start < 0:
            continue
        # Each node is stored as: length, name, ..., "ALG_PRE_PTV_TRANSFORM".
        block = data[start:start + 2_000_000]
        for tag in re.finditer(rb"ALG_PRE_PTV_TRANSFORM", block):
            head = block[max(0, tag.start() - 400):tag.start()]
            name = _last_prefixed_string(head)
            if name and name not in objects and not name.startswith(("ALG_", "RootNode")):
                objects.append(name)

    mesh_path = ""
    for url in re.findall(rb"file:///([^\x00-\x1f\"<>]{3,260}?\.(?:fbx|obj|glb|gltf))", data, re.IGNORECASE):
        mesh_path = url.decode("utf-8", "replace")
        break
    return {"objects": objects, "mesh_path": mesh_path}


def _last_prefixed_string(blob: bytes) -> str:
    """The last length-prefixed (uint32) readable string in ``blob``."""
    for start in range(len(blob) - 5, -1, -1):
        length = int.from_bytes(blob[start:start + 4], "little")
        if 2 <= length <= 63 and start + 4 + length <= len(blob):
            raw = blob[start + 4:start + 4 + length]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if text.isprintable() and any(c.isalpha() for c in text):
                return text
    return ""


# ---------------------------------------------------------------- matching

def _key(name: str) -> str:
    return name.strip().casefold()


def _bases(name: str) -> list[str]:
    """``name`` followed by the names left after removing Blender's ``.001`` suffixes."""
    result = [name]
    while True:
        stripped = re.sub(r"\.\d{3}$", "", result[-1])
        if stripped == result[-1] or _key(stripped) in GENERIC:
            return result
        result.append(stripped)


def _canonical(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)) if path else ""


def _claim(obj, spp: str, info: dict) -> int:
    """How strongly ``spp`` claims ``obj``: lower is stronger, 0 is none."""
    linked = obj.get("sp_project_path", "")
    if linked and _canonical(linked) == _canonical(spp):
        return 1
    names = {_key(n) for n in info["objects"]}
    if _key(obj.name) in names:
        return 2
    if any(_key(b) in names for b in _bases(obj.name)[1:]):
        return 3
    stripped = {_key(b) for n in info["objects"] for b in _bases(n)[1:]}
    if any(_key(b) in stripped for b in _bases(obj.name)):
        return 4
    return 0


def plan_matches(spp_paths: list[str], objects=None) -> tuple[dict, list[str], list[str]]:
    """Return ({spp: {"info": .., "meshes": [..]}}, ambiguous lines, unreadable lines)."""
    objects = [o for o in (bpy.data.objects if objects is None else objects)
               if o.type == "MESH" and o.library is None and not o.name.lower().endswith("_high")]
    plan, errors = {}, []
    for spp in spp_paths:
        try:
            info = read_spp_names(spp)
        except (OSError, ValueError) as exc:
            errors.append(f"{os.path.basename(spp)}: {exc}")
            continue
        plan[spp] = {"info": info, "meshes": []}

    best: dict = {}  # mesh -> (tier, {spp}, object name)
    for obj in objects:
        for spp, entry in plan.items():
            tier = _claim(obj, spp, entry["info"])
            if not tier:
                continue
            current = best.get(obj.data)
            if current is None or tier < current[0]:
                best[obj.data] = (tier, {spp}, obj.name)
            elif tier == current[0]:
                current[1].add(spp)

    ambiguous = []
    for mesh, (_tier, claimers, obj_name) in best.items():
        if len(claimers) > 1:
            files = ", ".join(sorted(os.path.basename(s) for s in claimers))
            ambiguous.append(f"{obj_name}: {files} 가 모두 해당됩니다 (적용 안 함)")
        else:
            plan[next(iter(claimers))]["meshes"].append(mesh)
    return plan, ambiguous, errors


def users_of(mesh) -> list:
    return [o for o in bpy.data.objects if o.type == "MESH" and o.data == mesh]


# ---------------------------------------------------------------- applying textures

def _exporter():
    """The installed Painter bridge add-on, which builds the materials."""
    for name in ("substance_painter_export",):
        module = sys.modules.get(name)
        if module is not None:
            return module
    import substance_painter_export
    return substance_painter_export


def find_manifest(spp: str, bridge_dir: str) -> tuple[str, bool]:
    """(newest export manifest of this .spp, True when it is not older than the .spp)."""
    spp_dir = os.path.dirname(os.path.abspath(spp))
    roots = [bridge_dir, os.path.join(spp_dir, "substance_painter"), spp_dir,
             os.path.join(os.path.expanduser("~"), "Documents", "AtlasPainterBridge")]
    candidates = []
    for root in roots:
        parent = os.path.join(root, "textures_from_painter")
        if os.path.isdir(parent):
            candidates += [os.path.join(parent, d, "sp_roundtrip_manifest.json") for d in os.listdir(parent)]
    newest, newest_time = "", 0.0
    for path in candidates:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            stamp = os.path.getmtime(path)
        except (OSError, ValueError):
            continue
        if _canonical(data.get("spp_path", "")) == _canonical(spp) and stamp > newest_time:
            newest, newest_time = path, stamp
    return newest, bool(newest) and newest_time >= os.path.getmtime(spp)


def apply_manifest(spp: str, meshes: list, manifest_path: str) -> tuple[list[str], list[str]]:
    """Put the exported textures of ``spp`` on ``meshes``. Returns (applied lines, problem lines)."""
    exporter = _exporter()
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    sets = [e for e in exporter._expand_combined_sets(manifest_path, manifest.get("texture_sets", ()))
            if e.get("channels")]
    stem = os.path.splitext(os.path.basename(spp))[0]
    if not sets:
        return [], [f"{stem}.spp: 내보내기에 텍스처가 없습니다"]

    built: dict = {}

    def material_for(entry):
        # One material per .spp and Texture Set, so a shared "Material" never bleeds onto other objects.
        name = f"{stem}__{entry['name']}"
        if name not in built:
            mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
            mat.use_nodes = True
            exporter._apply_pbr_to_material(
                mat, entry["channels"], normal_format=manifest.get("normal_format", "OpenGL"),
                is_udim=bool(manifest.get("use_udim", False)),
                include_height=not manifest.get("normal_includes_height", False))
            built[name] = mat
        return built[name]

    def set_key(name):
        # Slots already textured by an earlier drop are named "<stem>__<set>".
        return exporter._set_key(name.split("__", 1)[-1])

    by_key = {exporter._set_key(e["name"]): e for e in sets}
    applied, problems = [], []
    for mesh in meshes:
        users = users_of(mesh)
        label = users[0].name if users else mesh.name
        if not mesh.uv_layers:
            problems.append(f"{label}: UV가 없어 텍스처를 입힐 수 없습니다")
            continue
        slot_count = max([len(mesh.materials)] + [len(o.material_slots) for o in users])
        targets = {}
        for index in range(slot_count):
            mats = [mesh.materials[index] if index < len(mesh.materials) else None]
            mats += [o.material_slots[index].material for o in users if index < len(o.material_slots)]
            for mat in mats:
                if mat is not None and set_key(mat.name) in by_key:
                    targets[index] = by_key[set_key(mat.name)]
                    break
        if not targets:
            if len(sets) != 1:
                problems.append(f"{label}: Texture Set {[e['name'] for e in sets]} 중 어느 것인지 "
                                "재질 이름으로 알 수 없습니다 (적용 안 함)")
                continue
            targets = {index: sets[0] for index in range(max(slot_count, 1))}
        elif len(targets) < slot_count:
            problems.append(f"{label}: 재질 슬롯 {slot_count - len(targets)}개는 맞는 Texture Set이 없어 그대로 둠")

        while len(mesh.materials) < max(targets) + 1:
            mesh.materials.append(None)
        for index, entry in targets.items():
            mat = material_for(entry)
            mesh.materials[index] = mat
            for obj in users:
                if index < len(obj.material_slots) and obj.material_slots[index].link == "OBJECT":
                    obj.material_slots[index].material = mat
        for obj in users:
            obj["sp_project_path"] = spp
            obj["sp_roundtrip_manifest"] = manifest_path
        applied.append(f"{stem}.spp → {', '.join(o.name for o in users)}")
    return applied, problems


# ---------------------------------------------------------------- batch run

class Batch:
    """Runs the queue on a timer; Painter requests run on a worker thread."""

    def __init__(self, spp_paths: list[str]):
        exporter = _exporter()
        self.bridge_dir = exporter._bridge_dir()
        plan, ambiguous, errors = plan_matches(spp_paths)
        self.applied: list[str] = []
        self.problems: list[str] = ambiguous + errors
        self.jobs = []
        for spp, entry in plan.items():
            if not entry["meshes"]:
                names = ", ".join(entry["info"]["objects"]) or "(읽지 못함)"
                self.problems.append(f"{os.path.basename(spp)}: 씬에서 맞는 오브젝트를 못 찾음. 파일 안 이름: {names}")
                continue
            manifest, fresh = find_manifest(spp, self.bridge_dir)
            # Meshes are remembered by name: undo or a file load would invalidate references.
            self.jobs.append({"spp": spp, "meshes": [m.name for m in entry["meshes"]],
                              "manifest": manifest, "fresh": fresh})
        self.jobs.sort(key=lambda j: not j["fresh"])  # Ready ones first.
        self.painter_exe = ""
        self.launched = False
        self.opened_by_us = False
        self.worker = None
        self.results: queue.Queue = queue.Queue()
        self.stop = threading.Event()

    def _apply(self, job, manifest, note=""):
        meshes = [bpy.data.meshes[n] for n in job["meshes"] if n in bpy.data.meshes]
        try:
            applied, problems = apply_manifest(job["spp"], meshes, manifest)
        except Exception as exc:  # Report and go on with the other files.
            applied, problems = [], [f"{os.path.basename(job['spp'])}: 적용 실패 - {exc}"]
        self.applied += [line + note for line in applied]
        self.problems += problems

    def _give_up(self, job, reason):
        name = os.path.basename(job["spp"])
        if job["manifest"]:
            self._apply(job, job["manifest"], " (주의: .spp 저장 전의 예전 내보내기)")
            self.problems.append(f"{name}: 새로 내보내지 못해 예전 텍스처를 썼습니다 - {reason}")
        else:
            self.problems.append(f"{name}: 텍스처를 가져오지 못했습니다 - {reason}")

    def _start_painter(self, job) -> str:
        """Launch Painter when it is closed. Returns an error message or ""."""
        exporter = _exporter()
        if self.launched:
            return ""
        self.painter_exe = exporter.resolve_painter_exe("")
        running = exporter._painter_process_state(self.painter_exe)
        if running is False:
            if not self.painter_exe:
                return "Substance Painter 설치를 찾지 못했습니다"
            try:
                # No .spp argument: Steam asks for confirmation then. The plug-in opens the file.
                subprocess.Popen([self.painter_exe])
            except OSError as exc:
                return f"Painter 실행 실패: {exc}"
            self.launched = True
        return ""

    def _request(self, spp: str, export_dir: str, switch: bool):
        exporter = _exporter()
        deadline = time.monotonic() + EXPORT_TIMEOUT
        error = "Painter Live Link가 응답하지 않습니다"
        while time.monotonic() < deadline and not self.stop.is_set():
            if switch:
                ok, data = exporter._send_live_link_request({"action": "open_spp", "spp_path": spp}, timeout=120.0)
                switch = not ok
            if not switch:
                ok, data = exporter._send_live_link_request(
                    {"action": "export_to_blender", "spp_path": spp, "export_dir": export_dir}, timeout=180.0)
                if ok:
                    self.results.put((True, data))
                    return
            error = str(data.get("error", error))
            low = error.lower()
            if not any(t in low for t in ("not listening", "busy", "opening requested",
                                          "no substance painter project", "timed out")):
                break
            self.stop.wait(2.0)
        self.results.put((False, {"error": error}))

    def step(self):
        """Advance once. Returns seconds until the next call, or None when finished."""
        if not self.jobs:
            return None
        job = self.jobs[0]
        if self.worker is None:
            if job["fresh"]:
                self._apply(job, job["manifest"])
                self.jobs.pop(0)
                return 0.1
            error = self._start_painter(job)
            if error:
                self._give_up(job, error)
                self.jobs.pop(0)
                return 0.1
            job["export_dir"] = os.path.join(
                self.bridge_dir, "textures_from_painter",
                f"{_exporter()._sanitize_filename(os.path.splitext(os.path.basename(job['spp']))[0])}__spp")
            os.makedirs(job["export_dir"], exist_ok=True)
            # Only a Painter this batch started may have its project closed for the next file:
            # a project the user opened could hold unsaved work.
            switch = self.launched and self.opened_by_us
            self.worker = threading.Thread(target=self._request, args=(job["spp"], job["export_dir"], switch),
                                           daemon=True)
            self.worker.start()
            _status(f"Painter에서 내보내는 중: {os.path.basename(job['spp'])} (남은 {len(self.jobs)}개)")
            return 0.5
        try:
            ok, data = self.results.get_nowait()
        except queue.Empty:
            return 0.5
        self.worker = None
        self.opened_by_us = self.launched
        if ok:
            self._apply(job, data.get("manifest_path")
                        or os.path.join(job["export_dir"], "sp_roundtrip_manifest.json"))
        else:
            reason = data["error"]
            if "open project" in reason.lower():
                reason += " — Painter를 저장 후 완전히 닫고 다시 드롭하면 파일을 차례로 열어 처리합니다"
            self._give_up(job, reason)
        self.jobs.pop(0)
        return 0.1

    def report(self) -> str:
        lines = [f"적용 {len(self.applied)}건"] + [f"  {x}" for x in self.applied]
        lines += ["", f"확인 필요 {len(self.problems)}건"] + [f"  {x}" for x in self.problems]
        return "\n".join(lines)


def _status(text):
    workspace = getattr(bpy.context, "workspace", None)
    if workspace is not None:
        workspace.status_text_set(text)


_batches: list = []


def _finish(batch):
    text = batch.report()
    print("[Atlas .spp]\n" + text)
    block = bpy.data.texts.get(REPORT_NAME) or bpy.data.texts.new(REPORT_NAME)
    block.clear()
    block.write(text)
    _status(None)
    manager = bpy.context.window_manager
    if bpy.app.background or not manager.windows:
        return
    for area in manager.windows[0].screen.areas:
        if area.type == "VIEW_3D" and area.spaces.active.shading.type == "SOLID" and batch.applied:
            area.spaces.active.shading.type = "MATERIAL"

    def draw(menu, _context):
        for line in text.splitlines()[:40]:
            menu.layout.label(text=line)

    with bpy.context.temp_override(window=manager.windows[0]):
        manager.popup_menu(draw, title=REPORT_NAME, icon="ERROR" if batch.problems else "CHECKMARK")


def _tick():
    if not _batches:
        return None
    batch = _batches[0]
    delay = batch.step()
    if delay is not None:
        return delay
    _batches.pop(0)
    _finish(batch)
    return 0.1 if _batches else None


class IMPORT_OT_atlas_spp_batch(Operator):
    """여러 .spp의 텍스처를 이름이 맞는 씬 오브젝트(인스턴스 포함)에 적용"""

    bl_idname = "import_scene.atlas_spp_batch"
    bl_label = ".spp 여러 개 → 이름 매칭 텍스처 적용"
    bl_options = {"REGISTER", "UNDO"}

    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE"})
    files: CollectionProperty(type=OperatorFileListElement, options={"SKIP_SAVE"})
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(default="*.spp", options={"HIDDEN"})

    def invoke(self, context, _event):
        if self.files or self.filepath:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, _context):
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]
        paths = [os.path.abspath(p) for p in paths if p.lower().endswith(".spp") and os.path.isfile(p)]
        if not paths:
            self.report({"ERROR"}, ".spp 파일이 없습니다")
            return {"CANCELLED"}
        try:
            batch = Batch(paths)
        except ImportError:
            self.report({"ERROR"}, "Substance Painter Export 애드온(substance_painter_export)이 필요합니다")
            return {"CANCELLED"}
        _batches.append(batch)
        if bpy.app.background:
            while (delay := _tick()) is not None:
                time.sleep(delay)
        elif not bpy.app.timers.is_registered(_tick):
            bpy.app.timers.register(_tick, first_interval=0.1)
        self.report({"INFO"}, f".spp {len(paths)}개 처리 시작")
        return {"FINISHED"}


class IO_FH_atlas_spp_batch(FileHandler):
    bl_idname = "IO_FH_atlas_spp_batch"
    bl_label = ".spp 텍스처를 씬 오브젝트에 적용"
    bl_import_operator = IMPORT_OT_atlas_spp_batch.bl_idname
    bl_file_extensions = ".spp"

    @classmethod
    def poll_drop(cls, context):
        return context.area is not None and context.area.type in {"VIEW_3D", "OUTLINER"}


def _take_over_spp_drop():
    """Stop the older single-file handler claiming .spp too, which would show a choice menu on every drop."""
    other = getattr(bpy.types, "FILEHANDLER_FH_substance_painter", None) or next(
        (c for c in FileHandler.__subclasses__()
         if c.__name__ == "FILEHANDLER_FH_substance_painter" and c.is_registered), None)
    if other is None:
        return None
    extensions = other.bl_file_extensions.split(";")
    if ".spp" in extensions:
        try:
            bpy.utils.unregister_class(other)
            other.bl_file_extensions = ";".join(e for e in extensions if e != ".spp")
            bpy.utils.register_class(other)
        except (RuntimeError, ValueError) as exc:
            print(f"[Atlas .spp] could not take over the .spp drop: {exc}")
    return None


def _menu(self, _context):
    self.layout.operator(IMPORT_OT_atlas_spp_batch.bl_idname, text=".spp 여러 개 → 씬 오브젝트 텍스처 (이름 매칭)")


_CLASSES = (IMPORT_OT_atlas_spp_batch, IO_FH_atlas_spp_batch)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(_menu)
    # Add-ons load after startup scripts.
    bpy.app.timers.register(_take_over_spp_drop, first_interval=1.0, persistent=True)


def unregister():
    for timer in (_tick, _take_over_spp_drop):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    for batch in _batches:
        batch.stop.set()
    _batches.clear()
    bpy.types.TOPBAR_MT_file_import.remove(_menu)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
