"""Generate the consumer-neutral UE Asset Atlas showroom level in the enabled plugin."""
import os
import unreal

MAP_PATH = "/BlackLionAssetArchive/Maps/L_BlackLion_AssetArchive"
SHOWROOM_CLASS_PATH = "/Script/BlackLionAssetArchive.ArchiveShowroomActor"


def spawn(actor_class, location, rotation, label):
    actor = unreal.EditorLevelLibrary.spawn_actor_from_class(actor_class, location, rotation)
    if actor is None:
        raise RuntimeError("Could not create showroom actor: " + label)
    actor.set_actor_label(label)
    return actor


if unreal.EditorAssetLibrary.does_asset_exist(MAP_PATH):
    if os.environ.get("UE_ASSET_ATLAS_SHOWROOM_REPLACE") != "1":
        raise RuntimeError("Refusing to overwrite an existing showroom map without the explicit replace flag: " + MAP_PATH)
    legacy_path = MAP_PATH + "_LegacyMyProject4"
    if unreal.EditorAssetLibrary.does_asset_exist(legacy_path):
        raise RuntimeError("Legacy source map already exists: " + legacy_path)
    if not unreal.EditorAssetLibrary.rename_asset(MAP_PATH, legacy_path):
        raise RuntimeError("Could not preserve and relocate the legacy source map: " + MAP_PATH)
if not unreal.EditorLevelLibrary.new_level(MAP_PATH):
    raise RuntimeError("Could not create showroom map: " + MAP_PATH)

showroom_class = unreal.load_class(None, SHOWROOM_CLASS_PATH)
if showroom_class is None:
    raise RuntimeError("The BlackLionAssetArchive plugin actor class is unavailable.")
showroom = spawn(
    showroom_class,
    unreal.Vector(0.0, 0.0, 0.0),
    unreal.Rotator(0.0, 0.0, 0.0),
    "BL_AssetArchive_Showroom",
)

player_start = spawn(
    unreal.PlayerStart.static_class(),
    unreal.Vector(560.0, 0.0, 100.0),
    unreal.Rotator(0.0, 180.0, 0.0),
    "BL_AssetArchive_PlayerStart",
)

light = spawn(
    unreal.DirectionalLight.static_class(),
    unreal.Vector(0.0, 0.0, 600.0),
    unreal.Rotator(-45.0, -35.0, 0.0),
    "BL_AssetArchive_KeyLight",
)
light_component = light.get_component_by_class(unreal.DirectionalLightComponent)
light_component.set_intensity(8.0)

floor = spawn(
    unreal.StaticMeshActor.static_class(),
    unreal.Vector(0.0, 0.0, 0.0),
    unreal.Rotator(0.0, 0.0, 0.0),
    "BL_AssetArchive_Floor",
)
floor_mesh = unreal.load_asset("/Engine/BasicShapes/Plane")
if floor_mesh is None:
    raise RuntimeError("Unreal Engine BasicShapes/Plane is unavailable.")
floor.static_mesh_component.set_static_mesh(floor_mesh)
floor.set_actor_scale3d(unreal.Vector(20.0, 20.0, 1.0))

if not unreal.EditorLevelLibrary.save_current_level():
    raise RuntimeError("Could not save the Asset Atlas showroom map.")

actors = unreal.EditorLevelLibrary.get_all_level_actors()
if not any(actor.get_class().get_name() == "ArchiveShowroomActor" for actor in actors):
    raise RuntimeError("Saved showroom is missing AArchiveShowroomActor.")
print("ASSET_ATLAS_SHOWROOM_MAP_CREATED path=" + MAP_PATH + " actor_count=" + str(len(actors)))
