"""Run a full Unreal Editor on a private Windows desktop, so nothing appears on screen.

blender --background --factory-startup --python Tools/run_unreal_editor_headless.py -- <uproject> [extra args]
Needed because -RenderOffScreen crashes in the engine's Wintab plug-in when a tablet driver is installed.
Blocks until the editor exits. To close it, end the printed ATLAS_EDITOR_PID (killing this launcher
leaves the editor running).
"""

import ctypes
import subprocess
import sys
from ctypes import wintypes

EDITOR = r"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe"
DESKTOP = "AtlasUnrealQA"


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR)] + [(n, wintypes.DWORD) for n in (
                    "dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars", "dwYCountChars",
                    "dwFillAttribute", "dwFlags")] + [
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


def main(args: list[str]) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.CreateDesktopW.restype = wintypes.HANDLE
    desktop = user32.CreateDesktopW(DESKTOP, None, None, 0, 0x10000000, None)  # GENERIC_ALL
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    startup = STARTUPINFO(cb=ctypes.sizeof(STARTUPINFO), lpDesktop=DESKTOP)
    info = PROCESS_INFORMATION()
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline([EDITOR, *args]))
    if not kernel32.CreateProcessW(None, command, None, None, False, 0, None, None,
                                   ctypes.byref(startup), ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    print("ATLAS_EDITOR_PID", info.dwProcessId, flush=True)
    kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
    user32.CloseDesktop(desktop)


main(sys.argv[sys.argv.index("--") + 1:])
