"""Headless acceptance for atlas_material_studio with the real Ucupaint add-on.

blender --background --factory-startup --python verify_material_studio.py -- <addons dir with ucupaint>
"""

import os
import sys
import tempfile
import traceback

import addon_utils
import bpy

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender"))


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("PASS", message)


def image_mean(image):
    pixels = [0.0] * len(image.pixels)
    image.pixels.foreach_get(pixels)
    return sum(pixels[0::4]) / (len(pixels) / 4)


def cube(name, x, uv=True):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
    obj = bpy.context.active_object
    obj.name = name
    if not uv:
        while obj.data.uv_layers:
            obj.data.uv_layers.remove(obj.data.uv_layers[0])
    return obj


def select(active, *others):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in (active, *others):
        obj.select_set(True)
    bpy.context.view_layer.objects.active = active


def mask_image_of(common, mask):
    return common.get_mask_source(mask).image


def check_round_two(ams, common, moss):
    """Named mixes, the "+" menu, masks on several layers, invert, effects, thumbnails."""
    obj = cube("Round2", 16)
    select(obj)
    bpy.context.scene.ams_color = (0.8, 0.1, 0.1)
    bpy.ops.ams.color_layer(target="NEW")
    base = obj.active_material
    bpy.context.scene.ams_stack_source = moss
    check(bpy.ops.ams.stack_material(mix_name="내 믹스") == {"FINISHED"}, "stack with a typed name")
    mix = obj.active_material
    check(mix.name == "내 믹스" and mix != base, "new mixed material has the typed name")

    # The "+" menu lists mixes; clicking one assigns it.
    check(mix in ams.mixed_materials() and base not in ams.mixed_materials(), "menu lists mixes only")
    other = cube("PlusTarget", 20, uv=False)
    select(other)
    check(bpy.ops.ams.assign_material(name=mix.name) == {"FINISHED"}, "assign from the + menu")
    check(other.active_material == mix and bool(other.data.uv_layers), "mix assigned, UVs made")

    # Selected faces only in edit mode.
    faced = cube("Faces", 24)
    faced.data.materials.append(base)
    select(faced)
    for polygon in faced.data.polygons:
        polygon.select = polygon.index == 0
    for element in (*faced.data.edges, *faced.data.vertices):
        element.select = False
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    faced.data.polygons[0].select = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.ams.assign_material(name=mix.name)
    bpy.ops.object.mode_set(mode="OBJECT")
    used = [p.material_index for p in faced.data.polygons]
    check(used.count(1) == 1 and faced.data.materials[1] == mix, f"only the selected face changes ({used})")

    # Check two layers, add a white mask to both.
    select(obj)

    def layers():
        return ams.yp_node_of(obj.active_material).node_tree.yp.layers

    yp = ams.yp_node_of(mix).node_tree.yp
    bpy.ops.ams.pick_layer(layer_index=0)
    bpy.ops.ams.pick_layer(layer_index=1)
    check(ams.picked_indices(yp) == [0, 1], "several layers can be checked")
    counts = [len(layer.masks) for layer in layers()]
    views = [area.spaces.active.shading for window in bpy.context.window_manager.windows
             for area in window.screen.areas if area.type == "VIEW_3D"]
    for shading in views:
        shading.type = "SOLID"
    check(bpy.ops.ams.add_mask(kind="WHITE") == {"FINISHED"}, "white mask button")
    check([len(layer.masks) for layer in layers()] == [n + 1 for n in counts], "mask added to every checked layer")
    white = layers()[yp.active_layer_index].masks[-1]
    check(image_mean(mask_image_of(common, white)) > 0.99, "white mask starts white")
    check(white.blend_type == "MULTIPLY", "mask multiplies")
    check(obj.mode == "TEXTURE_PAINT" and white.active_edit, "new mask is ready to paint")
    check(bpy.context.tool_settings.image_paint.canvas == mask_image_of(common, white), "brush paints it")
    check(bool(views) and all(s.type == "MATERIAL" for s in views), "viewport shows real colors while painting")
    check(not yp.preview_mode, "no grayscale preview while painting")

    check(bpy.ops.ams.mask_view(mask_only=True) == {"FINISHED"} and yp.preview_mode, "mask-only view on")
    check(bpy.ops.ams.mask_view(mask_only=False) == {"FINISHED"} and not yp.preview_mode, "back to real colors")

    bpy.ops.ams.pick_layer(layer_index=0)
    bpy.ops.ams.pick_layer(layer_index=1)
    check(ams.picked_indices(yp) == [], "layers can be unchecked")
    count = len(layers()[0].masks)
    check(bpy.ops.ams.add_mask(kind="BLACK") == {"FINISHED"}, "black mask button")
    active = yp.active_layer_index
    black_index = len(layers()[active].masks) - 1
    black = mask_image_of(common, layers()[active].masks[black_index])
    check(image_mean(black) < 0.01, "black mask starts black")

    # Thumbnails follow the pixels.
    preview = ams._thumb(black)
    check(preview is not None and max(list(preview.image_pixels_float)[0::4]) < 0.01, "thumbnail of a black mask")

    # Invert an image mask while painting.
    check(bpy.ops.ams.invert_mask(layer_index=active, mask_index=black_index) == {"FINISHED"}, "invert mask")
    check(image_mean(black) > 0.99 and obj.mode == "TEXTURE_PAINT", "inverted pixels, still painting")
    check(min(list(preview.image_pixels_float)[0::4]) > 0.99, "thumbnail updated")
    bpy.ops.ams.invert_mask(layer_index=active, mask_index=black_index)
    check(image_mean(black) < 0.01, "invert again restores")

    check(bpy.ops.ams.remove_mask(layer_index=active, mask_index=black_index) == {"FINISHED"}, "delete mask")
    check(len(layers()[active].masks) == black_index and obj.mode == "TEXTURE_PAINT", "mask deleted")

    # Procedural effect limited by a paint mask.
    bpy.ops.object.mode_set(mode="OBJECT")
    before = len(layers())
    check(bpy.ops.ams.effect_layer(kind="NOISE") == {"FINISHED"}, "effect layer")
    check(len(layers()) == before + 1, "effect is its own layer")
    effect = layers()[yp.active_layer_index]
    kinds = [mask.type for mask in effect.masks]
    check(kinds == ["NOISE", "IMAGE"], f"effect mask plus paint mask ({kinds})")
    check(effect.masks[0].texcoord_type == "Object", "effect does not depend on UVs")
    check(effect.masks[1].active_edit and obj.mode == "TEXTURE_PAINT", "paint mask ready")
    effect_index = yp.active_layer_index
    bpy.ops.ams.invert_mask(layer_index=effect_index, mask_index=0)
    modifiers = layers()[effect_index].masks[0].modifiers
    check([(m.type, m.enable) for m in modifiers] == [("INVERT", True)], "procedural mask inverted")
    bpy.ops.ams.invert_mask(layer_index=effect_index, mask_index=0)
    check(not layers()[effect_index].masks[0].modifiers[0].enable, "procedural invert toggles off")

    # A material without any mix gets a new one from "+ 색"; the original stays.
    bpy.ops.object.mode_set(mode="OBJECT")
    lone = cube("Lone", 28)
    select(lone)
    bpy.ops.ams.color_layer(target="NEW")
    plain_base = lone.active_material
    bpy.ops.ams.color_layer(target="ON_TOP")
    check(lone.active_material != plain_base and ams.is_mix(lone.active_material), "+색 makes a new mix")
    check(len(ams.yp_node_of(plain_base).node_tree.yp.layers) == 1, "its original is untouched")


def main():
    sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
    sys.path.insert(0, ROOT)
    addon_utils.enable("ucupaint", default_set=True)
    import atlas_material_studio as ams

    ams.register()
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    common = ams._uc("common")

    folder = tempfile.mkdtemp(prefix="ams_tex_")
    names = ["brick_color.png", "brick_roughness.png", "brick_normal.png", "brick_ao.png"]
    for name in names:
        image = bpy.data.images.new(name, 8, 8)
        image.filepath_raw = os.path.join(folder, name)
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)

    source = cube("Source", 0)
    result = bpy.ops.ams.texture_material(
        directory=folder + os.sep, files=[{"name": n} for n in names], target="NEW")
    check(result == {"FINISHED"}, "texture material operator finishes")
    mat = source.active_material
    check(mat.name == "brick", f"material named from files ({mat.name})")
    yp = ams.yp_node_of(mat).node_tree.yp
    check(len(yp.layers) == 1, "one layer holds every texture")
    channel_names = [c.name for c in yp.channels]
    check("Ambient Occlusion" in channel_names, f"AO channel added from file name ({channel_names})")
    enabled = [yp.channels[i].name for i, c in enumerate(yp.layers[0].channels) if c.enable]
    check({"Color", "Roughness", "Normal"} <= set(enabled), f"channels wired ({enabled})")

    # A second, separately made material stacked on top.
    other = cube("Other", 4)
    bpy.context.scene.ams_color = (0.1, 0.6, 0.2)
    bpy.ops.ams.color_layer(target="NEW")
    moss = other.active_material
    moss.name = "moss"
    select(source)
    bpy.context.scene.ams_stack_source = moss
    brick = source.active_material
    check(bpy.ops.ams.stack_material() == {"FINISHED"}, "stack material operator finishes")
    mix = source.active_material
    check(mix != brick and ams.is_mix(mix), "mixing creates a new material")
    check(mix.name == "brick + moss", f"new material is named from both ({mix.name})")
    check(mix.use_fake_user and brick.use_fake_user, "mix and original both stay in the file")
    check(len(ams.yp_node_of(brick).node_tree.yp.layers) == 1, "original material is untouched")
    check(len(ams.yp_node_of(moss).node_tree.yp.layers) == 1, "stacked source is untouched")
    yp = ams.yp_node_of(source.active_material).node_tree.yp
    check(len(yp.layers) == 2, f"two layers in one material ({[l.name for l in yp.layers]})")
    top = yp.layers[0]
    check(any(m.type == "IMAGE" for m in top.masks), "stacked layer gets a paint mask")
    mask_image = common.get_mask_source(top.masks[0]).image
    check(image_mean(mask_image) < 0.01, "new mask starts black")

    # A plain non-Ucupaint material stacked on top as well.
    plain = bpy.data.materials.new("plain_red")
    plain.use_nodes = True
    plain.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (1, 0, 0, 1)
    bpy.context.scene.ams_stack_source = plain
    bpy.ops.ams.stack_material()
    yp = ams.yp_node_of(source.active_material).node_tree.yp
    check(len(yp.layers) == 3, "plain material can be stacked too")
    check(source.active_material == mix, "stacking onto a mix keeps editing that mix")
    check(ams.yp_node_of(plain) is None, "plain source is untouched")

    # Paint and face fill.
    top_index = next(i for i, l in enumerate(yp.layers) if l.name == top.name)
    check(bpy.ops.ams.paint(layer_index=top_index, mask_index=0) == {"FINISHED"}, "mask paint mode")
    check(source.mode == "TEXTURE_PAINT", "object is in texture paint mode")
    mask_image = common.get_mask_source(yp.layers[top_index].masks[0]).image
    canvas = bpy.context.tool_settings.image_paint.canvas
    check(canvas == mask_image, "brush paints the mask image")
    for polygon in source.data.polygons:
        polygon.select = polygon.index == 0
    bpy.ops.ams.fill(value=1.0, selected_only=True)
    partial = image_mean(mask_image)
    check(0.05 < partial < 0.4, f"selected face fill covers only that face ({partial:.3f})")

    # Reuse on an object without UVs: separate mask, shared textures.
    bpy.ops.object.mode_set(mode="OBJECT")
    target = cube("Target", 8, uv=False)
    select(source, target)
    bpy.context.scene.ams_apply_mode = "BLACK"
    check(bpy.ops.ams.apply_to_selected() == {"FINISHED"}, "apply to selected finishes")
    copy = target.active_material
    check(copy is not None and copy != source.active_material, "target got its own material")
    check(bool(target.data.uv_layers), "target got UVs")
    copy_tree = ams.yp_node_of(copy).node_tree
    source_tree = ams.yp_node_of(source.active_material).node_tree
    check(copy_tree != source_tree, "layer tree is independent")
    check(len(copy_tree.yp.layers) == 3, "all layers came across")
    copy_top = next(l for l in copy_tree.yp.layers if l.name == top.name)
    copy_mask = common.get_mask_source(copy_top.masks[0]).image
    check(copy_mask != mask_image, "mask image is separate")
    check(image_mean(copy_mask) < 0.01, "target mask starts empty")
    check(abs(image_mean(mask_image) - partial) < 1e-4, "source mask untouched")

    def files_of(tree):
        found = set()
        for layer in tree.yp.layers:
            if layer.type == "IMAGE":
                found.add(common.get_layer_source(layer).image.filepath)
        return found

    check(files_of(copy_tree) == files_of(source_tree), "file textures are shared, not duplicated")
    select(target)
    bpy.ops.ams.fill(value=1.0)
    check(abs(image_mean(mask_image) - partial) < 1e-4, "painting the target leaves the source alone")

    bpy.context.scene.ams_apply_mode = "KEEP"
    keep = cube("Keep", 12)
    select(source, keep)
    bpy.ops.ams.apply_to_selected()
    keep_tree = ams.yp_node_of(keep.active_material).node_tree
    keep_top = next(l for l in keep_tree.yp.layers if l.name == top.name)
    keep_mask = common.get_mask_source(keep_top.masks[0]).image
    check(abs(image_mean(keep_mask) - partial) < 1e-2, "KEEP copies the painted mask")

    select(source)
    check(bpy.ops.ams.add_paint_layer() == {"FINISHED"}, "paint layer added")
    check(bpy.ops.ams.save_asset() == {"FINISHED"}, "saved as asset")
    bpy.ops.object.mode_set(mode="OBJECT")
    check_round_two(ams, common, moss)
    ams.unregister()
    print("MATERIAL_STUDIO_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
