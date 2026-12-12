# Mixamo → Player Motion Pipeline

## Project card

- **Project:** `ue-asset-atlas`, Unreal Editor plugin and Blender/Roblox bridge.
- **Canonical source:** `C:\Users\delig\Desktop\app dev\ue-asset-atlas`; Unreal target is the installed UE 5.8 toolchain.
- **Goal:** one reviewable path from a Blender/Mixamo character's named animation actions to player-ready Unreal or Roblox action clips.
- **Owned feature files:** `Tools/game_engine_mcp/`, `Integrations/Blender/blender_game_mcp_bridge.py`, `Source/BlackLionAssetArchiveCore/*AtlasMotionPlayerComponent*`, this guide, and its example/test files.
- **Acceptance:** exact action mapping; immutable hashed bundle; no existing-asset replacement; visible error when a target rig/Editor cannot be verified; player connection example for both engines.
- **Out of scope:** downloading Mixamo assets, publishing Roblox animations, editing a consumer game project, choosing the player's ability rules, or changing production maps.

## Ask an AI agent to prepare it

With the Atlas Game Engine MCP tools connected and the Mixamo character/actions open in Blender, ask:

> Inspect the selected character's armature and animation actions. Show me the exact action names and conservative gameplay-slot suggestions first. Propose an explicit map for idle, walk, run, jump, attack, block, push, and heal; leave ambiguous actions unmapped. After I approve the map, export a new Unreal or Roblox motion bundle without overwriting older exports, then tell me the precise next Studio step and every clip that failed validation.

The agent calls `mixamo_list_player_actions`, presents the mapping for review, then calls `mixamo_export_player_bundle` with the approved JSON map. Unknown action names are never guessed or exported. The exporter writes each bundle into a new run folder and creates `motion_bundle.json` with relative FBX paths, file sizes, and SHA-256 hashes.

Example action map (replace names with the exact Blender action names):

```json
{"Idle":"idle","Walking":"walk","Running":"run","Jumping":"jump","Sword Slash":"attack","Block":"block","Push":"push","Heal":"heal"}
```

The sample is a mapping fixture; it does not contain a real Mixamo character or FBX.

## Unreal Engine 5.8

1. Open the intended UE 5.8 project and enable **Python Remote Execution** in the Python plugin settings.
2. Call `unreal_get_status`. If more than one editor is found, choose the exact `node_id` for the target project; Atlas refuses to guess which open project should be changed.
3. Use `unreal_import_player_motion_bundle` with the manifest path, the target character's compatible Skeleton asset path, the Content folder, and the selected `target_node_id` when needed.
4. Atlas verifies every FBX's size and hash before importing. It uses Unreal's supported Remote Execution client, imports into a fresh `AtlasMotion_<character>_<run>` folder, refuses to replace existing assets, checks each resulting Animation Sequence and its Skeleton, then returns success only when Unreal reports the completion marker and the full slot-to-asset map.
5. If a clip fails after earlier clips imported, Atlas removes only the assets created in that unique run folder. Any cleanup failure is reported with the exact asset paths.
6. Add `UAtlasMotionPlayerComponent` to the player Character. Assign idle/walk/run/jump to `MotionClips`; use `GetMotionClip` from the AnimBP locomotion graph/blendspace. Put attack/block/push/heal/reactions in `ActionSequences`, `ActionMontages`, or per-mesh `TargetedSequences`/`TargetedMontages`.
7. The AnimBP needs a Slot node matching `ActionSlotName` (default `DefaultSlot`) for dynamic sequence playback. Call `PlayAction` and `StopActions` from the server-authoritative ability/gameplay flow. On replicated Actors, those actions multicast to clients. The animation is presentation; gameplay damage, cooldowns and eligibility still belong to the game's server logic.

The selected Unreal Skeleton must match the imported clip. Atlas does not silently retarget a Mixamo skeleton to the UE mannequin. For different skeletons, use Unreal's IK Rig workflow first, then import and verify the retargeted result.

## Roblox Studio

1. Call `roblox_install_studio_plugin` to install Atlas's local Studio helper. Restart or reload Studio's plugin list so the **Atlas Motion Import** button appears.
2. In Studio, select the intended R15 character Model with its Humanoid. Click **Atlas Motion Import** and choose one FBX from the generated bundle. The plugin rejects an absent/non-R15 selection and uses Roblox's supported `Plugin:ImportFbxAnimationAsync` API.
3. Review the imported KeyframeSequence in Animation Editor. Use Roblox's **Publish to Roblox** action and choose the same Creator/group as the experience. Atlas never fabricates an animation ID or publishes without the creator flow.
4. Place `RobloxAnimationController.lua` as a ModuleScript and `AtlasPlayerMotion.client.lua` as a LocalScript beside it in `StarterCharacterScripts`. Paste each real published ID into the matching slot in the ModuleScript.
5. The LocalScript waits for the server-created Humanoid.Animator and binds `AtlasMotionAction`. A client ability/presentation script can call `character.AtlasMotionAction:Fire("attack", "play")` after the server authorizes the ability, or `Fire("attack", "stop")`. Damage and game eligibility must remain server-validated.

The generated Roblox clip is still a Mixamo-rig FBX; changing its forward/up axes does not convert its bone hierarchy to Roblox R15. The Studio importer must confirm that the clip is compatible with the selected R15 rig. If it rejects the rig or shows missing joints, stop and retarget the animation to an R15-compatible skeleton before publishing. The pipeline will not label a Mixamo skeleton as converted.

Roblox requires a separate import/review/publish step for each animation. Official references: [ImportFbxAnimationAsync](https://create.roblox.com/docs/reference/engine/classes/Plugin#ImportFbxAnimationAsync), [Animation Editor publishing](https://create.roblox.com/docs/animation/editor), [Unreal FBX animation import](https://dev.epicgames.com/documentation/en-us/unreal-engine/importing-animations-using-fbx-in-unreal-engine).

## Failure handling and current proof

- Missing armature/skinned mesh/action, unknown action mapping, duplicate gameplay slot, empty FBX, changed hash, bundle path outside its folder, missing Skeleton, multiple ambiguous Unreal Editors, an existing target asset, wrong Unreal Skeleton, or failed completion marker stops the next stage with a named reason.
- Every export uses a new UTC-stamped run directory. Failed Blender exports retain a `motion_bundle.failed.json` receipt instead of presenting a partial bundle as successful.
- The focused synthetic suite verifies mapping validation, bundle path/hash checks, Unreal import-script preflight and generated Roblox runtime contracts. A synthetic Blender rig fixture checks FBX export when Blender is installed.
- Source-level checks do not prove a real Mixamo animation fits a particular R15/UE Skeleton or that the player's AnimBP/ability graph is wired correctly. No live Unreal project or Roblox Studio session was modified or play-tested in this task. Real-engine acceptance remains pending the user's character FBX and chosen game project/rig.
