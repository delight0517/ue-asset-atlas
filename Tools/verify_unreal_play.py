"""Simulate the level made by verify_unreal_export.py and check gravity and collision.

blender --background --factory-startup --python Tools/verify_unreal_play.py -- <UnrealProjectName>
Run right after verify_unreal_export.py, with the same editor still open.
"""

import importlib.util
import json
import re
import sys
import time
from pathlib import Path

ENGINE = Path(r"C:\Program Files\Epic Games\UE_5.8")
CLIENT = ENGINE / "Engine/Plugins/Experimental/PythonScriptPlugin/Content/Python/remote_execution.py"
LABELS = ("Fixed Wall", "Floating.001", "\ub099\ud558", "Floor")

SAMPLE = r'''
import json
import unreal
world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()
levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
print("ATLAS_STATE: playing=%s world=%s" % (levels.is_in_play_in_editor(), world))
found = {}
if world:
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
        if any(str(tag).startswith("AtlasExport:") for tag in actor.tags):
            here = actor.static_mesh_component.get_world_location()
            found[actor.get_actor_label()] = [here.x, here.y, here.z]
print("ATLAS_PLAY:" + json.dumps(found, ensure_ascii=True))
'''

LEVEL = "import unreal\nunreal.get_editor_subsystem(unreal.LevelEditorSubsystem)."


def main(project: str) -> None:
    spec = importlib.util.spec_from_file_location("atlas_remote_execution", CLIENT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    remote = module.RemoteExecution()
    remote.start()
    try:
        time.sleep(3)
        nodes = [n for n in remote.remote_nodes if n.get("project_name") == project]
        assert len(nodes) == 1, f"editor for {project} not found: {remote.remote_nodes}"
        remote.open_command_connection(nodes[0]["node_id"])

        def run(code: str) -> str:
            result = remote.run_command(code, unattended=True, exec_mode="ExecuteFile", raise_on_failure=False)
            text = "\n".join(str(r.get("output", "")) for r in result.get("output") or [])
            assert result.get("success"), f"{result.get('result')}\n{text}"
            return text

        def sample() -> dict:
            return json.loads(re.search(r"ATLAS_PLAY:(\{.*\})", run(SAMPLE)).group(1))

        run(LEVEL + "editor_play_simulate()")
        try:
            for _ in range(60):
                time.sleep(1)
                first = sample()
                if first:
                    break
            assert sorted(first) == sorted(LABELS), f"{first}\n{run(SAMPLE)}"
            time.sleep(8)
            last = sample()
        finally:
            run(LEVEL + "editor_request_end_play()")
    finally:
        remote.stop()

    print("first:", json.dumps(first))
    print("last: ", json.dumps(last))
    moved = {name: max(abs(a - b) for a, b in zip(last[name], start)) for name, start in
             (("Fixed Wall", (200, -300, 100)), ("Floating.001", (-300, 0, 200)), ("Floor", (0, 400, -50)))}
    assert all(distance < 2 for distance in moved.values()), f"something without gravity moved: {moved}"
    # Dropped from z=500, the 1 m cube must come to rest on the floor's collision box (top z=0).
    assert 40 < last["\ub099\ud558"][2] < 60, f"gravity cube did not land on the floor: {last}"
    print("VERIFY_UNREAL_PLAY: PASSED")


main(sys.argv[sys.argv.index("--") + 1])
