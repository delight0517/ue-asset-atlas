"""Deterministic Mixamo/Blender animation bundle validation and semantic mapping.

AI-generated labels can be supplied as proposals, but all action slots and paths are
validated locally before any exporter or engine import is invoked.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
TARGETS = {"unreal", "roblox"}
SLOTS = {
    "idle", "walk", "run", "jump", "attack", "block", "push", "heal",
    "hit_react", "dodge", "interact", "sleep", "emote",
}

# Name matching is intentionally conservative: unknown names require review.
ALIASES = {
    "idle": ("idle", "standing", "breathing"),
    "walk": ("walk", "walking", "locomotion_walk"),
    "run": ("run", "running", "sprint", "locomotion_run"),
    "jump": ("jump", "leap"),
    "attack": ("attack", "slash", "sword", "punch", "kick", "combat"),
    "block": ("block", "parry", "guard", "defend"),
    "push": ("push", "shove"),
    "heal": ("heal", "healing", "cast"),
    "hit_react": ("hit", "hurt", "damage", "impact"),
    "dodge": ("dodge", "roll", "evade"),
    "interact": ("interact", "pickup", "open", "use"),
    "sleep": ("sleep", "falling_asleep", "knockout"),
    "emote": ("emote", "dance", "wave", "cheer"),
}


def normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def suggest_slot(action_name: str) -> str | None:
    """Return one conservative semantic suggestion, or None if it needs human review."""
    key = normalize_name(action_name)
    if not key:
        return None
    matches = []
    for slot, aliases in ALIASES.items():
        if any(alias in key for alias in aliases):
            matches.append(slot)
    # Broad aliases (e.g. "hit") are accepted only when they uniquely identify a slot.
    return matches[0] if len(matches) == 1 else None


def validate_action_map(action_names: list[str], action_map: dict[str, str]) -> dict[str, str]:
    """Validate only explicitly selected actions; never export every action in a Blender file by accident."""
    if not isinstance(action_map, dict) or not action_map:
        raise ValueError("Choose the exact Blender actions to export and map them explicitly to gameplay slots")
    known = {str(name) for name in action_names}
    unknown_actions = sorted(set(action_map) - known)
    if unknown_actions:
        raise ValueError(f"action_map references missing Blender actions: {', '.join(unknown_actions)}")
    result: dict[str, str] = {}
    for raw_name, raw_slot in action_map.items():
        name = str(raw_name)
        slot = str(raw_slot).strip().lower()
        if slot not in SLOTS:
            raise ValueError(f"Action '{name}' maps to unsupported slot '{slot}'. Allowed: {', '.join(sorted(SLOTS))}")
        result[name] = slot
    if len(set(result.values())) != len(result):
        raise ValueError("Each exported action must use a unique gameplay slot in this bundle")
    return result


def build_bundle(
    character: str,
    target: str,
    clips: list[dict[str, Any]],
    rig_profile: str = "mixamo_humanoid",
    bundle_root: str | Path | None = None,
) -> dict[str, Any]:
    """Validate exported files and build a portable, integrity-checked manifest."""
    target = str(target).strip().lower()
    if target not in TARGETS:
        raise ValueError(f"target must be one of: {', '.join(sorted(TARGETS))}")
    if not str(character).strip():
        raise ValueError("character name is required")
    if not clips:
        raise ValueError("No animation clips were exported")

    normalized_paths: list[tuple[str, str, Path]] = []
    seen = set()
    for clip in clips:
        name = str(clip.get("name", "")).strip()
        slot = str(clip.get("slot", "")).strip().lower()
        path = Path(str(clip.get("fbx_path", ""))).expanduser().resolve()
        if not name or slot not in SLOTS:
            raise ValueError(f"Clip requires a name and one supported slot: {clip!r}")
        if slot in seen:
            raise ValueError(f"Duplicate semantic slot '{slot}'; map each gameplay slot to exactly one clip per bundle")
        if not path.is_file() or path.stat().st_size <= 0:
            raise ValueError(f"Clip FBX is missing or empty: {path}")
        seen.add(slot)
        normalized_paths.append((name, slot, path))

    root = Path(bundle_root).expanduser().resolve() if bundle_root else Path(
        os.path.commonpath([str(path.parent) for _, _, path in normalized_paths])
    ).resolve()
    output_clips = []
    for name, slot, path in normalized_paths:
        try:
            relative_path = path.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"Clip FBX must be inside the bundle folder: {path}") from exc
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        output_clips.append({
            "name": name,
            "slot": slot,
            "fbx_path": relative_path.as_posix(),
            "size_bytes": path.stat().st_size,
            "sha256": digest.hexdigest(),
        })

    return {
        "schema_version": 2,
        "character": str(character).strip(),
        "rig_profile": str(rig_profile).strip(),
        "target": target,
        "bundle_root": ".",
        "clips": output_clips,
        "runtime_binding": {
            "unreal": "Import clips onto the selected compatible Skeleton, then bind slots in the Atlas Motion Player component/AnimBP.",
            "roblox": "Import each FBX onto a compatible R15 rig in Studio, publish it, then enter the real asset ID in the generated controller.",
        }[target],
        "ai_mapping": "Suggestions are name-based and reviewable; ambiguous names fail closed and require an explicit mapping.",
    }


def resolve_bundle_files(bundle: dict[str, Any], bundle_root: str | Path) -> list[dict[str, Any]]:
    """Resolve only bundle-contained clip files and verify v2 size/hash receipts."""
    version = bundle.get("schema_version")
    if version not in (1, 2):
        raise ValueError("Unsupported motion bundle schema version")
    if bundle.get("target") not in TARGETS:
        raise ValueError("Motion bundle has an unsupported target")
    root = Path(bundle_root).expanduser().resolve()
    clips = bundle.get("clips")
    if not isinstance(clips, list) or not clips:
        raise ValueError("Motion bundle contains no clips")
    resolved = []
    seen_slots = set()
    for clip in clips:
        if not isinstance(clip, dict):
            raise ValueError("Motion bundle clip entry must be an object")
        raw_path = str(clip.get("fbx_path", ""))
        relative = Path(raw_path)
        if version == 2 and (relative.is_absolute() or ".." in relative.parts):
            raise ValueError("Schema v2 clip path must be relative and stay inside the bundle folder")
        candidate = relative if relative.is_absolute() else root / relative
        path = candidate.resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError("Clip FBX resolves outside the bundle folder") from exc
        if not path.is_file() or path.stat().st_size <= 0:
            raise ValueError(f"Clip FBX is missing or empty: {path}")
        if version == 2:
            expected_size = clip.get("size_bytes")
            expected_hash = str(clip.get("sha256", "")).lower()
            if expected_size != path.stat().st_size:
                raise ValueError(f"Clip size does not match its receipt: {clip.get('slot', 'unknown')}")
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if len(expected_hash) != 64 or digest.hexdigest() != expected_hash:
                raise ValueError(f"Clip SHA-256 does not match its receipt: {clip.get('slot', 'unknown')}")
        slot = str(clip.get("slot", "")).strip().lower()
        if slot not in SLOTS or slot in seen_slots:
            raise ValueError("Motion bundle contains an invalid or duplicate gameplay slot")
        seen_slots.add(slot)
        resolved.append({**clip, "fbx_path": str(path)})
    return resolved


def parse_action_map_json(raw: str) -> dict[str, str]:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"action_map_json is invalid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ValueError("action_map_json must be a JSON object")
    return {str(k): str(v) for k, v in value.items()}



def build_roblox_controller_stub(bundle: dict[str, Any]) -> str:
    """Create a Roblox ModuleScript starter without inventing published asset IDs."""
    if bundle.get("target") != "roblox":
        raise ValueError("Roblox controller can only be generated from a Roblox bundle")
    names = [str(clip["slot"]) for clip in bundle.get("clips", [])]
    if not names or len(set(names)) != len(names) or any(slot not in SLOTS for slot in names):
        raise ValueError("Roblox bundle must contain unique, supported gameplay slots")
    lines = [
        "-- Generated by UE Asset Atlas. Publish each imported animation, then fill its real ID below.",
        "local AnimationIds = {",
    ]
    for slot in names:
        lines.append(f'    ["{slot}"] = "", -- set to "rbxassetid://<published-id>"')
    lines.extend([
        "}",
        "",
        "local Priorities = {",
        '    idle = Enum.AnimationPriority.Idle,',
        '    walk = Enum.AnimationPriority.Movement,',
        '    run = Enum.AnimationPriority.Movement,',
        '    attack = Enum.AnimationPriority.Action,',
        '    block = Enum.AnimationPriority.Action,',
        '    push = Enum.AnimationPriority.Action,',
        '    heal = Enum.AnimationPriority.Action,',
        '    hit_react = Enum.AnimationPriority.Action,',
        '    dodge = Enum.AnimationPriority.Action,',
        '    interact = Enum.AnimationPriority.Action,',
        '    sleep = Enum.AnimationPriority.Action,',
        '    emote = Enum.AnimationPriority.Action,',
        "}",
        "",
        "local Looping = { idle = true, walk = true, run = true }",
        "local Controller = {}",
        "Controller.__index = Controller",
        "",
        "function Controller.new(humanoid)",
        '    assert(humanoid and humanoid:IsA("Humanoid"), "A character Humanoid is required")',
        '    local animator = humanoid:FindFirstChildOfClass("Animator")',
        '    assert(animator, "Animator is missing. Create it under Humanoid on the server before loading animations.")',
        "    local self = setmetatable({ animator = animator, tracks = {}, animations = {} }, Controller)",
        "    for slot, assetId in pairs(AnimationIds) do",
        '        if assetId ~= "" then',
        "            local animation = Instance.new(\"Animation\")",
        '            animation.Name = "Atlas_" .. slot',
        "            animation.AnimationId = assetId",
        "            local track = animator:LoadAnimation(animation)",
        "            track.Priority = Priorities[slot] or Enum.AnimationPriority.Action",
        "            track.Looped = Looping[slot] == true",
        "            self.tracks[slot] = track",
        "            self.animations[slot] = animation",
        "        end",
        "    end",
        "    return self",
        "end",
        "",
        "function Controller:Play(slot, fadeTime, weight, speed)",
        "    local track = self.tracks[slot]",
        '    if not track then return false, "No published animation configured for slot: " .. tostring(slot) end',
        "    track:Play(fadeTime or 0.12, weight or 1, speed or 1)",
        "    return true",
        "end",
        "",
        "function Controller:Stop(slot, fadeTime)",
        "    local track = self.tracks[slot]",
        "    if not track then return false end",
        "    track:Stop(fadeTime or 0.12)",
        "    return true",
        "end",
        "",
        "function Controller:StopAll(fadeTime)",
        "    for _, track in pairs(self.tracks) do",
        "        if track.IsPlaying then track:Stop(fadeTime or 0.12) end",
        "    end",
        "end",
        "",
        "function Controller:Destroy()",
        "    self:StopAll(0)",
        "    for _, animation in pairs(self.animations) do animation:Destroy() end",
        "    table.clear(self.tracks)",
        "    table.clear(self.animations)",
        "end",
        "",
        "return Controller",
        "",
    ])
    return "\n".join(lines)


def build_roblox_player_starter() -> str:
    """Generate a respawn-safe LocalScript binder for a client-side action signal."""
    return '''-- Place beside RobloxAnimationController in StarterCharacterScripts.
-- Fire character.AtlasMotionAction:Fire("attack", "play") after the server authorizes the ability.
-- Animation playback is cosmetic; damage, cooldowns, and eligibility stay server-authoritative.
local Controller = require(script.Parent:WaitForChild("RobloxAnimationController"))

local humanoid = script.Parent:WaitForChild("Humanoid")
local animator = humanoid:WaitForChild("Animator", 10)
if not animator then
    warn("[Atlas Motion] Server-created Humanoid.Animator did not replicate; animations were not loaded.")
    return
end

local ok, controllerOrError = pcall(function()
    return Controller.new(humanoid)
end)
if not ok then
    warn("[Atlas Motion] Setup failed: " .. tostring(controllerOrError))
    return
end
local controller = controllerOrError

local signal = Instance.new("BindableEvent")
signal.Name = "AtlasMotionAction"
signal.Parent = script.Parent

signal.Event:Connect(function(slot, operation, playRate)
    if operation == "stop_all" then
        controller:StopAll()
    elseif operation == "stop" then
        controller:Stop(slot)
    else
        local played, reason = controller:Play(slot, nil, nil, playRate)
        if not played then
            warn("[Atlas Motion] " .. tostring(reason))
        end
    end
end)

humanoid.Died:Connect(function()
    controller:Destroy()
end)
'''


