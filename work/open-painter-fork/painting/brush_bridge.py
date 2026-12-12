"""Native Blender 5.2 texture brush assets and unified settings."""

import bpy


def ensure_brush(context):
    paint = context.scene.tool_settings.image_paint
    if (paint.brush is None or paint.brush.library) and (
        context.object is None or context.object.mode != "TEXTURE_PAINT"
    ):
        raise ValueError(
            "Start painting on a paint layer or painted mask before choosing a brush or alpha."
        )
    if paint.brush is None:
        bpy.ops.brush.asset_activate(
            asset_library_type="ESSENTIALS",
            relative_asset_identifier="brushes/essentials_brushes-mesh_texture.blend/Brush/Paint Hard",
        )
    if paint.brush is None:
        raise ValueError("Choose a Texture Paint brush from Blender’s asset shelf.")
    if paint.brush.library:
        # Blender permits scalar edits on essential brushes but rejects local
        # texture IDs on them. Activate a .blend-local brush asset first.
        from ..constants import OWNER

        source = paint.brush
        source_key = source.library.filepath + "/" + source.name
        local = next(
            (
                b
                for b in bpy.data.brushes
                if not b.library and b.get("open_painter_brush_source") == source_key
            ),
            None,
        )
        if local is None:
            local = source.copy()
            local.name = "OP · " + source.name
            local[OWNER] = True
            local["open_painter_brush_source"] = source_key
            local.use_fake_user = True
            # Match Painter's 5% minimum tablet response for newly localized brushes.
            for curve_name in ("curve_size", "curve_strength"):
                try:
                    mapping = getattr(local, curve_name, None)
                    if mapping and mapping.curves and mapping.curves[0].points:
                        point = min(mapping.curves[0].points, key=lambda item: float(item.location[0]))
                        if abs(float(point.location[1])) < 1e-6:
                            point.location[1] = 0.05
                            mapping.update()
                except (AttributeError, IndexError, TypeError, ValueError, ReferenceError):
                    pass
            local.asset_mark()
        bpy.ops.brush.asset_activate(
            asset_library_type="LOCAL", relative_asset_identifier="Brush/" + local.name
        )
        if paint.brush != local:
            raise ValueError("Could not activate the local paint brush.")
    return paint.brush


def draw(layout, context):
    paint = context.scene.tool_settings.image_paint
    brush = paint.brush
    if not brush:
        layout.label(text="Enter Paint to load a brush.")
        return

    # 1. BRUSH
    brush_box = layout.box()
    brush_box.label(text="BRUSH", icon="BRUSH_DATA")
    brush_box.prop(brush, "image_brush_type", text="Tool")
    if brush.image_brush_type == "SOFTEN":
        brush_box.prop(brush, "direction", text="Soften / Sharpen")
        brush_box.prop(brush, "blur_mode", text="Blur Kernel")
    if brush.image_brush_type == "CLONE":
        brush_box.prop(paint, "use_clone_layer", text="Clone from Paint Slot")
        if context.area and context.area.type == "IMAGE_EDITOR":
            brush_box.template_ID(paint, "clone_image", open="image.open")

    unified = paint.unified_paint_settings
    size_owner = unified if getattr(unified, "use_unified_size", False) else brush
    strength_owner = unified if getattr(unified, "use_unified_strength", False) else brush
    color_targ = unified if getattr(unified, "use_unified_color", False) else brush

    color_row = brush_box.row(align=True)
    color_row.prop(color_targ, "color", text="FG")
    color_row.operator("paint.brush_colors_flip", text="", icon="ARROW_LEFTRIGHT")
    if hasattr(color_targ, "secondary_color"):
        color_row.prop(color_targ, "secondary_color", text="BG")

    row = brush_box.row(align=True)
    row.prop(size_owner, "size", text="Size")
    row.prop(brush, "use_pressure_size", text="", icon="STYLUS_PRESSURE")
    if hasattr(brush, "atlas_painter_minimum_size"):
        brush_box.prop(brush, "atlas_painter_minimum_size", text="Minimum Size (%)", slider=True)

    if hasattr(brush, "flow"):
        flow_row = brush_box.row(align=True)
        flow_row.prop(brush, "flow", text="Flow")
        if hasattr(brush, "use_flow_pressure"):
            flow_row.prop(brush, "use_flow_pressure", text="", icon="STYLUS_PRESSURE")

    row = brush_box.row(align=True)
    row.prop(strength_owner, "strength", text="Stroke opacity")
    row.prop(brush, "use_pressure_strength", text="", icon="STYLUS_PRESSURE")
    if hasattr(brush, "atlas_painter_minimum_opacity"):
        brush_box.prop(
            brush,
            "atlas_painter_minimum_opacity",
            text="Minimum Stroke Opacity (%)",
            slider=True,
        )

    brush_box.prop(brush, "spacing", text="Spacing")

    slot = getattr(brush, "mask_texture_slot", None) or getattr(brush, "texture_slot", None)
    if slot is not None:
        if hasattr(slot, "angle"):
            brush_box.prop(slot, "angle", text="Angle")
        if hasattr(slot, "use_rake"):
            brush_box.prop(slot, "use_rake", text="Follow Path")
        if hasattr(slot, "use_random"):
            brush_box.prop(slot, "use_random", text="Random Angle")
        if getattr(slot, "use_random", False) and hasattr(slot, "random_angle"):
            brush_box.prop(slot, "random_angle", text="Angle Jitter")

    jitter_row = brush_box.row(align=True)
    jitter_row.prop(brush, "jitter", text="Position Jitter")
    if hasattr(brush, "use_pressure_jitter"):
        jitter_row.prop(brush, "use_pressure_jitter", text="", icon="STYLUS_PRESSURE")
    if hasattr(brush, "jitter_unit"):
        brush_box.prop(brush, "jitter_unit", text="Jitter Space")
    if hasattr(brush, "use_scene_spacing"):
        brush_box.prop(brush, "use_scene_spacing", text="Spacing Space")
    cull_row = brush_box.row(align=True)
    if hasattr(paint, "use_occlude"):
        cull_row.prop(paint, "use_occlude", text="Occlude")
    if hasattr(paint, "use_backface_culling"):
        cull_row.prop(paint, "use_backface_culling", text="Backface culling")
    if hasattr(brush, "use_locked_size"):
        brush_box.prop(brush, "use_locked_size", text="Size Space")
    elif hasattr(brush, "use_scene_size"):
        brush_box.prop(brush, "use_scene_size", text="Size Space (World)")
    brush_box.prop(brush, "use_smooth_stroke", text="Stabilize Stroke")
    if brush.use_smooth_stroke:
        brush_box.prop(brush, "smooth_stroke_radius", text="Stabilization Radius")
        brush_box.prop(brush, "smooth_stroke_factor", text="Stabilization Factor")
    brush_box.prop(brush, "blend", text="Brush Blend")

    # 2. ALPHA
    alpha_box = layout.box()
    alpha_box.label(text="ALPHA", icon="TEXTURE")
    alpha_box.template_ID(brush, "mask_texture", new="texture.new")
    if hasattr(brush, "hardness"):
        alpha_box.prop(brush, "hardness", text="Hardness", slider=True)
    row = alpha_box.row(align=True)
    row.operator("open_painter.import_alpha", text="Import Alpha", icon="IMAGE_DATA")
    row.operator("open_painter.brush_action", text="", icon="X").action = "CLEAR_ALPHA"
    if brush.mask_texture:
        mask_slot = brush.mask_texture_slot
        alpha_box.prop(mask_slot, "mask_map_mode", text="Alpha Mapping")
        alpha_box.prop(mask_slot, "angle", text="Alpha Rotation")
        alpha_box.prop(mask_slot, "use_rake", text="Follow Stroke")
        alpha_box.prop(mask_slot, "use_random", text="Random Alpha Rotation")
        if mask_slot.use_random:
            alpha_box.prop(mask_slot, "random_angle", text="Angle Jitter")

    # 3. STENCIL
    stencil_box = layout.box()
    stencil_box.label(text="STENCIL", icon="IMAGE_PLANE")
    if brush.mask_texture:
        if hasattr(brush.mask_texture, "extension"):
            stencil_box.prop(brush.mask_texture, "extension", text="Tiling mode")
        mask_slot = brush.mask_texture_slot
        if mask_slot.mask_map_mode == "STENCIL":
            srow = stencil_box.row(align=True)
            srow.operator("brush.stencil_fit_image_aspect", text="Fit Stencil").mask = True
            srow.operator("brush.stencil_reset_transform", text="Reset Stencil").mask = True
        else:
            stencil_box.prop(mask_slot, "mask_map_mode", text="Mode")
    else:
        stencil_box.label(text="Stencil: No Resource Selected", icon="BLANK1")

    # 4. GRAYSCALE
    project = context.scene.open_painter
    if project.paint_mask or project.paint_channel not in {"BASE_COLOR", "NORMAL", "EMISSION"}:
        gray_box = layout.box()
        gray_box.label(text="GRAYSCALE", icon="MOD_MASK")
        grow = gray_box.row(align=True)
        grow.prop(project, "paint_value", text="Uniform value", slider=True)
        grow.operator("paint.open_painter_shortcut", text="", icon="ARROW_LEFTRIGHT").action = "INVERT_MASK_VALUE"
        qrow = gray_box.row(align=True)
        qrow.operator("open_painter.brush_action", text="Black (0)").action = "BLACK"
        qrow.operator("open_painter.brush_action", text="White (1)").action = "WHITE"


def color_owner(scene):
    """Return the native owner of the brush color, respecting unified settings."""
    paint = scene.tool_settings.image_paint
    if not paint.brush:
        return None
    return (
        paint.unified_paint_settings
        if paint.unified_paint_settings.use_unified_color
        else paint.brush
    )


def get_value(project):
    owner = color_owner(project.id_data)
    return owner.color[0] if owner else 0.5


def set_value(project, value):
    owner = color_owner(project.id_data)
    if owner:
        owner.color = (value, value, value)

