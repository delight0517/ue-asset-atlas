#!/usr/bin/env python3
"""Sync canonical ue-asset-atlas Blender/Painter integrations and guard against Windows excluded port ranges."""

from __future__ import annotations

import hashlib
import os
import py_compile
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANONICAL_BLENDER = ROOT / "Integrations" / "Blender" / "substance_painter_export.py"
CANONICAL_PAINTER = ROOT / "Integrations" / "SubstancePainter" / "blender_live_link.py"

PORTS_TO_CHECK = (29876, 29877)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def get_excluded_tcp_ranges() -> list[tuple[int, int]]:
    if os.name != "nt":
        return []
    proc = subprocess.run(
        ["netsh", "int", "ipv4", "show", "excludedportrange", "protocol=tcp"],
        capture_output=True,
        text=True,
        check=False,
    )
    ranges: list[tuple[int, int]] = []
    for line in proc.stdout.splitlines():
        m = re.match(r"^\s*(\d+)\s+(\d+)\s*$", line)
        if m:
            ranges.append((int(m.group(1)), int(m.group(2))))
    return ranges


def check_ports(ports: tuple[int, ...]) -> list[str]:
    ranges = get_excluded_tcp_ranges()
    issues: list[str] = []
    for port in ports:
        for start, end in ranges:
            if start <= port <= end:
                issues.append(f"Port {port} falls inside Windows excluded TCP range {start}-{end}")
    return issues


def discover_targets() -> tuple[list[Path], list[Path]]:
    appdata = Path(os.environ.get("APPDATA", ""))
    blender_root = appdata / "Blender Foundation" / "Blender"
    blender_targets: list[Path] = []
    if blender_root.exists():
        for ver_dir in sorted(blender_root.iterdir()):
            addons_dir = ver_dir / "scripts" / "addons"
            if addons_dir.exists():
                blender_targets.append(addons_dir / "substance_painter_export.py")

    userprofile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    painter_root = userprofile / "Documents" / "Adobe" / "Adobe Substance 3D Painter" / "python"
    painter_targets: list[Path] = []
    for sub in ("plugins", "startup"):
        d = painter_root / sub
        if d.exists():
            painter_targets.append(d / "blender_live_link.py")

    return blender_targets, painter_targets


def sync_file(src: Path, dst: Path) -> bool:
    if not src.exists():
        raise FileNotFoundError(f"Canonical file missing: {src}")
    py_compile.compile(str(src), doraise=True)
    if dst.exists() and sha256_file(src) == sha256_file(dst):
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    py_compile.compile(str(dst), doraise=True)
    return True


def main() -> int:
    issues = check_ports(PORTS_TO_CHECK)
    if issues:
        for issue in issues:
            print(f"[ERROR] {issue}", file=sys.stderr)
        return 1
    print(f"[OK] Ports {PORTS_TO_CHECK} are outside Windows excluded TCP ranges.")

    blender_targets, painter_targets = discover_targets()
    for dst in blender_targets:
        changed = sync_file(CANONICAL_BLENDER, dst)
        print(f"[{'SYNCED' if changed else 'OK'}] {dst}")
    for dst in painter_targets:
        changed = sync_file(CANONICAL_PAINTER, dst)
        print(f"[{'SYNCED' if changed else 'OK'}] {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
