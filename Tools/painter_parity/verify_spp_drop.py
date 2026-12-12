"""Dropping a .spp brings in its mesh with the Painter textures connected.

Uses this checkout's add-on and Painter plug-in. Painter itself is faked (stub
`substance_painter` modules behind the real plug-in socket code) on a private port,
with a temporary exchange folder, so a running Painter is never contacted.

  blender --background --factory-startup --python Tools/painter_parity/verify_spp_drop.py
  blender --factory-startup --python Tools/painter_parity/verify_spp_drop.py -- --gui <screenshot.png>
"""

import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
import types

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SET_NAMES = ["Wood", "Material.001"]


class FakePainter:
    """The parts of the Painter API the plug-in touches. Holds one project at a time."""

    def __init__(self, png_path: str, mesh_path: str):
        self.png_path, self.mesh_path = png_path, mesh_path
        self.open_path = ""
        self.opened, self.closed = [], 0

    def install(self):
        def module(name, **attrs):
            mod = types.ModuleType(name)
            mod.__dict__.update(attrs)
            sys.modules[name] = mod
            return mod

        ok = types.SimpleNamespace(Success="ok")
        channel = types.SimpleNamespace(**{n: n for n in
                                           ("BaseColor", "Roughness", "Metallic", "Height", "Opacity", "Emissive")})

        def texture_set(name):
            stack = types.SimpleNamespace(all_channels=lambda: {"BaseColor", "Roughness", "Metallic"})
            return types.SimpleNamespace(name=name, get_stack=lambda: stack, get_mesh_map_resource=lambda _u: None)

        def export_textures(config):
            files = {}
            suffix_of = {p["name"]: p["maps"] for p in config["exportPresets"]}
            for entry in config["exportList"]:
                written = []
                for output in suffix_of[entry["exportPreset"]]:
                    file_name = output["fileName"].replace("$textureSet", entry["rootPath"]).replace("(.$udim)", "")
                    target = os.path.join(config["exportPath"], file_name + ".png")
                    shutil.copyfile(self.png_path, target)
                    written.append(target)
                files[(entry["rootPath"], "")] = written
            return types.SimpleNamespace(status="ok", message="", textures=files)

        def export_mesh(path, _option):
            shutil.copyfile(self.mesh_path, path)
            return types.SimpleNamespace(status="ok", message="")

        def open_project(path):
            assert not self.open_path, "opened a second project"
            self.open_path = path
            self.opened.append(path)

        def close_project():
            self.open_path = ""
            self.closed += 1

        root = module("substance_painter")
        root.export = module("substance_painter.export", ExportStatus=ok, export_project_textures=export_textures,
                             export_mesh=export_mesh, MeshExportOption=types.SimpleNamespace(BaseMesh=0))
        root.project = module("substance_painter.project", is_open=lambda: bool(self.open_path), is_busy=lambda: False,
                              file_path=lambda: self.open_path or None, open=open_project, close=close_project,
                              last_imported_mesh_path=lambda: self.mesh_path)
        root.logging = module("substance_painter.logging", info=print, warning=print, error=print)
        root.ui = module("substance_painter.ui")
        root.textureset = module("substance_painter.textureset", ChannelType=channel,
                                 MeshMapUsage=types.SimpleNamespace(**{n: n for n in (
                                     "AO", "Curvature", "Normal", "WorldSpaceNormal", "Position", "Thickness", "ID")}),
                                 all_texture_sets=lambda: [texture_set(n) for n in SET_NAMES])
        qt = types.SimpleNamespace(QAction=object, QTimer=object)
        module("PySide6", QtCore=qt, QtGui=qt)


def load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, relative))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def build_fixtures(tmp: str) -> tuple[str, str]:
    """A two-material FBX (the mesh the project was made from) and a PNG."""
    clear_scene()
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.view_layer.objects.active
    cube.name = "Crate"
    for name in SET_NAMES:
        cube.data.materials.append(bpy.data.materials.new(name))
    cube.data.polygons[0].material_index = 1
    mesh_path = os.path.join(tmp, "Crate.fbx")
    bpy.ops.export_scene.fbx(filepath=mesh_path, use_selection=True, object_types={"MESH"})

    png_path = os.path.join(tmp, "fixture.png")
    image = bpy.data.images.new("fixture", width=8, height=8, alpha=True)
    image.pixels.foreach_set((0.8, 0.2, 0.1, 1.0) * 64)
    image.filepath_raw, image.file_format = png_path, "PNG"
    image.save()
    clear_scene()
    return mesh_path, png_path


def clear_scene():
    """Empty the file without reloading it (a reload drops the window context in the GUI)."""
    for data in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.images):
        for item in list(data):
            if item.name not in ("Render Result", "Viewer Node"):
                data.remove(item)


def start_bridge(tmp: str):
    mesh_path, png_path = build_fixtures(tmp)
    painter = FakePainter(png_path, mesh_path)
    painter.install()
    plugin = load("blender_live_link", r"Integrations/SubstancePainter/blender_live_link.py")
    server = plugin._ReusableTCPServer(("127.0.0.1", 0), plugin._BridgeHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def pump():
        while True:
            plugin._process_queue()
            time.sleep(0.05)

    threading.Thread(target=pump, daemon=True).start()

    addon = load("substance_painter_export", r"Integrations/Blender/substance_painter_export.py")
    addon.PAINTER_LIVE_LINK_PORT = server.server_address[1]
    addon.BLENDER_RECEIVER_PORT = 0
    addon.DEFAULT_EXPORT_DIR = os.path.join(tmp, "exchange")
    addon.BRIDGE_CONFIG_PATH = os.path.join(tmp, "bridge.json")
    addon.SPP_DROP_TIMEOUT = 20.0
    addon.register()
    return addon, painter


def make_spp(tmp: str, name: str) -> str:
    path = os.path.join(tmp, name)
    with open(path, "wb") as f:
        f.write(b"FAKE_SPP")
    return path


def drop(*paths):
    """What Blender's FileHandler passes for a drop: a folder and the file names."""
    return bpy.ops.import_scene.substance_painter_textures(
        "EXEC_DEFAULT", directory=os.path.dirname(paths[0]) + os.sep,
        files=[{"name": os.path.basename(p)} for p in paths],
    )


def meshes():
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def assert_textured(obj):
    assert len(obj.data.materials) == 2, (obj.name, [m.name for m in obj.data.materials])
    for mat in obj.data.materials:
        bsdf = next(n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
        for socket in ("Base Color", "Roughness", "Metallic", "Normal"):
            assert bsdf.inputs[socket].is_linked, f"{obj.name}/{mat.name}: {socket} not connected"
        images = [n.image for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage"]
        assert images and all(os.path.isfile(bpy.path.abspath(i.filepath)) for i in images)


def run_headless(tmp: str):
    addon, painter = start_bridge(tmp)

    view = types.SimpleNamespace(area=types.SimpleNamespace(type="VIEW_3D"), active_object=None)
    assert addon.FILEHANDLER_FH_substance_painter_project.poll_drop(view), "empty scene must accept a .spp"
    assert not addon.FILEHANDLER_FH_substance_painter.poll_drop(view)
    print("CHECK_EMPTY_SCENE_ACCEPTS_SPP_OK")

    spp = make_spp(tmp, "Crate.spp")
    assert drop(spp) == {"FINISHED"}
    assert len(meshes()) == 1
    assert_textured(meshes()[0])
    assert painter.opened == [spp] and painter.closed == 0
    print("CHECK_DROP_IMPORTS_TEXTURED_FBX_OK", meshes()[0].name)

    assert drop(spp) == {"FINISHED"}
    assert len(meshes()) == 1, "a second drop must update, not duplicate"
    print("CHECK_SECOND_DROP_UPDATES_OK")

    # "Wood" / "Material.001" already taken by an unrelated scene: the imported copies are renamed.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for name in SET_NAMES:
        bpy.data.materials.new(name).use_fake_user = True
    assert drop(spp) == {"FINISHED"}
    assert len(meshes()) == 1
    assert_textured(meshes()[0])
    assert all(bpy.data.materials[n].users == 1 for n in SET_NAMES), "unrelated materials were touched"
    print("CHECK_NAME_CLASH_OK", [m.name for m in meshes()[0].data.materials])

    # Source FBX gone: the mesh comes out of the project itself.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    stored = os.path.join(tmp, "stored_in_project.fbx")
    shutil.copyfile(painter.mesh_path, stored)
    os.remove(painter.mesh_path)
    painter.mesh_path = stored
    painter.open_path = ""
    other = make_spp(tmp, "NoSource.spp")
    sys.modules["substance_painter.project"].last_imported_mesh_path = lambda: os.path.join(tmp, "gone.fbx")
    assert drop(other) == {"FINISHED"}
    assert len(meshes()) == 1
    assert_textured(meshes()[0])
    print("CHECK_MESH_FROM_PROJECT_OK")

    # Painter holds another project: nothing is imported and it is not closed.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    painter.open_path = os.path.join(tmp, "users_unsaved_work.spp")
    third = make_spp(tmp, "Third.spp")
    assert drop(third) == {"CANCELLED"}
    assert not meshes() and painter.closed == 0 and painter.open_path.endswith("users_unsaved_work.spp")
    print("CHECK_OTHER_PROJECT_LEFT_ALONE_OK")

    # Several projects at once: both have fresh exports by now, so Painter is not needed.
    assert drop(spp, other) == {"FINISHED"}
    assert len(meshes()) == 2, [o.name for o in meshes()]
    for obj in meshes():
        assert_textured(obj)
    print("CHECK_MULTI_DROP_OK", [o.name for o in meshes()])
    print("ALL_SPP_DROP_CHECKS_PASSED", bpy.app.version_string)


def run_gui(tmp: str, screenshot: str):
    """The non-blocking path a real drop takes: timer, worker thread, viewport update."""
    spp = make_spp(tmp, "Crate.spp")
    state = {"started": time.monotonic(), "dropped": False}
    addon = None

    def step():
        nonlocal addon
        try:
            if addon is None:  # Operators need a window, which does not exist while the script loads.
                window = bpy.context.window_manager.windows[0]
                with bpy.context.temp_override(window=window, screen=window.screen):
                    addon, _painter = start_bridge(tmp)
                return 1.0
            if not state["dropped"]:
                with bpy.context.temp_override(**addon._view3d_override()):
                    assert drop(spp) == {"FINISHED"}
                assert not meshes(), "the drop must return before Painter answers"
                state["dropped"] = True
                return 0.5
            if addon._spp_jobs:
                assert time.monotonic() - state["started"] < 60, "drop never finished"
                return 0.5
            if "shot" not in state:
                assert len(meshes()) == 1
                assert_textured(meshes()[0])
                with bpy.context.temp_override(**addon._view3d_override()):
                    bpy.ops.view3d.view_selected()
                    assert bpy.context.area.spaces.active.shading.type == "MATERIAL"
                state["shot"] = True
                return 3.0
            with bpy.context.temp_override(**addon._view3d_override()):
                bpy.ops.screen.screenshot(filepath=screenshot)
            print("ALL_SPP_DROP_GUI_CHECKS_PASSED", bpy.app.version_string, flush=True)
        except Exception:
            traceback.print_exc()
            print("SPP_DROP_GUI_FAILED", flush=True)
        shutil.rmtree(tmp, ignore_errors=True)
        os._exit(0)

    bpy.context.preferences.view.show_splash = False
    bpy.app.timers.register(step, first_interval=2.0, persistent=True)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    work = tempfile.mkdtemp(prefix="spp_drop_")
    if args[:1] == ["--gui"]:
        run_gui(work, args[1])
    else:
        try:
            run_headless(work)
        except BaseException:
            traceback.print_exc()
            sys.exit(1)
        finally:
            shutil.rmtree(work, ignore_errors=True)
