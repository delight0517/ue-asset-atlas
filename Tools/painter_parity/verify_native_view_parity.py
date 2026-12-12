"""Focused regression for Atlas Painter's single integrated control dock."""
import ast
import contextlib
import importlib
from pathlib import Path
from types import SimpleNamespace as NS

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[2]
NATIVE_SOURCE = ROOT / "work" / "open-painter-fork" / "ui" / "native.py"
BAKE_SOURCE = ROOT / "work" / "open-painter-fork" / "ui" / "bake_view.py"

addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
native = importlib.import_module("bl_ext.user_default.open_painter.ui.native")
bake_view = importlib.import_module("bl_ext.user_default.open_painter.ui.bake_view")


def load_candidate_method(module, source_path, class_name, method_name):
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    method = next(
        node for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == method_name
    )
    candidate = ast.Module(body=[method], type_ignores=[])
    ast.fix_missing_locations(candidate)
    namespace = module.__dict__
    exec(compile(candidate, str(source_path), "exec"), namespace)
    setattr(getattr(module, class_name), method_name, namespace[method_name])
    return namespace[method_name]

def load_candidate_function(module, source_path, function_name):
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    function = next(
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name
    )
    candidate = ast.Module(body=[function], type_ignores=[])
    ast.fix_missing_locations(candidate)
    namespace = module.__dict__
    exec(compile(candidate, str(source_path), "exec"), namespace)
    setattr(module, function_name, namespace[function_name])
    return namespace[function_name]


def painter_screen():
    prop_space = NS(type="PROPERTIES", context="PHYSICS")
    prop_area = NS(type="PROPERTIES", spaces=[prop_space])
    return NS(areas=[prop_area])


def check_native_view(scene, screen, expected_sidebar, expected_shelf):
    space = NS(
        show_region_ui=True,
        show_region_toolbar=True,
        show_region_tool_header=True,
        show_region_asset_shelf=True,
        shading=NS(type="SOLID"),
    )
    area = NS(type="VIEW_3D", spaces=NS(active=space), tag_redraw=lambda: None)
    context = NS(scene=scene, screen=screen, area=area, mode="PAINT_TEXTURE")
    native.editor.set_view = lambda _area, _view: None
    native.editor.persist = lambda _screen: None
    native.request_focus = lambda _area: None
    run_native_view(NS(view="VIEW_3D"), context)
    assert space.show_region_ui is expected_sidebar, (
        f"native_view sidebar={space.show_region_ui}, expected {expected_sidebar}"
    )
    assert space.show_region_asset_shelf is expected_shelf, (
        f"native_view shelf={space.show_region_asset_shelf}, expected {expected_shelf}"
    )


def check_bake_task(scene, screen, expected_sidebar):
    space = NS(show_region_ui=True)
    ui_region = NS(type="UI", active_panel_category="", tag_redraw=lambda: None)
    area = NS(type="VIEW_3D", spaces=NS(active=space), regions=[ui_region], tag_redraw=lambda: None)
    context = NS(
        scene=scene,
        screen=screen,
        area=area,
        temp_override=lambda **_kwargs: contextlib.nullcontext(),
    )
    selection = importlib.import_module("bl_ext.user_default.open_painter.ui.selection")
    selection.session_area = lambda _context: area
    result = show_task(NS(task="BAKE"), context)
    assert result == {"FINISHED"}, f"Bake task returned {result}"
    assert space.show_region_ui is expected_sidebar, (
        f"Bake task sidebar={space.show_region_ui}, expected {expected_sidebar}"
    )


run_native_view = load_candidate_method(native, NATIVE_SOURCE, "OP_OT_native_view", "run")
load_candidate_function(native, NATIVE_SOURCE, "should_show_native_asset_shelf")

native_tree = ast.parse(NATIVE_SOURCE.read_text(encoding="utf-8"))
for shelf_name in ("VIEW3D_AST_open_painter", "IMAGE_AST_open_painter"):
    shelf = next(node for node in native_tree.body if isinstance(node, ast.ClassDef) and node.name == shelf_name)
    activation = next(
        node.value.value for node in shelf.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "bl_activate_operator" for target in node.targets)
        and isinstance(node.value, ast.Constant)
    )
    assert activation == "open_painter.native_asset", f"{shelf_name} activation is {activation!r}"
tutorial = next(node for node in native_tree.body if isinstance(node, ast.ClassDef) and node.name == "OP_PT_native_tutorial")
lessons_node = next(
    node.value for node in tutorial.body
    if isinstance(node, ast.Assign)
    and any(isinstance(target, ast.Name) and target.id == "_LESSONS" for target in node.targets)
)
lessons = ast.literal_eval(lessons_node)
assert len(lessons) == 9, f"Expected nine in-app Painter lessons, found {len(lessons)}"
dock_draw = next(node for node in native_tree.body if isinstance(node, ast.FunctionDef) and node.name == "_draw_painter_properties")
assert any(
    isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "panel"
    for node in ast.walk(dock_draw)
), "Painter guide must be reachable from the integrated Properties dock"
assert any(
    isinstance(node, ast.Constant) and node.value == "OPEN_PAINTER_BEGINNER_GUIDE"
    for node in ast.walk(dock_draw)
), "Integrated guide panel needs a stable Blender panel identifier"
assert any("Photoshop 레이어는 돌아오지 않습니다." in line for line in lessons[7][1]), "PSD tutorial must explain flattened round-trip behavior"
assert "Shift+S: 90도 스냅" in lessons[8][1][0], "Stencil tutorial must document Painter's snap gesture"
show_task = load_candidate_method(bake_view, BAKE_SOURCE, "OP_OT_show_task", "execute")
assert getattr(bpy.types, "OP_PT_properties_painter_dock", None), "Painter Properties dock was not registered"

screen = painter_screen()
atlas_scene = NS(substance_painter_mode=True)
check_native_view(atlas_scene, screen, expected_sidebar=False, expected_shelf=True)
check_bake_task(atlas_scene, screen, expected_sidebar=False)
assert not native.should_show_native_asset_shelf(atlas_scene, NS(areas=[])), (
    "Atlas Painter should use its fallback Assets sidebar when the integrated dock is absent"
)

standalone_scene = NS(substance_painter_mode=False)
check_native_view(standalone_scene, screen, expected_sidebar=True, expected_shelf=True)
check_bake_task(standalone_scene, screen, expected_sidebar=True)
print("OPEN_PAINTER_NATIVE_VIEW_PARITY_OK")
bpy.ops.wm.quit_blender()

