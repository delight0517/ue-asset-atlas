"""Turn on the Atlas Unreal Export add-on at Blender start (Blender scripts/startup).

Kept apart from the shared Atlas bootstrap so that reinstalling other tools does not drop it.
Delete this file to keep the add-on switched off.
"""

import addon_utils
import bpy

MODULE = "atlas_unreal_export"


def _enable():
    try:
        addon_utils.modules(refresh=True)
        if not addon_utils.check(MODULE)[1]:
            addon_utils.enable(MODULE, default_set=True, persistent=True)
    except Exception as exc:
        print(f"[UE Asset Atlas] Could not enable {MODULE}: {exc}")
    return None


def register():
    bpy.app.timers.register(_enable, first_interval=0.5)


def unregister():
    pass
