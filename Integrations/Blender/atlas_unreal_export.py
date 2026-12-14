"""Send selected Blender objects, their collision boxes and physics setup to Unreal."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import time
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

bl_info = {
    "name": "Atlas Unreal Export (Collision & Physics)",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Seam & Painter > Unreal Export",
    "description": "Exports selected objects with linked UCX collision boxes into the running Unreal Editor",
    "category": "Import-Export",
}

COLLIDER_PROP = "atlas_collider"
BODY_ITEMS = (
    ("STATIC", "Fixed (Static)", "Never moves; static mobility"),
    ("PHYSICS", "Physics + Gravity", "Simulates physics and falls"),
    ("NO_GRAVITY", "Physics, No Gravity", "Simulates physics but ignores gravity"),
)


def is_collider(obj) -> bool:
    return obj.type == "MESH" and (bool(obj.get(COLLIDER_PROP)) or obj.name.startswith("UCX_"))


def colliders_of(obj) -> list:
    """Linked (child) colliders, plus unparented legacy UCX_<name> objects."""
    found = [c for c in obj.children if is_collider(c)]
    legacy = re.compile(rf"^UCX_{re.escape(obj.name)}(_\d+|\.\d+)?$")
    found += [o for o in bpy.data.objects if o.parent is None and o.type == "MESH" and legacy.match(o.name)]
    return found


def safe_name(name: str) -> str:
    """Unreal-safe asset name; a hash keeps e.g. two Korean names from colliding."""
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_") or "Object"
    if safe != name:
        safe += "_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:6]
    return safe


def link_collider(context, collider, target) -> None:
    context.view_layer.update()
    world = collider.matrix_world.copy()
    collider.parent = target
    collider.matrix_parent_inverse = Matrix.Identity(4)
    collider.matrix_basis = target.matrix_world.inverted() @ world
    collider[COLLIDER_PROP] = True
    taken = {c.name for c in target.children if c is not collider}
    index = 1
    while f"UCX_{target.name}_{index:02d}" in taken:
        index += 1
    collider.name = f"UCX_{target.name}_{index:02d}"
    collider.display_type = "WIRE"
    collider.hide_render = True


def make_box(context, target):
    """Box fitted to the target's local bounds (modifiers included), linked to it."""
    evaluated = target.evaluated_get(context.evaluated_depsgraph_get())
    corners = [Vector(c) for c in evaluated.bound_box]
    low = Vector(min(c[i] for c in corners) for i in range(3))
    high = Vector(max(c[i] for c in corners) for i in range(3))
    for i in range(3):  # a flat plane still needs a solid box
        if high[i] - low[i] < 0.01:
            mid = (high[i] + low[i]) / 2
            low[i], high[i] = mid - 0.005, mid + 0.005
    verts = [(x, y, z) for x in (low.x, high.x) for y in (low.y, high.y) for z in (low.z, high.z)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new(f"UCX_{target.name}")
    mesh.from_pydata(verts, [], faces)
    box = bpy.data.objects.new(f"UCX_{target.name}", mesh)
    for collection in target.users_collection:
        collection.objects.link(box)
    context.view_layer.update()
    box.matrix_world = target.matrix_world
    link_collider(context, box, target)
    return box


# Blender socket -> manifest channel. Unreal builds its material from these.
CHANNELS = (("basecolor", "Base Color"), ("metallic", "Metallic"), ("roughness", "Roughness"), ("normal", "Normal"))


def _principled(material):
    """The Principled BSDF that feeds the active material output, or None."""
    if material is None or material.node_tree is None:
        return None
    output = material.node_tree.get_output_node("ALL") or material.node_tree.get_output_node("CYCLES")
    stack = [output] if output else []
    seen = set()
    while stack:
        node = stack.pop(0)
        if node.type == "BSDF_PRINCIPLED":
            return node
        if node.name in seen:
            continue
        seen.add(node.name)
        stack += [link.from_node for socket in node.inputs for link in socket.links]
    return None


def _image_source(socket, channel: str):
    """(image, "RGB"|"R"|"G"|"B", directx) when a plain image texture feeds the socket, else None."""
    directx = through_normal_map = False
    picked = ""
    link = socket.links[0]
    node, out = link.from_node, link.from_socket
    while True:
        if node.type == "REROUTE" and node.inputs[0].is_linked:
            link = node.inputs[0].links[0]
        elif channel == "normal" and node.type == "NORMAL_MAP" and node.inputs["Color"].is_linked:
            strength = node.inputs["Strength"]
            if node.space != "TANGENT" or strength.is_linked or abs(strength.default_value - 1.0) > 1e-3:
                return None
            through_normal_map = True
            directx = getattr(node, "convention", "OPENGL") == "DIRECTX"
            link = node.inputs["Color"].links[0]
        elif node.type == "SEPARATE_COLOR" and node.mode == "RGB" and node.inputs[0].is_linked and not picked:
            picked = {"Red": "R", "Green": "G", "Blue": "B"}[out.name]
            link = node.inputs[0].links[0]
        else:
            break
        node, out = link.from_node, link.from_socket
    if node.type != "TEX_IMAGE" or out.name != "Color" or node.image is None:
        return None
    vector = node.inputs["Vector"]
    plain_uv = not vector.is_linked or (
        vector.links[0].from_node.type == "UVMAP"
        or (vector.links[0].from_node.type == "TEX_COORD" and vector.links[0].from_socket.name == "UV")
    )
    # A Mapping node (tiling), an odd projection or UDIM tiles would be lost, so those get baked.
    if not plain_uv or node.projection != "FLAT" or node.image.source == "TILED":
        return None
    if channel == "normal" and not through_normal_map:
        return None
    return node.image, picked or ("RGB" if channel in ("basecolor", "normal") else "R"), directx


def _save_png(image, path: Path) -> str:
    """Write the image's current pixels (also packed, generated or unsaved paint) to a PNG."""
    import numpy as np

    width, height = image.size
    if not width or not height:
        raise RuntimeError(f"Texture '{image.name}' has no pixels (missing file?)")
    pixels = np.empty(width * height * image.channels, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(-1, image.channels)
    rgba = np.ones((width * height, 4), dtype=np.float32)
    rgba[:, : min(image.channels, 4)] = pixels[:, :4]
    if image.channels == 1:
        rgba[:, 1:3] = pixels
    data = image.colorspace_settings.name == "Non-Color"
    if image.is_float and not data:  # float colour is linear, the PNG is sRGB
        rgb = rgba[:, :3]
        rgba[:, :3] = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.maximum(rgb, 0) ** (1 / 2.4) - 0.055)
    copy = bpy.data.images.new("__atlas_png", width, height, alpha=True)
    try:
        if data:
            copy.colorspace_settings.name = "Non-Color"
        copy.pixels.foreach_set(rgba.ravel())
        copy.filepath_raw = path.as_posix()
        copy.file_format = "PNG"
        copy.save()
    finally:
        bpy.data.images.remove(copy)
    return path.resolve().as_posix()


def _bake_channel(context, obj, wanted: dict, channel: str, socket_name: str, size: int, textures: Path) -> dict:
    """Bake one channel of obj into an image per material. wanted: slot index -> file stem."""
    copy = obj.copy()
    context.scene.collection.objects.link(copy)
    materials, images, result = [], {}, {}
    engine = context.scene.render.engine
    samples = None
    selected, active = list(context.selected_objects), context.view_layer.objects.active
    try:
        for index, slot in enumerate(copy.material_slots):
            source = slot.material
            material = source.copy() if source else bpy.data.materials.new("__atlas_bake")
            material.use_nodes = True
            materials.append(material)
            slot.link = "OBJECT"
            slot.material = material
            tree = material.node_tree
            image = bpy.data.images.new("__atlas_bake", size, size, alpha=True)
            if channel != "basecolor":
                image.colorspace_settings.name = "Non-Color"
            images[index] = image
            target = tree.nodes.new("ShaderNodeTexImage")
            target.image = image
            for node in tree.nodes:
                node.select = False
            target.select = True
            tree.nodes.active = target
            shader = _principled(material)
            if channel != "normal" and index in wanted and shader is not None:
                socket = shader.inputs[socket_name]
                emission = tree.nodes.new("ShaderNodeEmission")
                if socket.is_linked:
                    tree.links.new(socket.links[0].from_socket, emission.inputs["Color"])
                output = tree.get_output_node("ALL") or tree.get_output_node("CYCLES")
                tree.links.new(emission.outputs[0], output.inputs["Surface"])
        context.scene.render.engine = "CYCLES"
        samples = context.scene.cycles.samples
        context.scene.cycles.samples = 1
        bpy.ops.object.select_all(action="DESELECT")
        copy.hide_viewport = copy.hide_render = copy.hide_select = False
        copy.hide_set(False)
        copy.select_set(True)
        context.view_layer.objects.active = copy
        kind = "NORMAL" if channel == "normal" else "EMIT"
        bpy.ops.object.bake(type=kind, margin=8, use_clear=True, target="IMAGE_TEXTURES")
        for index, stem in wanted.items():
            result[index] = _save_png(images[index], textures / f"{stem}_{channel}.png")
    finally:
        if samples is not None:
            context.scene.cycles.samples = samples
        context.scene.render.engine = engine
        bpy.data.objects.remove(copy, do_unlink=True)
        for material in materials:
            bpy.data.materials.remove(material)
        for image in images.values():
            bpy.data.images.remove(image)
        bpy.ops.object.select_all(action="DESELECT")
        for other in selected:
            other.select_set(True)
        context.view_layer.objects.active = active
    return result


def collect_materials(context, obj, out_dir: Path, warnings: list, bake_size: int) -> dict:
    """slot index -> material description; textures are written under out_dir/textures."""
    textures = out_dir / "textures"
    textures.mkdir(parents=True, exist_ok=True)
    result, to_bake = {}, {}
    for index, slot in enumerate(obj.material_slots):
        material = slot.material
        if material is None:
            continue
        shader = _principled(material)
        name = safe_name(material.name)
        entry = {"slot": f"AtlasSlot_{name}", "asset": f"M_{name}", "channels": {}}
        result[index] = entry
        if shader is None:
            warnings.append(f"{material.name}: no Principled BSDF, sent as a flat colour")
            entry["channels"]["basecolor"] = {"value": list(material.diffuse_color)[:3]}
            continue
        for channel, socket_name in CHANNELS:
            socket = shader.inputs[socket_name]
            if not socket.is_linked:
                if channel == "basecolor":
                    entry["channels"][channel] = {"value": list(socket.default_value)[:3]}
                elif channel != "normal":
                    entry["channels"][channel] = {"value": float(socket.default_value)}
                continue
            found = _image_source(socket, channel)
            if found:
                image, component, directx = found
                entry["channels"][channel] = {
                    "texture": _save_png(image, textures / f"{name}_{channel}.png"),
                    "component": component,
                    "flip_green": channel == "normal" and not directx,
                }
            else:
                to_bake.setdefault((channel, socket_name), []).append(index)
    if to_bake and not obj.data.uv_layers:
        warnings.append(f"{obj.name}: no UV map, so its node-made textures were not sent")
        return result
    for indices in to_bake.values():
        # A bake follows this object's UVs, so it gets a material of its own.
        for index in indices:
            if not result[index].get("baked"):
                result[index]["baked"] = True
                result[index]["asset"] += "_" + safe_name(obj.name)
    for (channel, socket_name), indices in to_bake.items():
        stems = {index: result[index]["asset"][2:] for index in indices}
        paths = _bake_channel(context, obj, stems, channel, socket_name, bake_size, textures)
        for index, path in paths.items():
            result[index]["channels"][channel] = {
                "texture": path,
                "component": "RGB" if channel in ("basecolor", "normal") else "R",
                "flip_green": channel == "normal",
            }
    return result


def _fbx_copy(context, obj, name: str, matrix):
    copy = obj.copy()
    copy.parent = None
    copy.constraints.clear()
    copy.animation_data_clear()
    context.scene.collection.objects.link(copy)
    copy.matrix_world = matrix
    copy.hide_viewport = False
    copy.hide_set(False)
    copy.hide_select = False
    copy.name = name
    return copy


def _assign_slots(copy, materials: dict) -> list:
    """Give the export copy stand-in materials whose names Unreal keeps as slot names."""
    stand_ins = []
    for index, slot in enumerate(copy.material_slots):
        entry = materials.get(index)
        if entry is None:
            continue
        stand_in = bpy.data.materials.get(entry["slot"])
        if stand_in is None:
            stand_in = bpy.data.materials.new(entry["slot"])
            stand_ins.append(stand_in)
        slot.link = "OBJECT"
        slot.material = stand_in
    return stand_ins


def export_objects(context, objects: list, out_dir: Path, warnings: list | None = None,
                   bake_size: int = 1024) -> list[dict]:
    """One FBX per object with its pivot at the origin; the placement goes in the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    context.view_layer.update()
    selected, active = list(context.selected_objects), context.view_layer.objects.active
    items = []
    warnings = [] if warnings is None else warnings
    try:
        for obj in objects:
            name = safe_name(obj.name)
            materials = collect_materials(context, obj, out_dir, warnings, bake_size)
            colliders = colliders_of(obj)
            inverse = obj.matrix_world.inverted()
            plan = [(obj, name, Matrix.Identity(4))]
            plan += [(c, f"UCX_{name}_{i:02d}", inverse @ c.matrix_world) for i, c in enumerate(colliders, 1)]
            location, rotation, scale = obj.matrix_world.decompose()
            fbx = out_dir / f"{name}.fbx"
            renamed, copies, stand_ins = [], [], []
            try:
                # Unreal matches collision by node name, so free the exact names first.
                for _, wanted, _ in plan:
                    holder = bpy.data.objects.get(wanted)
                    if holder is not None:
                        renamed.append((holder, holder.name))
                        holder.name = f"__atlas_tmp_{len(renamed)}"
                for source, wanted, matrix in plan:
                    copies.append(_fbx_copy(context, source, wanted, matrix))
                stand_ins = _assign_slots(copies[0], materials)
                bpy.ops.object.select_all(action="DESELECT")
                for copy in copies:
                    copy.select_set(True)
                context.view_layer.objects.active = copies[0]
                bpy.ops.export_scene.fbx(
                    filepath=str(fbx), use_selection=True, object_types={"MESH"},
                    use_mesh_modifiers=True, mesh_smooth_type="FACE",
                    bake_anim=False,
                )
            finally:
                for copy in copies:
                    bpy.data.objects.remove(copy, do_unlink=True)
                for stand_in in stand_ins:
                    bpy.data.materials.remove(stand_in)
                for holder, original in reversed(renamed):
                    holder.name = original
            items.append({
                "name": name,
                "label": obj.name,
                "fbx": fbx.resolve().as_posix(),
                "body": obj.atlas_body_type,
                "collision_count": len(colliders),
                "location": list(location),
                "rotation_wxyz": list(rotation),
                "scale": list(scale),
                "materials": list({m["slot"]: m for m in materials.values()}.values()),
            })
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
    return items


# Runs inside the Unreal Editor. MANIFEST_PATH is defined by the sender.
UNREAL_SCRIPT = r'''
import json
import unreal

with open(MANIFEST_PATH, encoding="utf-8") as stream:
    manifest = json.load(stream)
assets = unreal.EditorAssetLibrary
tools = unreal.AssetToolsHelpers.get_asset_tools()
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
meshes = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
report = []
editing = unreal.MaterialEditingLibrary
PROPERTIES = {
    "basecolor": unreal.MaterialProperty.MP_BASE_COLOR,
    "metallic": unreal.MaterialProperty.MP_METALLIC,
    "roughness": unreal.MaterialProperty.MP_ROUGHNESS,
    "normal": unreal.MaterialProperty.MP_NORMAL,
}


def ours(path, key):
    """The existing asset at path if this exporter made it; None when there is none."""
    if not assets.does_asset_exist(path):
        return None
    old = assets.load_asset(path)
    if assets.get_metadata_tag(old, "AtlasExport") != key:
        raise RuntimeError("Refusing to replace an asset this exporter did not create: " + path)
    return old


def import_texture(data, channel, folder, name, key):
    path = folder + "/" + name
    ours(path, key)
    task = unreal.AssetImportTask()
    task.filename = data["texture"]
    task.destination_path = folder
    task.destination_name = name
    task.replace_existing = True
    task.automated = True
    task.save = False
    tools.import_asset_tasks([task])
    texture = assets.load_asset(path)
    if not isinstance(texture, unreal.Texture2D):
        raise RuntimeError("Texture import failed: " + data["texture"])
    color = channel == "basecolor"
    compression = unreal.TextureCompressionSettings.TC_DEFAULT
    if channel == "normal":
        compression = unreal.TextureCompressionSettings.TC_NORMALMAP
    elif not color:
        compression = unreal.TextureCompressionSettings.TC_MASKS
    texture.set_editor_property("srgb", color)
    texture.set_editor_property("compression_settings", compression)
    texture.set_editor_property("flip_green_channel", bool(data.get("flip_green")))
    assets.set_metadata_tag(texture, "AtlasExport", key)
    assets.save_loaded_asset(texture, False)
    return texture


def build_material(entry, folder):
    name = entry["asset"]
    path = folder + "/Materials/" + name
    key = "AtlasExport:" + manifest["source"] + "/" + name
    material = ours(path, key)
    if material is None:
        material = tools.create_asset(name, folder + "/Materials", unreal.Material, unreal.MaterialFactoryNew())
        assets.set_metadata_tag(material, "AtlasExport", key)
    else:
        editing.delete_all_material_expressions(material)
    for row, (channel, data) in enumerate(entry["channels"].items()):
        y = row * 280 - 300
        output = ""
        if "texture" in data:
            texture = import_texture(data, channel, folder + "/Textures", "T_" + name[2:] + "_" + channel, key)
            node = editing.create_material_expression(material, unreal.MaterialExpressionTextureSample, -450, y)
            node.set_editor_property("texture", texture)
            sampler = unreal.MaterialSamplerType.SAMPLERTYPE_COLOR
            if channel == "normal":
                sampler = unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL
            elif channel != "basecolor":
                sampler = unreal.MaterialSamplerType.SAMPLERTYPE_MASKS
            node.set_editor_property("sampler_type", sampler)
            output = data["component"]
        elif channel == "basecolor":
            node = editing.create_material_expression(material, unreal.MaterialExpressionConstant3Vector, -450, y)
            node.set_editor_property("constant", unreal.LinearColor(*data["value"], 1.0))
        else:
            node = editing.create_material_expression(material, unreal.MaterialExpressionConstant, -450, y)
            node.set_editor_property("r", data["value"])
        if not editing.connect_material_property(node, output, PROPERTIES[channel]):
            raise RuntimeError("Could not connect " + channel + " in " + path)
    editing.recompile_material(material)
    assets.save_loaded_asset(material, False)
    return material


def connected(material):
    result = {}
    for channel, prop in PROPERTIES.items():
        node = editing.get_material_property_input_node(material, prop)
        if node is None:
            continue
        texture = None
        if isinstance(node, unreal.MaterialExpressionTextureSample):
            texture = node.get_editor_property("texture").get_name()
        result[channel] = texture or "value"
    return result


for item in manifest["items"]:
    folder = manifest["folder"]
    asset_name = "SM_" + item["name"]
    asset_path = folder + "/" + asset_name
    key = "AtlasExport:" + manifest["source"] + "/" + item["name"]
    if assets.does_asset_exist(asset_path):
        old = assets.load_asset(asset_path)
        if assets.get_metadata_tag(old, "AtlasExport") != key:
            raise RuntimeError("Refusing to replace an asset this exporter did not create: " + asset_path)

    options = unreal.FbxImportUI()
    options.import_mesh = True
    options.import_as_skeletal = False
    options.import_materials = False
    options.import_textures = False
    options.static_mesh_import_data.combine_meshes = True
    # Off would also drop the UCX boxes (Interchange); custom collision wins over generated.
    options.static_mesh_import_data.auto_generate_collision = True
    options.static_mesh_import_data.one_convex_hull_per_ucx = True
    task = unreal.AssetImportTask()
    task.filename = item["fbx"]
    task.destination_path = folder
    task.destination_name = asset_name
    task.replace_existing = True
    task.automated = True
    task.save = False
    task.options = options
    tools.import_asset_tasks([task])
    mesh = assets.load_asset(asset_path)
    if not isinstance(mesh, unreal.StaticMesh):
        raise RuntimeError("Import did not produce a StaticMesh: " + asset_path)
    assets.set_metadata_tag(mesh, "AtlasExport", key)
    made = {}
    slots = [str(s.material_slot_name) for s in mesh.get_editor_property("static_materials")]
    for entry in item.get("materials", []):
        if entry["slot"] not in slots:
            continue  # no face uses that slot
        material = build_material(entry, folder)
        mesh.set_material(slots.index(entry["slot"]), material)
        made[entry["slot"]] = connected(material)
    if item.get("materials") and not made:
        raise RuntimeError("No material slot matched on " + asset_path + ": " + str(slots))
    assets.save_loaded_asset(mesh, False)

    # Blender is right-handed, Unreal left-handed: the FBX route mirrors Y.
    x, y, z = item["location"]
    w, qx, qy, qz = item["rotation_wxyz"]
    location = unreal.Vector(x * 100.0, -y * 100.0, z * 100.0)
    rotation = unreal.Quat(-qx, qy, -qz, w).rotator()

    for existing in actors.get_all_level_actors():
        if existing.actor_has_tag(key):
            actors.destroy_actor(existing)
    actor = actors.spawn_actor_from_object(mesh, location, rotation)
    actor.set_actor_scale3d(unreal.Vector(*item["scale"]))
    actor.set_actor_label(item["label"])
    actor.set_editor_property("tags", [key])

    component = actor.static_mesh_component
    body = item["body"]
    moving = body != "STATIC"
    component.set_mobility(unreal.ComponentMobility.MOVABLE if moving else unreal.ComponentMobility.STATIC)
    if moving:
        component.set_collision_profile_name("PhysicsActor")
    component.set_simulate_physics(moving)
    component.set_enable_gravity(body != "NO_GRAVITY")

    instance = component.get_editor_property("body_instance")
    report.append({
        "asset": asset_path,
        "actor": actor.get_actor_label(),
        "convex": meshes.get_convex_collision_count(mesh),
        "simple": meshes.get_simple_collision_count(mesh),
        "mobility": str(component.get_editor_property("mobility")),
        "simulate": instance.get_editor_property("simulate_physics"),
        "gravity": instance.get_editor_property("enable_gravity"),
        "materials": made,
    })

print("ATLAS_EXPORT_OK:" + json.dumps(report, ensure_ascii=True))
'''


def unreal_code(manifest_path: Path) -> str:
    return f"MANIFEST_PATH = {json.dumps(manifest_path.resolve().as_posix())}\n" + UNREAL_SCRIPT


def send_to_unreal(code: str, engine_dir: str, project_name: str = "", timeout: float = 4.0) -> list[dict]:
    """Run the import in one running editor through Epic's Python Remote Execution."""
    client = Path(engine_dir) / "Engine/Plugins/Experimental/PythonScriptPlugin/Content/Python/remote_execution.py"
    if not client.is_file():
        raise RuntimeError(f"Unreal remote_execution.py not found; check the engine folder: {client}")
    spec = importlib.util.spec_from_file_location("atlas_unreal_remote_execution", client)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    remote = module.RemoteExecution()
    remote.start()
    try:
        deadline = time.monotonic() + timeout
        time.sleep(1.5)  # give every open editor a chance to answer
        while not remote.remote_nodes and time.monotonic() < deadline:
            time.sleep(0.1)
        nodes = list(remote.remote_nodes)
        if project_name:
            nodes = [n for n in nodes if n.get("project_name") == project_name]
        if not nodes:
            raise RuntimeError(
                "No matching Unreal Editor found. Open the project and enable "
                "Project Settings > Python > Enable Remote Execution."
            )
        if len(nodes) > 1:
            names = ", ".join(str(n.get("project_name")) for n in nodes)
            raise RuntimeError(f"Several Unreal Editors are open ({names}). Enter the project name in the panel.")
        remote.open_command_connection(nodes[0]["node_id"])
        result = remote.run_command(code, unattended=True, exec_mode="ExecuteFile", raise_on_failure=False)
    finally:
        remote.stop()
    text = "\n".join(str(r.get("output", "")) for r in result.get("output") or [])
    match = re.search(r"ATLAS_EXPORT_OK:(\[.*\])", text)
    if not result.get("success") or not match:
        raise RuntimeError(f"Unreal import failed: {result.get('result')}\n{text}")
    return json.loads(match.group(1))


class ATLAS_OT_add_collision_box(bpy.types.Operator):
    bl_idname = "atlas.add_collision_box"
    bl_label = "Add Collision Box"
    bl_description = "Create a fitted collision box for each selected object and link it"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        targets = [o for o in context.selected_objects if o.type == "MESH" and not is_collider(o)]
        if not targets:
            self.report({"ERROR"}, "Select at least one mesh object")
            return {"CANCELLED"}
        for target in targets:
            make_box(context, target)
        self.report({"INFO"}, f"Added {len(targets)} collision box(es)")
        return {"FINISHED"}


class ATLAS_OT_link_collision(bpy.types.Operator):
    bl_idname = "atlas.link_collision"
    bl_label = "Link Collision to Active"
    bl_description = "Select collision box(es), then the object last (active), and link them"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        target = context.active_object
        boxes = [o for o in context.selected_objects if o is not target and o.type == "MESH"]
        if target is None or target.type != "MESH" or is_collider(target) or not boxes:
            self.report({"ERROR"}, "Select the box(es) first, then Shift-click the object so it is active")
            return {"CANCELLED"}
        for box in boxes:
            link_collider(context, box, target)
        self.report({"INFO"}, f"Linked {len(boxes)} box(es) to {target.name}")
        return {"FINISHED"}


class ATLAS_OT_set_body_type(bpy.types.Operator):
    bl_idname = "atlas.set_body_type"
    bl_label = "Set Physics for Selected"
    bl_options = {"REGISTER", "UNDO"}

    body: bpy.props.EnumProperty(items=BODY_ITEMS)

    def execute(self, context):
        for obj in context.selected_objects:
            if obj.type == "MESH" and not is_collider(obj):
                obj.atlas_body_type = self.body
        return {"FINISHED"}


class ATLAS_OT_export_unreal(bpy.types.Operator):
    bl_idname = "atlas.export_unreal"
    bl_label = "Export Selected to Unreal"

    def execute(self, context):
        scene = context.scene
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        # A selected collision box stands for the object it is linked to.
        targets = []
        for obj in context.selected_objects:
            owner = obj.parent if is_collider(obj) else obj
            if owner is not None and owner.type == "MESH" and owner not in targets:
                targets.append(owner)
        if not targets:
            self.report({"ERROR"}, "Select at least one mesh object")
            return {"CANCELLED"}
        source = safe_name(Path(bpy.data.filepath).stem or "Unsaved")
        folder = scene.atlas_ue_folder.rstrip("/")
        if not folder.startswith("/Game/") or ".." in folder:
            self.report({"ERROR"}, "Unreal folder must start with /Game/")
            return {"CANCELLED"}
        out_dir = Path.home() / "Documents" / "BlenderGameExports" / "AtlasUnreal" / source
        warnings = []
        try:
            items = export_objects(context, targets, out_dir, warnings, int(scene.atlas_ue_bake_size))
        except Exception as exc:
            print(exc)
            self.report({"ERROR"}, f"Export failed: {str(exc)[:300]}")
            return {"CANCELLED"}
        manifest = out_dir / "atlas_export.json"
        manifest.write_text(
            json.dumps({"source": source, "folder": f"{folder}/{source}", "items": items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            report = send_to_unreal(unreal_code(manifest), scene.atlas_ue_engine, scene.atlas_ue_project.strip())
        except Exception as exc:
            print(exc)
            self.report({"ERROR"}, f"FBX saved in {out_dir}, but Unreal was not updated: {str(exc)[:300]}")
            return {"CANCELLED"}
        print("ATLAS_UNREAL_REPORT:" + json.dumps(report))
        for warning in warnings:
            self.report({"WARNING"}, warning)
        self.report({"INFO"}, f"Sent {len(report)} object(s) to Unreal")
        return {"FINISHED"}


class VIEW3D_PT_atlas_unreal_export(bpy.types.Panel):
    bl_label = "Unreal Export"
    bl_idname = "VIEW3D_PT_atlas_unreal_export"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Seam & Painter"

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.label(text="Collision")
        col.operator("atlas.add_collision_box", icon="MESH_CUBE")
        col.operator("atlas.link_collision", icon="LINKED")

        obj = context.active_object
        col = layout.column(align=True)
        col.label(text="Physics (all selected)")
        current = obj.atlas_body_type if obj and obj.type == "MESH" else None
        for key, label, _ in BODY_ITEMS:
            col.operator("atlas.set_body_type", text=label, depress=key == current).body = key
        if obj and obj.type == "MESH" and not is_collider(obj):
            col.label(text=f"{obj.name}: {len(colliders_of(obj))} collision box(es)")

        col = layout.column(align=True)
        col.prop(context.scene, "atlas_ue_folder")
        col.prop(context.scene, "atlas_ue_bake_size")
        col.prop(context.scene, "atlas_ue_project")
        col.prop(context.scene, "atlas_ue_engine")
        layout.operator("atlas.export_unreal", icon="EXPORT")


CLASSES = (
    ATLAS_OT_add_collision_box,
    ATLAS_OT_link_collision,
    ATLAS_OT_set_body_type,
    ATLAS_OT_export_unreal,
    VIEW3D_PT_atlas_unreal_export,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.atlas_body_type = bpy.props.EnumProperty(name="Unreal Physics", items=BODY_ITEMS)
    bpy.types.Scene.atlas_ue_folder = bpy.props.StringProperty(name="Folder", default="/Game/AtlasExport")
    bpy.types.Scene.atlas_ue_bake_size = bpy.props.EnumProperty(
        name="Bake Size", default="1024", description="Used when a texture is made by nodes, not a single image",
        items=[(v, v, "") for v in ("512", "1024", "2048", "4096")],
    )
    bpy.types.Scene.atlas_ue_project = bpy.props.StringProperty(
        name="Project", description="Only needed when several Unreal Editors are open"
    )
    bpy.types.Scene.atlas_ue_engine = bpy.props.StringProperty(
        name="Engine", subtype="DIR_PATH", default=r"C:\Program Files\Epic Games\UE_5.8"
    )


def unregister():
    for owner, name in (
        (bpy.types.Object, "atlas_body_type"),
        (bpy.types.Scene, "atlas_ue_folder"),
        (bpy.types.Scene, "atlas_ue_bake_size"),
        (bpy.types.Scene, "atlas_ue_project"),
        (bpy.types.Scene, "atlas_ue_engine"),
    ):
        delattr(owner, name)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
