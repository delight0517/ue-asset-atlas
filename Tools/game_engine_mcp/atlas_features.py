"""Atlas optional features: ON/OFF switch, install-on-demand, auto-uninstall when idle.

- Default: every optional feature is OFF and NOT installed.
- on(name)  -> installs deps into a private folder (features/<name>/site), enables the tools.
- off(name) -> disables tools (files kept so re-enabling is instant).
- gc()      -> features that stayed OFF for `idle_days` (default 14) are uninstalled
               (private folder deleted). Runs on server start and on every feature call.
Deps live in a private --target folder, so uninstall never breaks other software.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "features_state.json"
SITE_ROOT = ROOT / "features"
DEFAULT_IDLE_DAYS = 14

REGISTRY: dict[str, dict[str, Any]] = {
    "fast-deliverables": {
        "desc": "Cached PSD->pages->PDF recipe export, contact sheets, safe python runner",
        "deps": ["pillow", "psd-tools", "scipy"],
        "tools": ["fast_render_psd", "fast_contact_sheet", "fast_images_to_pdf", "fast_run_python", "fast_export_recipe"],
    },
}


def _load() -> dict[str, Any]:
    if STATE.is_file():
        return json.loads(STATE.read_text("utf-8"))
    return {"idle_days": DEFAULT_IDLE_DAYS, "features": {}}


def _save(s: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(s, indent=2), "utf-8")


def _entry(s: dict[str, Any], name: str) -> dict[str, Any]:
    return s["features"].setdefault(name, {"enabled": False, "installed": False, "off_since": time.time(), "last_used": 0})


def _site(name: str) -> Path:
    return SITE_ROOT / name / "site"


def activate_paths() -> None:
    """Put installed+enabled feature dirs on sys.path (call at import)."""
    s = _load()
    for n, e in s["features"].items():
        if e.get("enabled") and e.get("installed") and str(_site(n)) not in sys.path:
            sys.path.insert(0, str(_site(n)))


def list_features() -> dict[str, Any]:
    gc()
    s = _load()
    out = {}
    for n, meta in REGISTRY.items():
        e = _entry(s, n)
        out[n] = {"desc": meta["desc"], "tools": meta["tools"], "enabled": e["enabled"], "installed": e["installed"]}
    return {"ok": True, "idle_days_before_uninstall": s["idle_days"], "features": out}


def set_feature(name: str, on: bool) -> dict[str, Any]:
    if name not in REGISTRY:
        return {"ok": False, "error": f"unknown feature; choose from {list(REGISTRY)}"}
    s = _load()
    e = _entry(s, name)
    if on:
        if not e["installed"]:
            site = _site(name)
            site.mkdir(parents=True, exist_ok=True)
            p = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", str(site), *REGISTRY[name]["deps"]],
                               capture_output=True, text=True)
            if p.returncode != 0:
                return {"ok": False, "error": "install failed", "detail": p.stderr[-1500:]}
            e["installed"] = True
        e.update(enabled=True, last_used=time.time())
        _save(s)
        activate_paths()
    else:
        e.update(enabled=False, off_since=time.time())
        _save(s)
    return {"ok": True, "feature": name, "enabled": on, "installed": e["installed"]}


def set_idle_days(days: int) -> dict[str, Any]:
    s = _load()
    s["idle_days"] = max(1, int(days))
    _save(s)
    return {"ok": True, "idle_days": s["idle_days"]}


def gc(now: float | None = None) -> list[str]:
    """Uninstall features that have been OFF longer than idle_days."""
    now = now or time.time()
    s = _load()
    removed = []
    for n, e in s["features"].items():
        if e.get("installed") and not e.get("enabled") and now - e.get("off_since", now) > s["idle_days"] * 86400:
            shutil.rmtree(SITE_ROOT / n, ignore_errors=True)
            e["installed"] = False
            removed.append(n)
    if removed:
        _save(s)
    return removed


def require(name: str) -> dict[str, Any] | None:
    """Guard for tools: returns an error dict when the feature is off/uninstalled, else marks it used."""
    gc()
    s = _load()
    e = _entry(s, name)
    if not (e["enabled"] and e["installed"]):
        return {"ok": False, "error": f"feature '{name}' is OFF. Turn it on with atlas_feature_set('{name}', true)."}
    e["last_used"] = time.time()
    _save(s)
    activate_paths()
    return None
