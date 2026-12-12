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
    check(bpy.ops.ams.stack_material() == {"FINISHED"}, "stack material operator finishes")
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
    ams.unregister()
    print("MATERIAL_STUDIO_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
