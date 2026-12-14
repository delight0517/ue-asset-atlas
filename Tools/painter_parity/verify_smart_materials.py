"""Headless acceptance for the smart materials, and the renderer of their previews.

blender --background --factory-startup --python verify_smart_materials.py -- <addons dir with ucupaint> [out dir]

With an out dir, one rendered PNG per preset (and "BASE.png") is written there;
render into Integrations/Blender/atlas_smart_previews to refresh the thumbnails.
"""

import math
import os
import sys
import tempfile
import traceback

import addon_utils
import bpy
from mathutils import Vector

# AMS_ROOT tests a staged install instead of the sources.
ROOT = os.environ.get("AMS_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender"))


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("PASS", message)


class Layout:
    """Accepts any UI call, so the draw code runs without a window."""

    def __getattr__(self, _name):
        return lambda *args, **kwargs: Layout()


def demo_object():
    """A block with a sunk panel on top and a raised one in front: edges and creases."""
    import bmesh

    bpy.ops.mesh.primitive_cube_add(size=2)
    obj = bpy.context.active_object
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    for direction, depth in (((0, 0, 1), -0.35), ((0, -1, 0), 0.18)):
        bm.faces.ensure_lookup_table()
        bm.normal_update()
        face = max(bm.faces, key=lambda f: f.normal.dot(Vector(direction)) * f.calc_area())
        bmesh.ops.inset_individual(bm, faces=[face], thickness=0.38)
        for vert in face.verts:
            vert.co += Vector(direction) * depth
    bm.to_mesh(obj.data)
    bm.free()
    bevel = obj.modifiers.new("b", "BEVEL")
    bevel.width, bevel.segments, bevel.limit_method = 0.04, 2, "ANGLE"
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    material = bpy.data.materials.new("paint")
    material.use_nodes = True
    bsdf = material.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.03, 0.12, 0.3, 1)
    bsdf.inputs["Roughness"].default_value = 0.55
    obj.data.materials.clear()
    obj.data.materials.append(material)
    return obj


def studio():
    scene = bpy.context.scene
    camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(camera)
    camera.location = (3.6, -4.6, 3.4)
    camera.rotation_euler = Vector((-3.6, 4.6, -3.4)).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = 62
    scene.camera = camera
    for name, rotation, power in (("key", (40, 0, -30), 3.0), ("fill", (60, 0, 80), 1.2)):
        light = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
        light.data.energy = power
        light.rotation_euler = [math.radians(v) for v in rotation]
        scene.collection.objects.link(light)
    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.22, 0.22, 0.23, 1)
    scene.world = world
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.render.resolution_x = scene.render.resolution_y = 384
    scene.view_settings.view_transform = "Standard"


def render(path):
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path)
    pixels = [0.0] * len(image.pixels)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return pixels


def difference(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def mean(image):
    pixels = [0.0] * len(image.pixels)
    image.pixels.foreach_get(pixels)
    return sum(pixels[0::4]) / (len(pixels) / 4)


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    out = os.path.abspath(args[1]) if len(args) > 1 else tempfile.mkdtemp(prefix="ams_smart_")
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, args[0])
    sys.path.insert(0, ROOT)
    addon_utils.enable("ucupaint", default_set=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    import atlas_material_studio as ams
    import atlas_painter_layers as apl

    ams.register()
    apl.register()
    smart = ams.smart()
    check(hasattr(bpy.types, "AMS_OT_smart_picker"), "picker is registered")
    studio()
    common = ams._uc("common")

    base = None
    for key, label, _tip, specs in smart.PRESETS:
        for obj in [o for o in bpy.data.objects if o.type == "MESH"]:
            bpy.data.objects.remove(obj)
        obj = demo_object()
        apl.ensure_stack(bpy.context)
        before = render(os.path.join(out, "BASE.png"))
        base = base or before
        count = len(ams._active_yp(bpy.context).layers)
        check(bpy.ops.ams.smart_material(preset=key) == {"FINISHED"}, f"{key} applies")
        yp = ams._active_yp(bpy.context)
        check(len(yp.layers) == count + len(specs), f"{key} adds {len(specs)} layer(s), original kept")
        for layer in yp.layers:
            generated = [m for m in layer.masks if m.name.endswith("자동")]
            if not generated:
                continue
            image = common.get_mask_source(generated[0]).image
            value = mean(image)
            check(0.002 < value < 0.9, f"{key} {layer.name} mask is partial ({value:.3f})")
            check([m.name.split()[-1] for m in layer.masks] == ["자동", "더하기", "지우기"],
                  f"{key} has add and erase paint masks")
        after = render(os.path.join(out, key + ".png"))
        picker = type("Picker", (), {"layout": Layout()})()
        smart.AMS_OT_smart_picker.draw(picker, bpy.context)
        apl.draw_properties(Layout(), bpy.context)
        change = difference(before, after)
        check(change > 0.004, f"{key} is visible in the render ({change:.4f})")

        layer = yp.layers[yp.active_layer_index]
        image = common.get_mask_source(layer.masks[0]).image
        start = image.ams_range
        image.ams_range = 0.0
        low = render(os.path.join(out, "_low.png"))
        image.ams_range = 1.0
        high = render(os.path.join(out, "_high.png"))
        check(difference(low, high) > 0.002, f"{key} range changes the render ({difference(low, high):.4f})")
        image.ams_range = start

        # Hand painting: erasing everything hides the layer, adding everything covers it.
        index = yp.active_layer_index
        check(bpy.ops.ams.smart_paint(layer_index=index, mask_index=2, value=0.0) == {"FINISHED"},
              f"{key} erase mask can be painted")
        check(obj.mode == "TEXTURE_PAINT", f"{key} is in paint mode")
        shown = render(os.path.join(out, "_shown.png"))
        bpy.ops.ams.fill(value=0.0)
        erased = render(os.path.join(out, "_erased.png"))
        check(difference(shown, erased) > 0.001, f"{key} painting black erases it")
        bpy.ops.ams.fill(value=1.0)
        bpy.ops.ams.paint(layer_index=index, mask_index=1)
        bpy.ops.ams.fill(value=1.0)
        added = render(os.path.join(out, "_added.png"))
        check(difference(shown, added) > 0.001, f"{key} painting white adds more")
        bpy.ops.object.mode_set(mode="OBJECT")

    for name in ("_low", "_high", "_shown", "_erased", "_added"):
        os.remove(os.path.join(out, name + ".png"))

    # Undo takes the preset's layers away again.
    for obj in [o for o in bpy.data.objects if o.type == "MESH"]:
        bpy.data.objects.remove(obj)
    demo_object()
    apl.ensure_stack(bpy.context)
    count = len(ams._active_yp(bpy.context).layers)
    bpy.ops.ed.undo_push(message="before")
    bpy.ops.ams.smart_material(preset="EDGE_WEAR")
    bpy.ops.ed.undo_push(message="after")
    bpy.ops.ed.undo()
    check(len(ams._active_yp(bpy.context).layers) == count, "undo removes the smart layer")
    apl.unregister()
    ams.unregister()
    print("ALL PASS", bpy.app.version_string, out)


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
