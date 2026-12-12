"""The focused bake view (UI plan phase 4): Setup, Maps and Results as freely accessible
sections in the Painter sidebar's *Bake* tab, with Bake, progress, Stop and Back to Painting
always in reach. The bake operators, checks, map methods and the queue are unchanged; only
the presentation moves out of the tall popover.

Map states are only what is known: *Missing*, *Up to date*, *Out of date*, *Baking*,
*Failed* and *Not checked* when a map has no provenance record to compare against.
"""
import bpy

from ..core.project_manager import active_set
from . import editor

CATEGORY = "Bake"

# (settings key, map kind, full name, method, group)
MAPS = (
    ("normal", "NORMAL", "Normal", "Cycles projection", "cycles"),
    ("ao", "AO", "Ambient Occlusion", "Cycles occlusion", "cycles"),
    ("curvature", "CURVATURE", "Curvature (edge set)", "Cycles Bevel node, four reaches", "cycles"),
    ("bevel_normal", "BEVEL_NORMAL", "Bevel Normal", "Cycles Bevel node, tangent space", "cycles"),
    ("bevel_mask", "BEVEL_MASK", "Bevel Mask", "Cycles Bevel node, edge amount", "cycles"),
    ("mean_curvature", "MEAN_CURVATURE", "Mean Curvature (signed)", "Evaluated target, radius", "target"),
    ("position", "POSITION", "Position", "Evaluated target UVs", "target"),
    ("world_normal", "WORLD_NORMAL", "World Space Normal", "Evaluated target UVs", "target"),
    ("object_normal", "OBJECT_NORMAL", "Object Space Normal", "Evaluated target UVs", "target"),
    ("material_id", "MATERIAL_ID", "Material ID", "Evaluated target UVs", "target"),
    ("object_id", "OBJECT_ID", "Object ID", "Evaluated target UVs", "target"),
    ("uv_island", "UV_ISLAND", "UV Island ID", "Evaluated target UVs", "target"),
    ("uv_border", "UV_BORDER", "UV Border", "Evaluated target UVs", "target"),
    ("thickness", "THICKNESS", "Thickness", "Inward rays against the target", "target"),
    ("height", "HEIGHT", "Height", "High-Poly 3D BVH geometric height, Material Bump, or Multires displacement", "atlas"),
    ("bent_normal", "BENT_NORMAL", "Bent Normal", "3D BVH ray-traced Bent Normal against high-poly or target geometry", "atlas"),
    ("opacity", "OPACITY", "Opacity", "Principled material alpha via Atlas", "atlas"),
    ("selection", "SELECTION", "Selected Faces", "Face selection of the targets", "target"),
)
KIND_TO_KEY = {kind: key for key, kind, *_ in MAPS}
STATE_ICONS = {"Up to date": "CHECKMARK", "Out of date": "TIME", "Missing": "BLANK1", "Baking": "SORTTIME",
               "Failed": "CANCEL", "Not checked": "QUESTION"}


def is_bake_view(context):
    return editor.is_area(getattr(context, "area", None))


def running_set(ts):
    from ..baking.jobs import OP_OT_bake_queue
    return OP_OT_bake_queue.running_set_id == ts.id


def map_state(ts, kind):
    """(label, detail) of one map, from what is actually known."""
    from ..baking import history
    from ..geometry.provenance import status
    live = history.running(ts) if running_set(ts) else None
    if live is not None and live["current"] == kind:
        return "Baking", ""
    record = history.last(ts)
    prop = next((m for m in ts.baked_maps if m.kind == kind), None)
    if record and record.get("failed") == kind and (prop is None or not prop.image or kind not in record["done"]):
        return "Failed", record.get("error", "")
    if prop is None or not prop.image:
        return "Missing", ""
    text = status(ts, prop)
    if text == "Ready":
        return "Up to date", ""
    if text.startswith("Unverified"):
        return "Not checked", "no inputs record to compare; rebake to verify"
    if text.startswith("Stale"):
        return "Out of date", text.split("·", 1)[1].strip() if "·" in text else "inputs changed"
    return "Not checked", text


def recommended(ts):
    """Map kinds the material's generators and baked-map masks read."""
    from ..generators.base import REQUIRED_MAPS
    kinds = set()
    for layer in ts.layers:
        for mask in layer.masks:
            if mask.source == "GENERATOR":
                if mask.generator in {"EDGE_WEAR", "CHIPS"} and mask.edge_source == "LIVE":
                    continue
                kinds.update(REQUIRED_MAPS.get(mask.generator, ()))
            elif mask.source == "BAKED":
                kinds.add(mask.map_type)
    return sorted(kinds & set(KIND_TO_KEY))


def model_dimensions(ts):
    """World-space size of the assigned objects together, or None without any."""
    from mathutils import Vector
    corners = []
    for ref in ts.assignments:
        obj = ref.object
        if obj is None:
            continue
        corners.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
    if not corners:
        return None
    low = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
    high = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
    return high - low


_VIZ_CAGE_TAG = "__op_bake_viz_cage"
_VIZ_HIDDEN_TAG = "__op_bake_viz_hidden"
_VIZ_MAT_NAME = "__OP_BakeViz_CageMat"


def _set_viz_hidden(obj, hide):
    if obj is None:
        return
    if hide:
        try:
            if not obj.hide_get():
                obj[_VIZ_HIDDEN_TAG] = True
                obj.hide_set(True)
        except Exception:
            pass
    elif _VIZ_HIDDEN_TAG in obj:
        try:
            obj.hide_set(False)
        except Exception:
            pass
        try:
            del obj[_VIZ_HIDDEN_TAG]
        except Exception:
            pass


def clear_bake_visualization(scene=None):
    """Remove temporary cage preview objects/material and restore hidden objects."""
    for obj in list(bpy.data.objects):
        if _VIZ_CAGE_TAG in obj:
            mesh_data = obj.data if obj.type == "MESH" else None
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except Exception:
                pass
            if mesh_data is not None and mesh_data.users == 0 and mesh_data.name.startswith("__OP_BakeViz_"):
                try:
                    bpy.data.meshes.remove(mesh_data)
                except Exception:
                    pass
        elif _VIZ_HIDDEN_TAG in obj:
            _set_viz_hidden(obj, False)
    mat = bpy.data.materials.get(_VIZ_MAT_NAME)
    if mat is not None and mat.users == 0:
        try:
            bpy.data.materials.remove(mat)
        except Exception:
            pass


def _ensure_viz_cage_material(settings):
    mat = bpy.data.materials.get(_VIZ_MAT_NAME)
    if mat is None:
        mat = bpy.data.materials.new(_VIZ_MAT_NAME)
    mat.use_nodes = True
    if hasattr(mat, "blend_method"):
        mat.blend_method = "BLEND"
    tree = mat.node_tree
    bsdf = next((n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
    if bsdf is None:
        tree.nodes.clear()
        out = tree.nodes.new("ShaderNodeOutputMaterial")
        bsdf = tree.nodes.new("ShaderNodeBsdfPrincipled")
        tree.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    col = tuple(getattr(settings, "viz_cage_surface_color", (0.784, 0.682, 0.490)))
    alpha = float(getattr(settings, "viz_cage_surface_opacity", 0.4)) if getattr(settings, "viz_cage_surface", False) else 0.0
    if "Base Color" in bsdf.inputs:
        bsdf.inputs["Base Color"].default_value = (col[0], col[1], col[2], 1.0)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = 0.8
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = alpha
    mat.diffuse_color = (col[0], col[1], col[2], alpha)
    return mat


def sync_bake_visualization(context, ts=None):
    """Update viewport seams, HP/LP visibility, and translucent cage overlays."""
    if context is None:
        return
    scene = getattr(context, "scene", None)
    if scene is None:
        return
    ts = ts or active_set(context)
    if ts is None:
        clear_bake_visualization(scene)
        return
    settings = ts.bake

    # 1. UV seams overlay on 3D viewports
    screen = getattr(context, "screen", None)
    if screen is not None:
        show_seams = bool(getattr(settings, "viz_show_uv_seams", False))
        for area in screen.areas:
            if area.type == "VIEW_3D":
                overlay = getattr(area.spaces.active, "overlay", None)
                if overlay is not None and hasattr(overlay, "show_edge_seams"):
                    overlay.show_edge_seams = show_seams
                area.tag_redraw()

    # 2. HP / LP / Selected-only visibility
    lp_objs = [r.object for r in ts.assignments if r.object]
    hp_objs = [r.object for r in settings.high_objects if r.object]
    active_objs = set(lp_objs) | set(hp_objs)
    for obj in lp_objs:
        _set_viz_hidden(obj, not bool(getattr(settings, "viz_show_lp", True)))
    for obj in hp_objs:
        _set_viz_hidden(obj, not bool(getattr(settings, "viz_show_hp", True)))
    project = getattr(scene, "open_painter", None)
    if project is not None:
        selected_only = bool(getattr(settings, "viz_selected_only", False))
        for other_ts in getattr(project, "texture_sets", ()):
            if other_ts == ts:
                continue
            for ref in getattr(other_ts, "assignments", ()):
                if ref.object and ref.object not in active_objs:
                    _set_viz_hidden(ref.object, selected_only)

    # 3. Cage surface / wireframe overlay
    want_cage = bool(getattr(settings, "viz_cage_surface", False) or getattr(settings, "viz_cage_wireframe", False))
    for obj in list(bpy.data.objects):
        if _VIZ_CAGE_TAG in obj:
            mesh_data = obj.data if obj.type == "MESH" else None
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except Exception:
                pass
            if mesh_data is not None and mesh_data.users == 0 and mesh_data.name.startswith("__OP_BakeViz_"):
                try:
                    bpy.data.meshes.remove(mesh_data)
                except Exception:
                    pass
    if not want_cage or not lp_objs:
        return

    from ..baking.cycles_baker import effective_projection_distances
    from ..baking.pairing import groups
    try:
        parts = groups(ts, validate_cages=False)
        extrusion, _ = effective_projection_distances(ts, parts)
    except Exception:
        size = model_dimensions(ts)
        scale = max(size) if size is not None and settings.relative_to_bounds else 1.0
        extrusion = float(getattr(settings, "max_frontal_distance", 0.01)) * scale
    extrusion = max(0.001, float(extrusion))
    mat = _ensure_viz_cage_material(settings)
    wire_col = tuple(getattr(settings, "viz_cage_wireframe_color", (0.824, 0.824, 0.824)))
    wire_alpha = float(getattr(settings, "viz_cage_wireframe_opacity", 0.4))
    show_surface = bool(getattr(settings, "viz_cage_surface", False))
    show_wire = bool(getattr(settings, "viz_cage_wireframe", False))

    seen = set()
    for low in lp_objs:
        if low in seen or low.type != "MESH":
            continue
        seen.add(low)
        custom_cage = None
        if settings.cage_mode == "CUSTOM":
            custom_cage = settings.cage_object if len({r.object for r in ts.assignments if r.object}) == 1 else next(
                (r.cage for r in settings.high_objects if r.target == low and r.cage is not None), None
            )
        src_obj = custom_cage if custom_cage is not None else low
        viz_mesh = src_obj.data.copy()
        viz_mesh.name = f"__OP_BakeViz_{low.name}"
        viz_mesh.materials.clear()
        viz_mesh.materials.append(mat)
        viz_obj = bpy.data.objects.new(f"__OP_BakeViz_Cage_{low.name}", viz_mesh)
        viz_obj.matrix_world = src_obj.matrix_world.copy()
        if custom_cage is None:
            mod = viz_obj.modifiers.new("BakeVizCage", "DISPLACE")
            mod.direction = "NORMAL"
            mod.mid_level = 0.0
            mod.strength = extrusion
        viz_obj.display_type = "SOLID" if show_surface else "WIRE"
        viz_obj.show_wire = show_wire
        viz_obj.show_all_edges = show_wire
        viz_obj.color = (wire_col[0], wire_col[1], wire_col[2], wire_alpha)
        viz_obj.hide_render = True
        viz_obj.hide_select = True
        viz_obj[_VIZ_CAGE_TAG] = True
        scene.collection.objects.link(viz_obj)


def _dimensions_text(ts):
    size = model_dimensions(ts)
    if size is None:
        return "no assigned object"
    return " × ".join(f"{value:.2f}" for value in size) + " m"


def uses_cycles(settings):
    return settings.normal or settings.ao or settings.curvature or settings.bevel_normal or settings.bevel_mask or settings.height or settings.bent_normal or settings.opacity


def draw_actions(layout, context, ts):
    """Bake, progress and a truthful stop; the same row in every section."""
    from ..baking import history
    box = layout.box()
    row = box.row(align=True)
    if running_set(ts):
        live = history.running(ts) or {}
        done, kinds = len(live.get("done", [])), len(live.get("kinds", []))
        current = (live.get("current") or "").replace("_", " ").title()
        row.label(text=f"Baking {current}… {done}/{kinds} maps", icon="SORTTIME")
        row.operator("open_painter.bake_stop", text="Stop After This Map", icon="CANCEL")
        box.label(text="A Cycles map that is baking runs to its end; Esc also stops between maps", icon="INFO")
    else:
        row.operator("open_painter.bake_queue", text="Bake Selected Maps", icon="RENDER_STILL")
        row.operator("open_painter.show_task", text="", icon="LOOP_BACK").task = "PAINTER"
    return box


def draw_setup(layout, context, ts, *, compact=False):
    settings = ts.bake
    layout.use_property_split = True
    layout.use_property_decorate = False
    objects = [ref.object for ref in ts.assignments if ref.object]
    col = layout.column(align=True)
    names = ", ".join(sorted({obj.name for obj in objects})[:4]) + (" …" if len({o.name for o in objects}) > 4 else "")
    col.label(text=f"Targets: {names}" if objects else "Targets: none assigned", icon="MESH_DATA" if objects else "ERROR")
    col.label(text=f"Model size {_dimensions_text(ts)}", icon="DRIVER_DISTANCE")

    out_head, out_body = layout.panel("painter_bake_output_settings", default_closed=False)
    out_head.label(text="Output Settings", icon="OUTPUT")
    if out_body is not None:
        out_body.use_property_split = True
        out_body.use_property_decorate = False
        out_body.prop(ts, "resolution", text="Output Size")
        out_body.prop(settings, "margin", text="Dilation Width")
        out_body.prop(settings, "apply_diffusion")
        out_body.operator("open_painter.bake_restore_defaults", text="Restore defaults", icon="LOOP_BACK").section = "OUTPUT"

    # Sources only matter when maps project from high-poly objects.
    hp_head, hp_body = layout.panel("painter_bake_highpoly_params", default_closed=False)
    hp_head.label(text="High-Poly Parameters", icon="MESH_MONKEY")
    if hp_body is not None:
        hp_body.use_property_split = True
        hp_body.use_property_decorate = False
        hp_body.prop(settings, "selected_to_active", text="Bake from High Poly")
        if settings.selected_to_active:
            hp_body.template_list("OP_UL_high", "", settings, "high_objects", settings, "active_high", rows=2)
            row = hp_body.row(align=True)
            row.operator("open_painter.bake", text="Add Selected", icon="ADD").action = "ADD_HIGH"
            row.operator("open_painter.bake", text="", icon="REMOVE").action = "REMOVE_HIGH"
            hp_body.prop(settings, "cage_mode", text="Cage")
            size = model_dimensions(ts)
            hint = f" (model {max(size):.2f} m)" if size is not None else ""
            hp_body.prop(settings, "max_frontal_distance", text="Max Frontal Distance")
            hp_body.prop(settings, "max_rear_distance", text="Max Rear Distance")
            hp_body.prop(settings, "relative_to_bounds", text="Relative to Bounding Box")
            hp_body.prop(settings, "average_normals", text="Average Normals")
            hp_body.prop(settings, "ignore_backface", text="Ignore Backface")
            if settings.relative_to_bounds:
                hp_body.prop(settings, "relative_ray_distance_factor", text="Ray Distance Ratio")
            else:
                hp_body.prop(settings, "ray_distance", text="Ray Distance" + hint)
            if settings.cage_mode == "AUTO":
                hp_body.prop(settings, "separate_cage_distance")
                if settings.separate_cage_distance:
                    if settings.relative_to_bounds:
                        hp_body.prop(settings, "relative_cage_extrusion_factor", text="Cage Extrusion Ratio")
                    else:
                        hp_body.prop(settings, "cage_extrusion", text="Cage Extrusion" + hint)
            if settings.cage_mode == "CUSTOM":
                if len({ref.object for ref in ts.assignments if ref.object}) == 1:
                    hp_body.prop(settings, "cage_object")
                else:
                    hp_body.label(text="Choose each cage on its high-poly source row", icon="INFO")
            hp_body.prop(settings, "source_mode", text="Match")
            hp_body.prop(settings, "low_poly_suffix", text="Low poly mesh suffix")
            hp_body.prop(settings, "high_poly_suffix", text="High poly mesh suffix")
            hp_body.prop(settings, "ignore_backface_suffix", text="Ignore backfaces suffix")
            hp_body.operator("open_painter.bake", text="Match Sources by Name", icon="LINKED").action = "MATCH_SOURCES"
            if settings.high_objects:
                ref = settings.high_objects[min(settings.active_high, len(settings.high_objects) - 1)]
                hp_body.prop(ref, "target")
                if settings.cage_mode == "CUSTOM" and len({r.object for r in ts.assignments if r.object}) > 1:
                    hp_body.prop(ref, "cage")
            hp_body.operator("open_painter.bake", text="Create Editable Cages", icon="MESH_CUBE").action = "CREATE_CAGES"
        else:
            hp_body.label(text="Use Low Poly Mesh as High Poly Mesh (on)", icon="INFO")
        hp_body.prop(settings, "supersample", text="Antialiasing")
        hp_body.operator("open_painter.bake_restore_defaults", text="Restore defaults", icon="LOOP_BACK").section = "HIGH_POLY"

    if uses_cycles(settings):
        head, body = layout.panel("painter_bake_cycles", default_closed=True)
        head.label(text="Cycles Sampling", icon="RENDER_STILL")
        if body is not None:
            body.prop(settings, "samples")
            body.prop(settings, "device")
    from .bake_corrections import draw_corrections
    draw_corrections(layout, context, ts)


def draw_visualization(layout, context, ts):
    """Painter-style Baking visualization controls (HP/LP/Cage/UV seams)."""
    settings = ts.bake
    layout.use_property_split = False
    col = layout.column(align=True)
    col.prop(settings, "viz_selected_only")
    col.prop(settings, "viz_show_hp")
    cage_head, cage_body = layout.panel("painter_bake_viz_cage", default_closed=False)
    cage_head.label(text="Cage", icon="MESH_CUBE")
    if cage_body is not None:
        row = cage_body.row(align=True)
        row.prop(settings, "viz_cage_surface")
        row.prop(settings, "viz_cage_surface_color", text="")
        cage_body.prop(settings, "viz_cage_surface_opacity", slider=True)
        row = cage_body.row(align=True)
        row.prop(settings, "viz_cage_wireframe")
        row.prop(settings, "viz_cage_wireframe_color", text="")
        cage_body.prop(settings, "viz_cage_wireframe_opacity", slider=True)
    col = layout.column(align=True)
    col.prop(settings, "viz_show_uv_seams")
    col.prop(settings, "viz_show_lp")
    layout.operator("open_painter.bake_viz_clear", text="Clear Preview", icon="X")


def draw_baking_log(layout, context, ts):
    """Tabbed Baking Log matching Painter's Baking Process / High Poly Parameters / Matching By Name."""
    from ..baking import history
    from ..baking.pairing import groups
    settings = ts.bake
    tab_row = layout.row(align=True)
    tab_row.prop(settings, "bake_log_tab", expand=True)
    box = layout.box()
    tab = getattr(settings, "bake_log_tab", "PROCESS")
    if tab == "PROCESS":
        record = history.last(ts)
        if running_set(ts):
            live = history.running(ts) or {}
            box.label(text="Baking… previous maps stay until each replacement lands", icon="SORTTIME")
            if live.get("done"):
                box.label(text="Landed: " + ", ".join(k.replace("_", " ").title() for k in live["done"]), icon="CHECKMARK")
        elif record is None:
            box.label(text="Baking progress details appear here.", icon="INFO")
        else:
            done = ", ".join(k.replace("_", " ").title() for k in record["done"]) or "nothing"
            box.label(text=f"Last bake {record['when']} · landed: {done}", icon="CHECKMARK" if record["done"] else "INFO")
            if record["failed"]:
                box.label(text=f"{record['failed'].replace('_', ' ').title()} failed: {record['error']}"[:120], icon="CANCEL")
                box.label(text="The previous map of that kind is kept", icon="INFO")
            elif record["error"]:
                box.label(text=record["error"][:120], icon="CANCEL")
            if record["stopped"]:
                box.label(text="Stopped by request; " + (", ".join(k.replace("_", " ").title() for k in record["skipped"]) or "no map") + " not baked", icon="INFO")
    elif tab == "HIGH_POLY":
        col = box.column(align=True)
        col.label(text=f"Use Low Poly as High Poly: {'No' if settings.selected_to_active else 'Yes'}")
        col.label(text=f"Cage: {settings.cage_mode} · Relative Bounds: {'On' if settings.relative_to_bounds else 'Off'}")
        col.label(text=f"Frontal: {settings.max_frontal_distance:.4f} · Rear: {settings.max_rear_distance:.4f}")
        col.label(text=f"Average Normals: {'On' if settings.average_normals else 'Off'} · Ignore Backface: {'On' if settings.ignore_backface else 'Off'}")
        col.label(text=f"Suffixes: {settings.low_poly_suffix} / {settings.high_poly_suffix} / {settings.ignore_backface_suffix}")
    else:
        col = box.column(align=True)
        try:
            parts = groups(ts, validate_cages=False)
            if not parts:
                col.label(text="No low-poly targets assigned.")
            else:
                for part in parts:
                    srcs = ", ".join(s.name for s in part.sources) if part.sources else "(self)"
                    cage_note = f" [cage: {part.cage.name}]" if part.cage else ""
                    col.label(text=f"{part.low.name} <- {srcs}{cage_note}"[:110], icon="LINKED")
        except Exception as exc:
            col.label(text=str(exc)[:110], icon="INFO")


def draw_maps(layout, context, ts):
    settings = ts.bake
    wanted = recommended(ts)
    row = layout.row(align=True)
    if wanted:
        row.label(text="The material reads: " + ", ".join(k.replace("_", " ").title() for k in wanted), icon="INFO")
        row.operator("open_painter.bake", text="Select", icon="CHECKMARK").action = "SELECT_RECOMMENDED"
    else:
        row.label(text="No layer reads a mesh map yet", icon="INFO")
    layout.use_property_split = False
    for key, kind, name, method, group in MAPS:
        head, body = layout.panel(f"painter_bake_map_{key}", default_closed=True)
        head.prop(settings, key, text="")
        head.label(text=name)
        state, detail = map_state(ts, kind)
        head.label(text=state, icon=STATE_ICONS[state])
        if body is None:
            continue
        body.use_property_split = True
        body.use_property_decorate = False
        body.label(text=f"Method: {method}", icon="BLANK1")
        if detail:
            body.label(text=detail, icon="INFO")
        if key == "ao":
            body.prop(settings, "ao_scope")
            body.prop(settings, "ao_distance", text="AO Distance")
        elif key == "curvature":
            body.prop(settings, "mean_curvature_distance", text="Curvature Radius")
            body.prop(settings, "auto_edge_rebake")
            body.label(text="Cycles Bevel shader; bakes thin, normal, wide and extreme reaches; Edge Size blends them live", icon="INFO")
            body.operator("open_painter.bake", text="Rebake Edge Map Set", icon="IMAGE_DATA").action = "CURVATURE"
        elif key in {"bevel_normal", "bevel_mask"}:
            body.prop(settings, "bevel_radius")
            body.prop(settings, "bevel_samples")
            body.label(text="Engine independent: baked with Cycles, read by EEVEE and export", icon="INFO")
        elif key == "mean_curvature":
            body.prop(settings, "mean_curvature_distance", text="Curvature Radius")
            body.label(text="Signed and smooth; not the edge set the generators read", icon="INFO")
        elif key == "uv_border":
            body.prop(settings, "uv_border_width")
        elif key == "thickness":
            body.prop(settings, "thickness_resolution")
            body.prop(settings, "thickness_samples")
            body.prop(settings, "thickness_max_distance")
            body.label(text="Closed surfaces; sampled inward rays", icon="INFO")
        elif key == "height":
            body.prop(settings, "atlas_height_source")
            body.label(text="Supports 3D BVH high-poly raycast height, Material Bump Height, or Multires displacement.", icon="INFO")
        elif key == "bent_normal":
            body.prop(settings, "atlas_bent_samples")
            body.prop(settings, "atlas_bent_steps")
            body.prop(settings, "atlas_bent_radius")
            body.label(text="3D BVH geometric hemisphere ray-trace against high-poly (or target) surface.", icon="INFO")
        elif key == "opacity":
            body.label(text="Reads the active Principled BSDF Alpha input. Material opacity is not the same as a geometric mesh map.", icon="INFO")
        elif key == "selection":
            body.label(text="Face count must survive the modifiers", icon="INFO")
        elif key in {"normal"}:
            body.label(text="Tangent-space normal from the high-poly sources (or the target itself)", icon="INFO")
        else:
            body.label(text="Uses the evaluated target UVs", icon="INFO")


def draw_results(layout, context, ts):
    from .baking_panel import draw_bake_doctor
    draw_baking_log(layout, context, ts)
    column = layout.column(align=True)
    shown = False
    for prop in ts.baked_maps:
        if prop.kind not in KIND_TO_KEY and not prop.kind.startswith("CURVATURE"):
            continue
        state, detail = map_state(ts, prop.kind)
        row = column.row(align=True)
        row.label(text=prop.kind.replace("_", " ").title(), icon="IMAGE_DATA" if prop.image else "BLANK1")
        row.label(text=state, icon=STATE_ICONS[state])
        if prop.image is not None:
            op = row.operator("open_painter.bake_view_map", text="", icon="IMAGE_DATA")
            op.kind = prop.kind
        shown = True
    if not shown:
        column.label(text="No maps registered yet", icon="BLANK1")
    draw_bake_doctor(layout, context, ts)
    row = layout.row(align=True)
    row.operator("open_painter.bake", text="Add Baked Normal and AO Layer", icon="MATERIAL").action = "USE_MAPS"
    if any(prop.kind == "SELECTION" and prop.image for prop in ts.baked_maps):
        row.operator("open_painter.bake", text="Reselect Baked Faces", icon="RESTRICT_SELECT_OFF").action = "RESELECT_MAP"


def draw_compact(layout, context, ts):
    """Every section in one column: the legacy panel and the header popover."""
    draw_actions(layout, context, ts)
    head, body = layout.panel("painter_bake_compact_setup", default_closed=False)
    head.label(text="Setup", icon="PREFERENCES")
    if body is not None:
        draw_setup(body, context, ts, compact=True)
    head, body = layout.panel("painter_bake_compact_viz", default_closed=True)
    head.label(text="Baking Visualization", icon="HIDE_OFF")
    if body is not None:
        draw_visualization(body, context, ts)
    head, body = layout.panel("painter_bake_compact_maps", default_closed=False)
    head.label(text="Maps", icon="IMAGE_DATA")
    if body is not None:
        draw_maps(body, context, ts)
    head, body = layout.panel("painter_bake_compact_results", default_closed=True)
    head.label(text="Baking Log & Results", icon="CHECKMARK")
    if body is not None:
        draw_results(body, context, ts)


class OP_OT_show_task(bpy.types.Operator):
    """Switch the Painter sidebar to a task tab (Bake, Export, Assistant) or back to painting."""
    bl_idname = "open_painter.show_task"
    bl_label = "Show Task"
    bl_options = {"REGISTER"}
    task: bpy.props.EnumProperty(items=[("PAINTER", "Painting", "Layers and inspector"),
                                        ("BAKE", "Bake Mesh Maps", "Setup, maps and results"),
                                        ("EXPORT", "Export", "Contents, scope, destination and output preview"),
                                        ("ASSISTANT", "Material Assistant", "The running instruction and its progress")],
                                 default="PAINTER")

    @classmethod
    def description(cls, context, properties):
        return {"PAINTER": "Back to painting: layers and the inspector",
                "BAKE": "Open the bake view: setup, maps and results",
                "EXPORT": "Open the export view",
                "ASSISTANT": "Open the Material Assistant: what Codex is doing and every step so far"}[properties.task]

    def execute(self, context):
        from . import selection
        area = selection.session_area(context)
        if area is None:
            self.report({"ERROR"}, "Open Painter in an area first.")
            return {"CANCELLED"}
        target_window = getattr(context, "window", None)
        target_screen = getattr(context, "screen", None) or (
            target_window.screen if target_window is not None else None
        )
        target_scene = getattr(context, "scene", None) or (
            target_window.scene if target_window is not None else None
        )
        if target_scene is not None:
            target_scene["atlas_painter_active_task"] = str(self.task)
        shared_dock = False
        if bool(getattr(target_scene, "substance_painter_mode", False)):
            from .native import _painter_properties_dock_available
            shared_dock = _painter_properties_dock_available(target_screen)
        space = area.spaces.active
        desired_ui = not shared_dock
        if hasattr(space, "show_region_ui") and bool(space.show_region_ui) != desired_ui:
            space.show_region_ui = desired_ui
        region = next((r for r in area.regions if r.type == "UI"), None)
        category = {"PAINTER": "Painter", "BAKE": CATEGORY, "EXPORT": "Export", "ASSISTANT": "Assistant"}[self.task]
        if region is not None and desired_ui:
            try:
                with context.temp_override(area=area, region=region):
                    region.active_panel_category = category
            except (AttributeError, TypeError):
                self.report({"WARNING"}, f"Choose the {category} tab in the sidebar")
            region.tag_redraw()
        area.tag_redraw()
        if target_screen is not None:
            for prop_area in target_screen.areas:
                if prop_area.type == "PROPERTIES":
                    prop_area.tag_redraw()
        return {"FINISHED"}


class OP_OT_bake_view_map(bpy.types.Operator):
    bl_idname = "open_painter.bake_view_map"
    bl_label = "View Baked Map"
    bl_description = "Show this baked map in the Painter's 2D view (a source image, not a composite)"
    bl_options = {"REGISTER"}
    kind: bpy.props.StringProperty()

    def execute(self, context):
        ts = active_set(context)
        prop = next((m for m in ts.baked_maps if m.kind == self.kind), None) if ts else None
        if prop is None or prop.image is None:
            self.report({"ERROR"}, "That map has no image.")
            return {"CANCELLED"}
        from . import selection
        area = selection.session_area(context)
        if area is None:
            return {"CANCELLED"}
        if area.type != "IMAGE_EDITOR":
            with context.temp_override(area=area):
                bpy.ops.open_painter.native_view(view="IMAGE_EDITOR")
        area.spaces.active.image = prop.image
        area.spaces.active.ui_mode = "VIEW"
        area.tag_redraw()
        return {"FINISHED"}


class BakePanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY

    @classmethod
    def poll(cls, context):
        return is_bake_view(context) and active_set(context) is not None


class OP_PT_bake_setup(BakePanel, bpy.types.Panel):
    bl_label = "Setup"
    bl_order = 0

    def draw_header(self, context):
        self.layout.label(text="", icon="RENDER_STILL")

    def draw(self, context):
        ts = active_set(context)
        row = self.layout.row(align=True)
        row.label(text=f"Bake Mesh Maps · {ts.name}", icon="TEXTURE")
        row.operator("open_painter.show_task", text="Back to Painting", icon="LOOP_BACK").task = "PAINTER"
        draw_actions(self.layout, context, ts)
        draw_setup(self.layout, context, ts)


class OP_OT_bake_restore_defaults(bpy.types.Operator):
    """Restore Substance Painter defaults for Output Settings or High-Poly Parameters."""
    bl_idname = "open_painter.bake_restore_defaults"
    bl_label = "Restore Bake Defaults"
    bl_options = {"REGISTER", "UNDO"}
    section: bpy.props.EnumProperty(
        items=[
            ("OUTPUT", "Output Settings", ""),
            ("HIGH_POLY", "High-Poly Parameters", ""),
        ],
        default="OUTPUT",
    )

    def execute(self, context):
        ts = active_set(context)
        if ts is None:
            return {"CANCELLED"}
        settings = ts.bake
        if self.section == "OUTPUT":
            ts.resolution = "1024"
            settings.margin = 32
            settings.apply_diffusion = False
        else:
            settings.selected_to_active = True
            settings.cage_mode = "AUTO"
            settings.max_frontal_distance = 0.01
            settings.max_rear_distance = 0.01
            settings.relative_to_bounds = True
            settings.average_normals = True
            settings.ignore_backface = True
            settings.source_mode = "ALL"
            settings.low_poly_suffix = "_low"
            settings.high_poly_suffix = "_high"
            settings.ignore_backface_suffix = "_ignorebf"
            settings.supersample = "1"
        sync_bake_visualization(context, ts)
        return {"FINISHED"}


class OP_OT_bake_viz_clear(bpy.types.Operator):
    """Clear Baking Visualization preview overlays and restore object visibility."""
    bl_idname = "open_painter.bake_viz_clear"
    bl_label = "Clear Baking Visualization"
    bl_options = {"REGISTER"}

    def execute(self, context):
        ts = active_set(context)
        if ts is not None:
            settings = ts.bake
            settings.viz_cage_surface = False
            settings.viz_cage_wireframe = False
            settings.viz_show_uv_seams = False
            settings.viz_show_hp = True
            settings.viz_show_lp = True
            settings.viz_selected_only = False
        clear_bake_visualization(getattr(context, "scene", None))
        return {"FINISHED"}


class OP_PT_bake_visualization(BakePanel, bpy.types.Panel):
    bl_label = "Baking visualization"
    bl_order = 1

    def draw(self, context):
        draw_visualization(self.layout, context, active_set(context))


class OP_PT_bake_maps(BakePanel, bpy.types.Panel):
    bl_label = "Maps"
    bl_order = 2

    def draw(self, context):
        draw_maps(self.layout, context, active_set(context))


class OP_PT_bake_results(BakePanel, bpy.types.Panel):
    bl_label = "Baking Log & Results"
    bl_order = 3

    def draw(self, context):
        ts = active_set(context)
        draw_results(self.layout, context, ts)
        draw_actions(self.layout, context, ts)


IMAGE_CLASSES = tuple(
    type(cls.__name__.replace("bake_", "image_bake_"), (BakePanel, bpy.types.Panel),
         {"__module__": __name__, "bl_space_type": "IMAGE_EDITOR", "bl_label": cls.bl_label,
          "bl_order": cls.bl_order, "bl_idname": cls.__name__.replace("bake_", "image_bake_"), "draw": cls.draw,
          **({"draw_header": cls.draw_header} if "draw_header" in cls.__dict__ else {})})
    for cls in (OP_PT_bake_setup, OP_PT_bake_visualization, OP_PT_bake_maps, OP_PT_bake_results))

CLASSES = (
    OP_OT_show_task,
    OP_OT_bake_view_map,
    OP_OT_bake_restore_defaults,
    OP_OT_bake_viz_clear,
    OP_PT_bake_setup,
    OP_PT_bake_visualization,
    OP_PT_bake_maps,
    OP_PT_bake_results,
) + IMAGE_CLASSES



