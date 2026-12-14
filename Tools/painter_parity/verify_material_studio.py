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


def check_painter_layers(ams, common):
    """The Painter style layer stack: widgets, clicks, toolbar, order, folders, channels."""
    apl = sys.modules["atlas_painter_layers"]
    context = bpy.context
    obj = cube("Painter", 32)
    select(obj)
    context.scene.ams_color = (0.4, 0.2, 0.1)

    def yp():
        return ams.yp_node_of(obj.active_material).node_tree.yp

    def names():
        return [layer.name for layer in yp().layers]

    def widgets():
        return apl.build(context, 420, 900, 1.0)

    def click(action, **modifiers):
        """Click the middle of the widget that carries this action."""
        items = widgets()
        widget = next(w for w in items if w.action == action)
        found = apl.hit(items, widget.x + widget.w / 2, widget.y + widget.h / 2)
        check(found is not None and found.action == action, f"widget {action} is clickable")
        apl.perform(context, action, **modifiers)

    check(any(w.action == ("tool", "FILL") for w in widgets()), "empty object offers a fill layer")
    click(("tool", "FILL"))
    check(names() == ["Fill layer 1"], f"fill layer button ({names()})")
    fill = yp().layers[0]
    enabled = [yp().channels[i].name for i, ch in enumerate(fill.channels) if ch.enable]
    check(enabled == ["Color", "Metallic", "Roughness"], f"fill layer drives color/metal/rough ({enabled})")
    check(not fill.masks, "fill layer starts without a mask")

    click(("tool", "PAINT"))
    check(names() == ["Layer 1", "Fill layer 1"], f"paint layer goes above ({names()})")
    check(obj.mode == "TEXTURE_PAINT", "paint layer is ready to paint")
    check({t[1] for t in apl.TOOLS} == {w.data["glyph"] for w in widgets()
                                          if w.action and w.action[0] == "tool"}, "seven toolbar icons")

    # Mask on the fill layer: two thumbnails, the orange bar marks the target.
    click(("thumb", 1, -1))
    check(yp().active_layer_index == 1, "content thumbnail selects the layer")
    bpy.ops.ams.add_mask(kind="BLACK")

    def bars():
        found = {}
        items = widgets()
        for thumb in (w for w in items if w.kind == "thumb"):
            bar = next(w for w in items if w.kind == "rect" and w.h == 4
                       and (w.x, w.y) == (thumb.x, thumb.y - 6))
            found[(thumb.data["layer"], thumb.data["mask"])] = bar.data["color"] == apl.ORANGE
        return found

    check(bars() == {(0, -1): False, (1, -1): False, (1, 0): True}, f"orange bar under the mask {bars()}")
    click(("thumb", 1, -1))
    check(bars()[(1, -1)] and not bars()[(1, 0)], "clicking the content thumbnail moves the target")
    check(context.tool_settings.image_paint.canvas is None, "a fill layer leaves nothing to paint on")
    click(("thumb", 1, 0))
    mask = yp().layers[1].masks[0]
    check(mask.active_edit and obj.mode == "TEXTURE_PAINT", "clicking the mask thumbnail paints the mask")
    check(context.tool_settings.image_paint.canvas == mask_image_of(common, mask), "brush is on the mask")
    click(("thumb", 1, 0), shift=True)
    check(not yp().layers[1].masks[0].enable, "shift-click disables the mask")
    click(("thumb", 1, 0), shift=True)
    check(yp().layers[1].masks[0].enable, "shift-click again enables it")

    # Several masks show as a stack under the selected layer.
    bpy.ops.ams.add_mask(kind="NOISE")
    click(("thumb", 1, 0))
    stack = [w for w in widgets() if w.action and w.action[0] == "mask_eye"]
    check(len(stack) == 2, "mask stack lists every mask")
    check(apl.opens_popup(("blend", 1)) and apl.opens_popup(("tool", "MASK"))
          and not apl.opens_popup(("tool", "PAINT")), "menus open on release")
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    apl.new_layer(context, "FOLDER")
    check(obj.mode == "TEXTURE_PAINT", "adding a folder keeps paint mode")
    apl.delete_layers(context, [yp().active_layer_index])
    click(("thumb", names().index("Fill layer 1"), 0))
    click(("mask_eye", 1, 1))
    check(not yp().layers[1].masks[1].enable, "mask stack eye")
    click(("mask_remove", 1, 1))
    check(len(yp().layers[1].masks) == 1, "mask stack delete")

    # Eye, blend and opacity follow the channel dropdown.
    click(("eye", 0))
    check(not yp().layers[0].enable, "eye hides the layer")
    click(("eye", 0))
    check(yp().layers[0].enable, "eye shows the layer again")

    def column(kind, index):
        return next(w.data["text"] for w in widgets() if w.action == (kind, index))

    yp().active_channel_index = 0
    apl.select_layer(context, 1)
    bpy.ops.ams.set_blend(blend="MULTIPLY")
    ams.set_value(yp().layers[1].channels[0], "intensity_value", 0.4)
    check((column("blend", 1), column("opacity", 1)) == ("Mul", "40"), "blend and opacity column")
    yp().active_channel_index = [c.name for c in yp().channels].index("Roughness")
    check((column("blend", 1), column("opacity", 1)) == ("Norm", "100"), "other channel has its own")
    check(column("blend", 0) == "—", "disabled channel shows a dash")
    yp().active_channel_index = 0

    # Folder, drag into it, move, rename-safe parents.
    apl.select_layer(context, 0)
    click(("tool", "FOLDER"))
    check(names() == ["Folder 1", "Layer 1", "Fill layer 1"], f"folder above selection ({names()})")
    check(apl.move_layer(context, 1, 1, 0), "drag a layer into the folder")
    check(yp().layers[1].parent_idx == 0 and names()[1] == "Layer 1", "layer is inside the folder")
    depth = next(w.x for w in widgets() if w.action == ("thumb", 1, -1))
    check(depth > next(w.x for w in widgets() if w.action == ("thumb", 2, -1)), "child row is indented")
    check(not apl.move_layer(context, 0, 1, 0), "a folder cannot go into itself")
    click(("expand", 0))
    check(apl.shown_rows(yp()) == [0, 2], "collapsed folder hides its content")
    click(("expand", 0))
    check(apl.move_step(context, 0, "DOWN") and names() == ["Fill layer 1", "Folder 1", "Layer 1"],
          f"folder moves with its content ({names()})")
    check(yp().layers[2].parent_idx == 1, "child still belongs to the folder")
    check(len(yp().layers[0].masks) == 1, "mask travelled with its layer")
    check(apl.move_layer(context, 2, 0, -1) and names() == ["Layer 1", "Fill layer 1", "Folder 1"],
          f"drag out of the folder ({names()})")
    check(all(layer.parent_idx == -1 for layer in yp().layers), "nothing left in the folder")

    # Multi select, group, duplicate, delete.
    apl.select_layer(context, 0)
    click(("name", 1), ctrl=True)
    check(ams.picked_indices(yp()) == [0, 1], "ctrl-click selects several layers")
    click(("name", 2), shift=True)
    check(len(ams.picked_indices(yp())) >= 2, "shift-click selects a range")
    click(("name", 0))
    check(ams.picked_indices(yp()) == [] and yp().active_layer_index == 0, "plain click selects one")
    apl.group_layers(context, [0, 1])
    folder = names()[0]
    check(yp().layers[0].type == "GROUP" and [l.parent_idx for l in yp().layers][1:3] == [0, 0],
          f"group selected layers ({names()})")
    apl.select_layer(context, 2)
    apl.duplicate_layer(context, 2)
    check(len(yp().layers) == 5, f"duplicate ({names()})")
    apl.select_layer(context, names().index(folder))
    click(("tool", "DELETE"))
    check(folder not in names() and len(yp().layers) == 1, f"trash removes a folder with content ({names()})")

    # Channel view in the 3D view stays while painting.
    apl.view_channel(context, 0)
    check(yp().preview_mode and apl.viewed_channel(yp()) == 0, "single channel view")
    bpy.ops.ams.add_mask(kind="WHITE")
    check(yp().preview_mode, "channel view stays while painting")
    apl.view_channel(context, -1)
    check(not yp().preview_mode, "back to the material")

    # Tabs.
    click(("tab", "SETTINGS"))
    check(any(w.action == ("channel", 1) for w in widgets()), "texture set settings lists channels")
    click(("tab", "SETS"))
    check(any(w.action == ("set", 0) for w in widgets()), "texture set list shows material slots")
    click(("tab", "LAYERS"))

    # Display thumbnails: transparent paint layers sit on a checker.
    blank = bpy.data.images.new("blank", 8, 8, alpha=True)
    blank.pixels.foreach_set([0.0] * len(blank.pixels))
    values = apl.thumb_rgba(blank)
    check(0.7 < values[0] < 0.95 and values[3] == 1.0, "transparent pixels show a checker")
    bpy.ops.object.mode_set(mode="OBJECT")

    # A plain material is copied, never edited.
    plain_obj = cube("PlainFill", 36)
    plain = bpy.data.materials.new("plain_blue")
    plain.use_nodes = True
    plain_obj.data.materials.append(plain)
    select(plain_obj)
    apl.new_layer(context, "FILL")
    check(plain_obj.active_material != plain and ams.yp_node_of(plain) is None,
          "plain material stays untouched")


def bake_faces(ams, obj, mat, channel, slots):
    """Bake one channel of the layered material; return the color per original slot."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.device = "CPU"
    select(obj)
    tree = mat.node_tree
    node = ams.yp_node_of(mat)
    output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
    shader = output.inputs["Surface"].links[0].from_socket
    emit = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(node.outputs[channel], emit.inputs["Color"])
    tree.links.new(emit.outputs[0], output.inputs["Surface"])
    image = bpy.data.images.new("bake_check", 256, 256, float_buffer=True)
    target = tree.nodes.new("ShaderNodeTexImage")
    target.image = image
    tree.nodes.active = target
    bpy.ops.object.bake(type="EMIT", margin=0)
    pixels = [0.0] * len(image.pixels)
    image.pixels.foreach_get(pixels)
    uv = obj.data.uv_layers.active.uv
    found = {}
    for polygon in obj.data.polygons:
        u = sum(uv[i].vector.x for i in polygon.loop_indices) / polygon.loop_total
        v = sum(uv[i].vector.y for i in polygon.loop_indices) / polygon.loop_total
        at = (int(v * 256) * 256 + int(u * 256)) * 4
        color = tuple(round(c, 3) for c in pixels[at:at + 3])
        # Every face of a slot must agree; keep the worst one visible.
        if slots[polygon.index] not in found or polygon.index % 2:
            found[slots[polygon.index]] = color
    tree.links.new(shader, output.inputs["Surface"])
    tree.nodes.remove(emit)
    tree.nodes.remove(target)
    bpy.data.images.remove(image)
    return found


def check_slot_conversion_and_effects(ams, common):
    """Convert slot materials to one masked stack and edit layer effects."""
    apl = sys.modules["atlas_painter_layers"]
    obj = cube("SlotConversion", 40)
    select(obj)
    sources = []
    for name, color in (
            ("slot_red", (0.8, 0.05, 0.03, 1.0)),
            ("slot_blue", (0.02, 0.08, 0.85, 1.0)),
            ("slot_green", (0.02, 0.75, 0.12, 1.0))):
        material = bpy.data.materials.new(name)
        material.diffuse_color = color
        material.use_nodes = True
        bsdf = material.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Metallic"].default_value = {"slot_red": 0.0, "slot_blue": 1.0, "slot_green": 0.25}[name]
        bsdf.inputs["Roughness"].default_value = {"slot_red": 0.9, "slot_blue": 0.2, "slot_green": 0.6}[name]
        obj.data.materials.append(material)
        sources.append(material)
    source_indices = []
    for index, polygon in enumerate(obj.data.polygons):
        polygon.material_index = index % len(sources)
        source_indices.append(polygon.material_index)

    original_mesh = obj.data
    peer = bpy.data.objects.new("SlotConversionSharedPeer", original_mesh)
    bpy.context.scene.collection.objects.link(peer)
    select(obj)
    widgets = apl.build(bpy.context, 420, 500, 1.0)
    check(any(w.action == ("tool", "CONVERT") for w in widgets),
          "empty layer stack guides multi-slot conversion")
    check(apl.opens_popup(("tool", "CONVERT")), "slot conversion opens on release")
    check(bpy.ops.ams.convert_material_slots() == {"FINISHED"}, "slot conversion operator")
    check(obj.data is not original_mesh and peer.data is original_mesh,
          "shared mesh is copied so peer keeps its data")
    check(len(obj.material_slots) == 1 and obj.active_material == obj.material_slots[0].material,
          "converted object has one layered material slot")
    check(all(p.material_index == 0 for p in obj.data.polygons),
          "all faces use the new layered material")
    mix = obj.active_material
    check(mix not in sources and mix.get("ams_material_slot_conversion_v1"),
          "conversion creates a marked material and keeps the originals")
    check(all(peer.data.materials[index] == material for index, material in enumerate(sources)),
          "peer still references every original source material")
    yp = ams.yp_node_of(mix).node_tree.yp
    check(len(yp.layers) == 3, f"one layer per source material ({[l.name for l in yp.layers]})")
    for source in sources[1:]:
        layer = next((item for item in yp.layers if item.name == source.name), None)
        check(layer is not None, f"{source.name} becomes a layer")
        check([m.type for m in layer.masks] == ["IMAGE"] and not layer.masks[0].active_edit,
              f"{source.name} has one paintable area mask")

    def baked(channel):
        """What the material renders at the middle of each face, per original slot."""
        return bake_faces(ams, obj, mix, channel, source_indices)

    def close(found, expected):
        return all(abs(a - b) < 0.02 for slot, color in expected.items()
                   for a, b in zip(found[slot], color))

    red, blue_color, green = (0.8, 0.05, 0.03), (0.02, 0.08, 0.85), (0.02, 0.75, 0.12)
    check(close(baked("Color"), {0: red, 1: blue_color, 2: green}), "every slot keeps its color on its faces")
    check(close(baked("Metallic"), {0: (0.0,) * 3, 1: (1.0,) * 3, 2: (0.25,) * 3}),
          f"every slot keeps its metallic ({baked('Metallic')})")
    check(close(baked("Roughness"), {0: (0.9,) * 3, 1: (0.2,) * 3, 2: (0.6,) * 3}),
          f"every slot keeps its roughness ({baked('Roughness')})")

    def top_index():
        return next(i for i, item in enumerate(yp.layers) if item.name == "slot_blue")

    def blue():
        return yp.layers[top_index()]

    yp.active_layer_index = top_index()
    yp.active_channel_index = 0
    mixed = tuple((a + b) / 2 for a, b in zip(red, blue_color))
    ams.set_value(blue().channels[0], "intensity_value", 0.5)
    check(close(baked("Color"), {0: red, 1: mixed}), "channel opacity shows the layer below")
    ams.set_value(blue().channels[0], "intensity_value", 1.0)
    ams.set_value(blue(), "intensity_value", 0.5)
    check(close(baked("Color"), {0: red, 1: mixed}), "whole layer opacity shows the layer below")
    widget = next(w for w in apl.build(bpy.context, 420, 900, 1.0)
                  if w.action == ("opacity", top_index()))
    check(widget.data["text"] == "50", "the stack shows the layer opacity")
    ams.set_value(blue(), "intensity_value", 1.0)

    # The upper layer can be painted over the layer below.
    bpy.ops.ams.paint(layer_index=top_index(), mask_index=0)
    check(obj.mode == "TEXTURE_PAINT", "the area mask can be painted")
    bpy.ops.ams.fill(value=1.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    check(close(baked("Color"), {0: blue_color, 1: blue_color}), "painting the mask covers the layers below")
    bpy.ops.ed.undo_push(message="filled")
    mask = common.get_mask_source(blue().masks[0]).image
    mask.pixels.foreach_set([0.0, 0.0, 0.0, 1.0] * (mask.size[0] * mask.size[1]))
    ams.fill_faces(obj.data, mask, blue().masks[0].uv_name, (1.0,) * 4,
                   {i for i, slot in enumerate(source_indices) if slot == 1})

    check(bpy.ops.ams.add_layer_effect(kind="INVERT") == {"FINISHED"}, "add an invert effect")
    inverted = baked("Color")
    check(close(inverted, {0: red}) and not close(inverted, {1: blue_color}),
          f"the effect changes only that layer in the render ({inverted})")
    check(bpy.ops.ams.remove_layer_effect(index=0) == {"FINISHED"}
          and close(baked("Color"), {1: blue_color}), "removing the effect restores the color")

    check(bpy.ops.ams.add_layer_effect(kind="HUE_SATURATION") == {"FINISHED"},
          "add hue and saturation effect")
    channel = blue().channels[0]
    check(len(channel.modifiers) == 1 and channel.modifiers[0].type == "HUE_SATURATION",
          "effect is stored on the selected layer")
    hue = channel.modifiers[0]
    tree = ams._uc("subtree").get_mod_tree(hue)
    node = tree.nodes.get(hue.huesat)
    if node is not None:
        node.inputs[1].default_value = 0.65
        check(abs(node.inputs[1].default_value - 0.65) < 1e-5,
              "hue and saturation effect can be edited")
    else:
        hue.huesat_saturation_val = 0.65
        check(abs(hue.huesat_saturation_val - 0.65) < 1e-5,
              "hue and saturation effect can be edited")

    check(bpy.ops.ams.add_layer_effect(kind="BRIGHT_CONTRAST") == {"FINISHED"},
          "add brightness and contrast effect")
    bright = blue().channels[0].modifiers[0]
    check(bright.type == "BRIGHT_CONTRAST", "brightness and contrast effect is ordered on the layer")
    bright_tree = ams._uc("subtree").get_mod_tree(bright)
    bright_node = bright_tree.nodes.get(bright.brightcon)
    if bright_node is not None:
        bright_node.inputs[1].default_value = 0.2
        bright_node.inputs[2].default_value = 0.4
        check(abs(bright_node.inputs[1].default_value - 0.2) < 1e-5,
              "brightness control is editable")
    else:
        bright.brightness_value = 0.2
        bright.contrast_value = 0.4
        check(abs(bright.brightness_value - 0.2) < 1e-5,
              "brightness control is editable")
    check(bpy.ops.ams.remove_layer_effect(index=0) == {"FINISHED"},
          "remove selected layer effect")
    check([m.type for m in blue().channels[0].modifiers] == ["HUE_SATURATION"],
          "removing one effect preserves the others")
    check(bpy.ops.ams.remove_layer_effect(index=0) == {"FINISHED"}
          and len(blue().channels[0].modifiers) == 0,
          "remove the remaining effect")

    # Back to the original slots.
    check(bpy.ops.ams.restore_material_slots() == {"FINISHED"}, "restore the original slots")
    check([slot.material for slot in obj.material_slots] == sources, "original materials are back")
    check([p.material_index for p in obj.data.polygons] == source_indices, "face assignments are back")

    # Edit mode (like the user's scene) and UVs that overlap between slots.
    stacked = cube("SlotOverlap", 48)
    for material in sources:
        stacked.data.materials.append(material)
    for index, polygon in enumerate(stacked.data.polygons):
        polygon.material_index = index % len(sources)
    uv = stacked.data.uv_layers.active
    square = ((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))
    for index, loop in enumerate(uv.uv):
        loop.vector = square[index % 4]  # every face lies on the same UV square
    before_uv = [tuple(loop.vector) for loop in uv.uv]
    main_uv = uv.name
    select(stacked)
    bpy.ops.object.mode_set(mode="EDIT")
    check(bpy.ops.ams.convert_material_slots() == {"FINISHED"} and stacked.mode == "OBJECT",
          "conversion works from edit mode")
    check([tuple(loop.vector) for loop in stacked.data.uv_layers[main_uv].uv] == before_uv,
          "the original UVs are not moved")
    stack_yp = ams.yp_node_of(stacked.active_material).node_tree.yp
    check({m.uv_name for l in stack_yp.layers for m in l.masks} == {ams.MASK_UV},
          "overlapping UVs get their own mask UV")
    stacked_slots = [index % len(sources) for index in range(len(stacked.data.polygons))]
    stacked.data.uv_layers.active = stacked.data.uv_layers[ams.MASK_UV]
    found = bake_faces(ams, stacked, stacked.active_material, "Color", stacked_slots)
    check(close(found, {0: red, 1: blue_color, 2: green}), f"colors stay apart on the mask UV ({found})")
    bpy.data.objects.remove(stacked, do_unlink=True)

    invalid = cube("SlotConversionMissingMaterial", 44)
    valid = bpy.data.materials.new("slot_valid")
    invalid.data.materials.append(valid)
    invalid.data.materials.append(None)
    for index, polygon in enumerate(invalid.data.polygons):
        polygon.material_index = index % 2
    select(invalid)
    before = [slot.material for slot in invalid.material_slots]
    try:
        bpy.ops.ams.convert_material_slots()
    except RuntimeError as exc:
        check("슬롯이 비어 있습니다" in str(exc),
              "conversion rejects a used empty material slot")
    else:
        raise AssertionError("conversion should reject a used empty slot")
    check([slot.material for slot in invalid.material_slots] == before,
          "rejected conversion leaves material slots untouched")
    bpy.data.objects.remove(peer, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.objects.remove(invalid, do_unlink=True)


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
    bpy.ops.object.mode_set(mode="OBJECT")
    check_painter_layers(ams, common)
    bpy.ops.object.mode_set(mode="OBJECT")
    check_slot_conversion_and_effects(ams, common)
    ams.unregister()
    check(not hasattr(bpy.types, "AMS_MT_layer"), "layer stack unregisters with the studio")
    check(not hasattr(bpy.types, "AMS_OT_convert_material_slots"),
          "slot conversion operator unregisters with the studio")
    print("MATERIAL_STUDIO_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
