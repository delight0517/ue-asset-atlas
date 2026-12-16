import base64
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_pov_hud


def _make_png_bytes(color=(212, 136, 78), size=(64, 36)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


@contextmanager
def _patched_paths(
    tmp_dir: Path,
    claude_dir: Path | None = None,
    ag_dir: Path | None = None,
    shots_dir: Path | None = None,
    codex_dir: Path | None = None,
    bbs_file: Path | None = None,
    enable_proc_scan: bool = False,
):
    orig = (
        ai_pov_hud.STATE_DIR,
        ai_pov_hud.PID_FILE,
        ai_pov_hud.STATE_FILE,
        ai_pov_hud.LATEST_IMAGE_FILE,
        ai_pov_hud.CLAUDE_PROJECTS,
        ai_pov_hud.ANTIGRAVITY_BRAIN,
        ai_pov_hud.CODEX_SESSIONS,
        ai_pov_hud.BBS_REGISTRY_FILE,
        ai_pov_hud.PICTURES_SCREENSHOTS,
        ai_pov_hud.ENABLE_LIVE_PROCESS_SCAN,
    )
    ai_pov_hud.STATE_DIR = tmp_dir
    ai_pov_hud.PID_FILE = tmp_dir / "test.pid"
    ai_pov_hud.STATE_FILE = tmp_dir / "state.json"
    ai_pov_hud.LATEST_IMAGE_FILE = tmp_dir / "latest.png"
    ai_pov_hud.CODEX_SESSIONS = codex_dir if codex_dir is not None else (tmp_dir / "_empty_codex")
    ai_pov_hud.BBS_REGISTRY_FILE = bbs_file if bbs_file is not None else (tmp_dir / "_missing_bbs.json")
    ai_pov_hud.ENABLE_LIVE_PROCESS_SCAN = enable_proc_scan
    ai_pov_hud._BBS_CACHE.update({"path": "", "mtime": 0.0, "size": -1, "tasks": []})
    ai_pov_hud._PROCESS_SCAN_CACHE.update({"ts": 0.0, "codex": {}})
    if claude_dir is not None:
        ai_pov_hud.CLAUDE_PROJECTS = claude_dir
    if ag_dir is not None:
        ai_pov_hud.ANTIGRAVITY_BRAIN = ag_dir
    if shots_dir is not None:
        ai_pov_hud.PICTURES_SCREENSHOTS = shots_dir
    try:
        yield
    finally:
        (
            ai_pov_hud.STATE_DIR,
            ai_pov_hud.PID_FILE,
            ai_pov_hud.STATE_FILE,
            ai_pov_hud.LATEST_IMAGE_FILE,
            ai_pov_hud.CLAUDE_PROJECTS,
            ai_pov_hud.ANTIGRAVITY_BRAIN,
            ai_pov_hud.CODEX_SESSIONS,
            ai_pov_hud.BBS_REGISTRY_FILE,
            ai_pov_hud.PICTURES_SCREENSHOTS,
            ai_pov_hud.ENABLE_LIVE_PROCESS_SCAN,
        ) = orig
        ai_pov_hud._BBS_CACHE.update({"path": "", "mtime": 0.0, "size": -1, "tasks": []})
        ai_pov_hud._PROCESS_SCAN_CACHE.update({"ts": 0.0, "codex": {}})


class AiPovHudTests(unittest.TestCase):
    def test_parse_claude_jsonl_direct_base64_image(self) -> None:
        png_b64 = base64.b64encode(_make_png_bytes()).decode("ascii")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "session.jsonl"
            records = [
                {
                    "message": {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Look at this screen"},
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": png_b64,
                                },
                            },
                        ],
                    }
                },
                {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "tool_use", "name": "Read", "input": {"file_path": "C:/foo/bar.py"}}
                        ],
                    }
                },
            ]
            p.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
            title, detail, img = ai_pov_hud.parse_claude_jsonl(p)
            self.assertIn("Read", title)
            self.assertIn("bar.py", detail)
            self.assertIsNotNone(img)
            self.assertEqual(img.origin_kind, "base64")
            loaded = ai_pov_hud.load_pil_image(img)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.size, (64, 36))

    def test_parse_claude_jsonl_tool_result_image_and_path(self) -> None:
        png_bytes = _make_png_bytes((90, 180, 140), (80, 45))
        with tempfile.TemporaryDirectory() as tmp:
            shot_dir = Path(tmp) / "my shots"
            shot_dir.mkdir()
            shot_path = shot_dir / "capture 01.png"
            shot_path.write_bytes(png_bytes)

            jsonl = Path(tmp) / "session2.jsonl"
            records = [
                {
                    "message": {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "content": f"Saved screenshot to {shot_path}",
                            }
                        ],
                    }
                },
                {
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "Checking UI layout now"}],
                    }
                },
            ]
            jsonl.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
            title, detail, img = ai_pov_hud.parse_claude_jsonl(jsonl)
            self.assertIn("응답", title)
            self.assertIn("Checking UI layout", detail)
            self.assertIsNotNone(img)
            self.assertEqual(img.origin_kind, "file")
            self.assertEqual(img.file_path, shot_path)

    def test_collect_pov_snapshot_and_render_pip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claude_dir = root / "claude" / "proj"
            claude_dir.mkdir(parents=True)
            ag_dir = root / "brain" / "conv1"
            (ag_dir / "browser_sandbox").mkdir(parents=True)
            shots_dir = root / "shots"
            shots_dir.mkdir()

            b64 = base64.b64encode(_make_png_bytes((20, 40, 80), (120, 60))).decode("ascii")
            jpath = claude_dir / "abc.jsonl"
            jpath.write_text(
                json.dumps(
                    {
                        "message": {
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "content": [
                                        {
                                            "type": "image",
                                            "source": {"type": "base64", "media_type": "image/png", "data": b64},
                                        }
                                    ],
                                }
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )
            now = time.time()
            os.utime(jpath, (now, now))

            snap = ai_pov_hud.collect_pov_snapshot(
                claude_projects=root / "claude",
                antigravity_brain=root / "brain",
                screenshots_dir=shots_dir,
                now=now + 2.0,
            )
            self.assertTrue(snap.active)
            self.assertEqual(snap.source, "Claude")
            self.assertIsNotNone(snap.image)
            pil_img = ai_pov_hud.load_pil_image(snap.image)
            self.assertIsNotNone(pil_img)
            pip = ai_pov_hud.render_pip_frame(pil_img)
            self.assertEqual(pip.size, (ai_pov_hud.PIP_W, ai_pov_hud.PIP_H))

    def test_multi_session_discovery_and_targeted_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claude_proj = root / "claude" / "C--Users-test-Atlas"
            claude_proj.mkdir(parents=True)
            ag_root = root / "brain"
            ag_conv = ag_root / "conv-alpha-1234"
            (ag_conv / ".system_generated" / "logs").mkdir(parents=True)
            (ag_conv / "browser_sandbox").mkdir(parents=True)

            shot_ag = ag_conv / "browser_sandbox" / "view.png"
            shot_ag.write_bytes(_make_png_bytes((40, 120, 200), (100, 60)))

            j1 = claude_proj / "sess-claude-1.jsonl"
            j1.write_text(
                json.dumps({"message": {"role": "assistant", "content": [{"type": "text", "text": "Claude session one"}]}}),
                encoding="utf-8",
            )
            transcript = ag_conv / ".system_generated" / "logs" / "transcript.jsonl"
            transcript.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "content": "Antigravity session alpha"}),
                encoding="utf-8",
            )

            now = time.time()
            os.utime(j1, (now - 5, now - 5))
            os.utime(transcript, (now - 1, now - 1))

            sessions = ai_pov_hud.collect_pov_sessions(
                claude_projects=root / "claude",
                antigravity_brain=ag_root,
                now=now,
            )
            ids = {s.session_id for s in sessions}
            self.assertIn("claude-sess-claude-1", ids)
            self.assertIn("ag-conv-alpha-1234", ids)
            self.assertTrue(all(s.active for s in sessions))

            ag_snap = ai_pov_hud.collect_pov_snapshot(
                claude_projects=root / "claude",
                antigravity_brain=ag_root,
                now=now,
                session_id="ag-conv-alpha-1234",
            )
            self.assertEqual(ag_snap.source, "Antigravity")
            self.assertIn("alpha", ag_snap.detail)
            self.assertIsNotNone(ag_snap.image)

            with _patched_paths(root / "state", root / "claude", ag_root, root / "shots"):
                status = ai_pov_hud.cmd_status()
                self.assertTrue(status["ok"])
                self.assertEqual(len(status["sessions"]), 2)
                self.assertIsInstance(status["windows"], list)

    def test_hud_window_initializes_without_tk_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with _patched_paths(Path(tmp)):
                hud = ai_pov_hud.AiPovHud(pinned=False, enable_tray=False, enable_mutex=False)
                try:
                    hud.root.update_idletasks()
                    self.assertEqual(hud.width, 364)
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_hud_minimize_hide_reopen_and_position_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with _patched_paths(tmp_dir):
                hud = ai_pov_hud.AiPovHud(
                    pinned=True,
                    session_id="claude-demo-99",
                    x=240,
                    y=180,
                    enable_tray=False,
                )
                try:
                    hud.root.update_idletasks()
                    self.assertEqual(hud.width, ai_pov_hud.FULL_W)
                    self.assertEqual(hud.height, ai_pov_hud.FULL_H)
                    self.assertEqual((hud.pos_x, hud.pos_y), (240, 180))
                    self.assertTrue(hud.visible)

                    # Toggle compact bar minimize
                    hud._toggle_minimize()
                    hud.root.update_idletasks()
                    self.assertTrue(hud.minimized)
                    self.assertEqual(hud.height, ai_pov_hud.COMPACT_H)

                    # Restore full view
                    hud._toggle_minimize()
                    hud.root.update_idletasks()
                    self.assertFalse(hud.minimized)
                    self.assertEqual(hud.height, ai_pov_hud.FULL_H)

                    # Hide to tray and reopen
                    hud._hide_to_tray()
                    self.assertTrue(hud.hidden)
                    self.assertFalse(hud.visible)
                    hud._reopen_from_tray()
                    self.assertFalse(hud.hidden)
                    self.assertTrue(hud.visible)

                    # Move and verify persisted config
                    hud._move_window(x=520, y=310)
                    saved = ai_pov_hud.load_window_config("claude-demo-99")
                    self.assertEqual(saved.get("x"), 520)
                    self.assertEqual(saved.get("y"), 310)
                    self.assertEqual(saved.get("preset"), "custom")

                    # Command channel check
                    self.assertTrue(ai_pov_hud.send_hud_command("claude-demo-99", "minimize"))
                    hud._poll_commands()
                    self.assertTrue(hud.minimized)
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_clear_identity_single_lock_and_multi_live_grid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claude_proj = root / "claude" / "C--Users-test-MyAtlasProj"
            claude_proj.mkdir(parents=True)
            ag_root = root / "brain"
            ag_conv = ag_root / "abcd1234-5678"
            (ag_conv / ".system_generated" / "logs").mkdir(parents=True)

            j1 = claude_proj / "c_session_one.jsonl"
            j1.write_text(
                "\n".join([
                    json.dumps({"cwd": "C:/Projects/AtlasMain", "message": {"role": "user", "content": "Check shader pipeline"}}),
                    json.dumps({"message": {"role": "assistant", "content": [{"type": "text", "text": "Inspecting shader"}]}}),
                ]),
                encoding="utf-8",
            )
            (ag_conv / "task.md").write_text("# 3D Asset Export Pipeline\n- [ ] Check FBX\n", encoding="utf-8")
            transcript = ag_conv / ".system_generated" / "logs" / "transcript.jsonl"
            transcript.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "content": "Antigravity exporting FBX"}),
                encoding="utf-8",
            )
            now = time.time()
            os.utime(j1, (now - 10, now - 10))
            os.utime(transcript, (now - 1, now - 1))

            with _patched_paths(root / "state", root / "claude", ag_root, root / "shots"):
                sessions = ai_pov_hud.collect_pov_sessions(now=now)
                by_id = {s.session_id: s for s in sessions}
                c_sess = by_id["claude-c_session_one"]
                a_sess = by_id["ag-abcd1234-5678"]
                self.assertIn("AtlasMain", c_sess.label)
                self.assertEqual(c_sess.file_name, "c_session_one.jsonl")
                self.assertIn("3D Asset Export Pipeline", a_sess.label)
                self.assertEqual(a_sess.file_name, "abcd1234/transcript.jsonl")

                hud = ai_pov_hud.AiPovHud(
                    pinned=True,
                    watch_mode="single",
                    target_session_id="claude-c_session_one",
                    enable_tray=False,
                    enable_mutex=False,
                )
                try:
                    hud.root.update_idletasks()
                    self.assertEqual(hud.watch_mode, "single")
                    self.assertEqual(hud._latest_snapshot.source, "Claude")
                    self.assertEqual(hud._latest_snapshot.file_name, "c_session_one.jsonl")
                    self.assertIn("🔒 고정", hud.identity_lbl.cget("text"))

                    # Switch to 2x2 multi-live grid mode
                    hud._set_watch_mode("multi")
                    hud.root.update_idletasks()
                    self.assertEqual(hud.watch_mode, "multi")
                    self.assertEqual((hud.width, hud.height), (ai_pov_hud.MULTI_W, ai_pov_hud.MULTI_H))
                    self.assertEqual(hud.multi_session_ids[0], "ag-abcd1234-5678")
                    self.assertEqual(hud.multi_session_ids[1], "claude-c_session_one")

                    # Lock onto tile 0 from multi-live grid
                    hud._lock_multi_tile(0)
                    hud.root.update_idletasks()
                    self.assertEqual(hud.watch_mode, "single")
                    self.assertEqual(hud.target_session_id, "ag-abcd1234-5678")
                    self.assertEqual(hud._latest_snapshot.source, "Antigravity")
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_history_lightweight_thumbnail_1h_window_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with _patched_paths(tmp_dir):
                now = time.time()
                large_img = ai_pov_hud.ExtractedImage(
                    source="Claude",
                    origin_kind="base64",
                    image_id="b64:large_1080p",
                    label="Claude · embedded PNG",
                    mtime=now - 600,
                    raw_bytes=_make_png_bytes((120, 180, 210), (1920, 1080)),
                )
                old_2h_img = ai_pov_hud.ExtractedImage(
                    source="Antigravity",
                    origin_kind="base64",
                    image_id="b64:older_2h",
                    label="Antigravity · 2h ago",
                    mtime=now - 7200,
                    raw_bytes=_make_png_bytes((200, 110, 70), (1280, 720)),
                )
                rec1 = ai_pov_hud.record_history_snapshot(
                    large_img,
                    source="Claude",
                    session_id="claude-hist-1",
                    label="Claude · Test",
                    title="Testing 1080p thumbnail",
                    now=now,
                    captured_at=now - 600,
                )
                self.assertIsNotNone(rec1)
                self.assertEqual(rec1["orig_dimensions"], "1920x1080")
                self.assertEqual(rec1["thumb_dimensions"], "640x360")
                saved_file = ai_pov_hud._history_dir() / rec1["filename"]
                self.assertTrue(saved_file.is_file())
                self.assertLess(saved_file.stat().st_size, 50_000)

                # Duplicate image_id must not create a second file
                rec1_dup = ai_pov_hud.record_history_snapshot(
                    large_img,
                    source="Claude",
                    session_id="claude-hist-1",
                    now=now,
                    captured_at=now - 600,
                )
                self.assertEqual(rec1_dup["id"], rec1["id"])

                rec2 = ai_pov_hud.record_history_snapshot(
                    old_2h_img,
                    source="Antigravity",
                    session_id="ag-hist-2",
                    now=now,
                    captured_at=now - 7200,
                )
                self.assertIsNotNone(rec2)

                # 1-hour timeline shows only the 10-minute-old shot; include_all shows both
                res_1h = ai_pov_hud.list_history_entries(now=now, include_all=False)
                self.assertEqual(res_1h["recent_1h_count"], 1)
                self.assertEqual(res_1h["total_count"], 2)
                self.assertEqual(len(res_1h["items"]), 1)
                self.assertEqual(res_1h["items"][0]["id"], rec1["id"])

                res_all = ai_pov_hud.list_history_entries(now=now, include_all=True)
                self.assertEqual(len(res_all["items"]), 2)
                self.assertIsNotNone(ai_pov_hud.get_history_image_path(rec1["id"]))

    def test_history_72h_auto_cleanup_and_clear_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with _patched_paths(tmp_dir):
                now = time.time()
                fresh_img = ai_pov_hud.ExtractedImage(
                    source="Claude",
                    origin_kind="base64",
                    image_id="b64:fresh_71h",
                    label="71h",
                    mtime=now - 71 * 3600,
                    raw_bytes=_make_png_bytes((60, 190, 130), (320, 180)),
                )
                expired_img = ai_pov_hud.ExtractedImage(
                    source="Claude",
                    origin_kind="base64",
                    image_id="b64:expired_73h",
                    label="73h",
                    mtime=now - 73 * 3600,
                    raw_bytes=_make_png_bytes((210, 80, 60), (320, 180)),
                )
                rec_fresh = ai_pov_hud.record_history_snapshot(
                    fresh_img, source="Claude", now=now - 71 * 3600, captured_at=now - 71 * 3600
                )
                rec_expired = ai_pov_hud.record_history_snapshot(
                    expired_img, source="Claude", now=now - 73 * 3600, captured_at=now - 73 * 3600
                )
                self.assertIsNotNone(rec_fresh)
                self.assertIsNotNone(rec_expired)
                orphan_old = ai_pov_hud._history_dir() / "orphan_old.webp"
                orphan_old.write_bytes(_make_png_bytes((10, 10, 10), (32, 32)))
                old_ts = now - 74 * 3600
                os.utime(orphan_old, (old_ts, old_ts))

                cleanup = ai_pov_hud.cleanup_expired_history(now=now)
                self.assertTrue(cleanup["ok"])
                self.assertEqual(cleanup["deleted_count"], 2)
                self.assertEqual(cleanup["remaining_count"], 1)
                self.assertFalse((ai_pov_hud._history_dir() / rec_expired["filename"]).exists())
                self.assertFalse(orphan_old.exists())
                self.assertTrue((ai_pov_hud._history_dir() / rec_fresh["filename"]).is_file())

                cleared = ai_pov_hud.clear_all_history()
                self.assertTrue(cleared["ok"])
                self.assertEqual(cleared["deleted_count"], 1)
                self.assertEqual(ai_pov_hud.list_history_entries(now=now, include_all=True)["total_count"], 0)

    def test_hud_history_drawer_and_self_image_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tmp_dir = root / "state"
            claude_dir = root / "claude"
            ag_dir = root / "brain"
            shots_dir = root / "shots"
            claude_dir.mkdir()
            ag_dir.mkdir()
            shots_dir.mkdir()
            with _patched_paths(tmp_dir, claude_dir, ag_dir, shots_dir):
                latest_file = ai_pov_hud.LATEST_IMAGE_FILE
                latest_file.parent.mkdir(parents=True, exist_ok=True)
                latest_file.write_bytes(_make_png_bytes((100, 100, 100), (64, 36)))
                hist_file = ai_pov_hud._history_dir() / "sample.webp"
                hist_file.parent.mkdir(parents=True, exist_ok=True)
                hist_file.write_bytes(_make_png_bytes((100, 100, 100), (64, 36)))

                self.assertTrue(ai_pov_hud._is_ignored_pov_image(latest_file))
                self.assertTrue(ai_pov_hud._is_ignored_pov_image(hist_file))
                self.assertEqual(ai_pov_hud.extract_image_paths_from_text(f"Check {latest_file} and {hist_file}"), [])
                hist_file.unlink()

                img = ai_pov_hud.ExtractedImage(
                    source="Antigravity",
                    origin_kind="base64",
                    image_id="b64:drawer_demo",
                    label="Drawer Demo",
                    mtime=time.time(),
                    raw_bytes=_make_png_bytes((212, 136, 78), (320, 180)),
                )
                ai_pov_hud.record_history_snapshot(img, source="Antigravity", session_id="ag-drawer")

                hud = ai_pov_hud.AiPovHud(pinned=True, enable_tray=False, enable_mutex=False)
                try:
                    hud.root.update_idletasks()
                    self.assertEqual(hud.height, ai_pov_hud.FULL_H)
                    hud._toggle_history_drawer()
                    hud.root.update_idletasks()
                    self.assertTrue(hud.history_open)
                    self.assertEqual(hud.height, ai_pov_hud.FULL_H + ai_pov_hud.HISTORY_DRAWER_H)
                    self.assertEqual(len(hud._history_items), 1)
                    hud._select_history_slot(0)
                    self.assertTrue(bool(hud.history_selected_id))
                    hud._exit_history_preview()
                    self.assertEqual(hud.history_selected_id, "")
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_hud_smooth_fade_in_out_and_mid_fade_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with _patched_paths(Path(tmp)):
                hud = ai_pov_hud.AiPovHud(pinned=True, enable_tray=False, enable_mutex=False)
                try:
                    # Starts at alpha 0.0 and smoothly fades in to 1.0
                    self.assertEqual(hud._target_alpha, ai_pov_hud.HUD_ALPHA_MAX)
                    self.assertLessEqual(hud._current_alpha, 0.2)
                    deadline = time.monotonic() + 0.8
                    while time.monotonic() < deadline and hud._current_alpha < 0.999:
                        hud.root.update()
                        time.sleep(0.015)
                    self.assertAlmostEqual(hud._current_alpha, ai_pov_hud.HUD_ALPHA_MAX, places=2)
                    self.assertTrue(hud.visible)

                    # Start fade-out, cancel mid-flight by reopening -> must stay mapped and recover to 1.0
                    hud._hide_to_tray()
                    self.assertFalse(hud.visible)
                    self.assertEqual(hud._target_alpha, 0.0)
                    hud.root.update()
                    time.sleep(0.03)
                    hud.root.update()
                    hud._reopen_from_tray()
                    self.assertTrue(hud.visible)
                    deadline = time.monotonic() + 0.8
                    while time.monotonic() < deadline and hud._current_alpha < 0.999:
                        hud.root.update()
                        time.sleep(0.015)
                    self.assertAlmostEqual(hud._current_alpha, ai_pov_hud.HUD_ALPHA_MAX, places=2)
                    self.assertNotEqual(str(hud.root.state()), "withdrawn")

                    # Complete fade-out -> ends withdrawn at alpha 0.0
                    hud._hide_to_tray()
                    deadline = time.monotonic() + 0.6
                    while time.monotonic() < deadline and str(hud.root.state()) != "withdrawn":
                        hud.root.update()
                        time.sleep(0.015)
                    self.assertEqual(str(hud.root.state()), "withdrawn")
                    self.assertAlmostEqual(hud._current_alpha, 0.0, places=2)
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_hud_8way_resize_dynamic_rescale_and_config_persistence(self) -> None:
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with _patched_paths(tmp_dir):
                hud = ai_pov_hud.AiPovHud(
                    pinned=True,
                    session_id="resize-demo",
                    x=200,
                    y=160,
                    enable_tray=False,
                )
                try:
                    hud.root.update()
                    self.assertEqual(set(hud._resize_grips.keys()), {"n", "s", "e", "w", "nw", "ne", "sw", "se"})

                    # Drag bottom-right ("se") corner +140x+110 in single mode
                    hud._start_resize("se", SimpleNamespace(x_root=500, y_root=500))
                    hud._on_resize(SimpleNamespace(x_root=640, y_root=610))
                    hud._end_resize()
                    hud.root.update_idletasks()

                    expected_sw = ai_pov_hud.FULL_W + 140
                    expected_sh = ai_pov_hud.FULL_H + 110
                    self.assertEqual((hud.width, hud.height), (expected_sw, expected_sh))
                    self.assertGreater(hud._pip_w, ai_pov_hud.PIP_W)
                    self.assertGreater(hud._pip_h, ai_pov_hud.PIP_H)
                    self.assertEqual(int(hud.pip_box.cget("width")), hud._pip_w + 2)
                    self.assertEqual(int(hud.pip_box.cget("height")), hud._pip_h + 2)

                    # Drag top-left ("nw") corner -40x-30 -> position shifts left/up, size grows +40x+30
                    prev_x, prev_y = hud.pos_x, hud.pos_y
                    hud._start_resize("nw", SimpleNamespace(x_root=300, y_root=300))
                    hud._on_resize(SimpleNamespace(x_root=260, y_root=270))
                    hud._end_resize()
                    self.assertEqual((hud.width, hud.height), (expected_sw + 40, expected_sh + 30))
                    self.assertEqual((hud.pos_x, hud.pos_y), (prev_x - 40, prev_y - 30))

                    # Switch to multi mode and drag "se" +120x+100 -> tiles dynamically rescale
                    hud._set_watch_mode("multi")
                    hud.root.update_idletasks()
                    hud._start_resize("se", SimpleNamespace(x_root=600, y_root=600))
                    hud._on_resize(SimpleNamespace(x_root=720, y_root=700))
                    hud._end_resize()
                    hud.root.update_idletasks()

                    expected_mw = ai_pov_hud.MULTI_W + 120
                    expected_mh = ai_pov_hud.MULTI_H + 100
                    self.assertEqual((hud.width, hud.height), (expected_mw, expected_mh))
                    self.assertGreater(hud._tile_w, ai_pov_hud.MULTI_TILE_W)
                    self.assertGreater(hud._tile_h, ai_pov_hud.MULTI_TILE_H)
                    self.assertEqual(int(hud.multi_tiles[0]["img_box"].cget("width")), hud._tile_w)
                    self.assertEqual(int(hud.multi_tiles[0]["img_box"].cget("height")), hud._tile_h)

                    cfg = ai_pov_hud.load_window_config("resize-demo")
                    self.assertEqual(cfg["custom_sizes"]["single"], {"width": expected_sw + 40, "height": expected_sh + 30})
                    self.assertEqual(cfg["custom_sizes"]["multi"], {"width": expected_mw, "height": expected_mh})
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

                # New HUD instance restores saved custom multi size from ai_pov_hud_config.json
                hud2 = ai_pov_hud.AiPovHud(
                    pinned=True,
                    session_id="resize-demo",
                    watch_mode="multi",
                    enable_tray=False,
                )
                try:
                    hud2.root.update_idletasks()
                    self.assertEqual((hud2.width, hud2.height), (expected_mw, expected_mh))
                    self.assertGreater(hud2._tile_w, ai_pov_hud.MULTI_TILE_W)
                    hud2._reset_window_size()
                    hud2.root.update_idletasks()
                    self.assertEqual((hud2.width, hud2.height), (ai_pov_hud.MULTI_W, ai_pov_hud.MULTI_H))
                finally:
                    hud2._cleanup_pid()
                    hud2.root.destroy()


    def test_single_instance_mutex_blocks_duplicate_key(self) -> None:
        key = f"test_mutex_{os.getpid()}_{int(time.time() * 1000)}"
        m1 = ai_pov_hud.SingleInstanceMutex(key)
        self.assertTrue(m1.acquired)
        try:
            m2 = ai_pov_hud.SingleInstanceMutex(key)
            if os.name == "nt":
                self.assertFalse(m2.acquired)
            m2.release()
        finally:
            m1.release()

        m3 = ai_pov_hud.SingleInstanceMutex(key)
        self.assertTrue(m3.acquired)
        m3.release()

    def test_cctv_slot_pinning_and_60s_idle_grace_eviction_preserves_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claude_proj = root / "claude" / "C--Users-test-SlotPinProj"
            claude_proj.mkdir(parents=True)
            ag_root = root / "brain"
            ag_conv = ag_root / "pinconv-1111"
            (ag_conv / ".system_generated" / "logs").mkdir(parents=True)

            img_a = root / "slot_a.png"
            img_b = root / "slot_b.png"
            img_a.write_bytes(_make_png_bytes((180, 90, 40), (320, 180)))
            img_b.write_bytes(_make_png_bytes((40, 140, 180), (320, 180)))

            j_a = claude_proj / "slot_a.jsonl"
            j_a.write_text(
                json.dumps({
                    "cwd": "C:/Projects/SlotA",
                    "message": {
                        "role": "user",
                        "content": [{"type": "text", "text": f"See {img_a}"}],
                    },
                }),
                encoding="utf-8",
            )
            (ag_conv / "task.md").write_text("# Slot B Task\n", encoding="utf-8")
            t_b = ag_conv / ".system_generated" / "logs" / "transcript.jsonl"
            t_b.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "content": f"Preview {img_b}"}),
                encoding="utf-8",
            )

            t0 = time.time() - 200.0
            os.utime(j_a, (t0 - 8, t0 - 8))
            os.utime(t_b, (t0 - 2, t0 - 2))
            os.utime(img_a, (t0 - 8, t0 - 8))
            os.utime(img_b, (t0 - 2, t0 - 2))

            with _patched_paths(root / "state", root / "claude", ag_root, root / "shots"):
                # Initial slot placement: newer active session ag-pinconv-1111 -> slot 0, claude-slot_a -> slot 1
                s0 = ai_pov_hud.collect_pov_sessions(now=t0)
                for s in s0:
                    if s.image is not None:
                        ai_pov_hud.record_history_snapshot(s.image, source=s.source, session_id=s.session_id)
                slotted0 = ai_pov_hud.sync_cctv_slots(s0, now=t0)
                self.assertEqual([s.session_id if s else "" for s in slotted0], ["ag-pinconv-1111", "claude-slot_a", "", ""])

                # Even when claude-slot_a becomes newer than ag-pinconv-1111, slots MUST NOT shuffle
                os.utime(j_a, (t0 + 5, t0 + 5))
                s1 = ai_pov_hud.collect_pov_sessions(now=t0 + 5)
                self.assertEqual(s1[0].session_id, "claude-slot_a")
                slotted1 = ai_pov_hud.sync_cctv_slots(s1, now=t0 + 5)
                self.assertEqual([s.session_id if s else "" for s in slotted1], ["ag-pinconv-1111", "claude-slot_a", "", ""])

                # At t0 + 25: ag-pinconv-1111 age=27s -> IDLE (7s elapsed <= 60s grace) -> stays in slot 0
                s2 = ai_pov_hud.collect_pov_sessions(now=t0 + 25)
                slotted2 = ai_pov_hud.sync_cctv_slots(s2, now=t0 + 25)
                self.assertFalse(slotted2[0].active)
                self.assertEqual(slotted2[0].session_id, "ag-pinconv-1111")
                self.assertEqual(slotted2[1].session_id, "claude-slot_a")

                # At t0 + 80: ag-pinconv-1111 age=82s -> IDLE 62s > 60s grace -> evicted from slot 0!
                # claude-slot_a stays pinned in slot 1 (does NOT shift to slot 0).
                os.utime(j_a, (t0 + 75, t0 + 75))
                s3 = ai_pov_hud.collect_pov_sessions(now=t0 + 80)
                slotted3 = ai_pov_hud.sync_cctv_slots(s3, now=t0 + 80)
                self.assertEqual([s.session_id if s else "" for s in slotted3], ["", "claude-slot_a", "", ""])

                # Verify history timeline still preserves ag-pinconv-1111 screenshot
                hist = ai_pov_hud.list_history_entries(now=t0 + 80, include_all=True)
                self.assertTrue(any(it.get("session_id") == "ag-pinconv-1111" for it in hist["items"]))

                # Verify HUD multi tiles render both images during grace, then cleanly clear slot 0 after 60s
                hud = ai_pov_hud.AiPovHud(pinned=True, watch_mode="multi", enable_tray=False, enable_mutex=False)
                try:
                    hud._update_multi_tiles(slotted2, now=t0 + 25)
                    hud.root.update_idletasks()
                    self.assertEqual(hud.multi_session_ids, ["ag-pinconv-1111", "claude-slot_a", "", ""])
                    self.assertIsNotNone(hud.multi_photo_refs[0])
                    self.assertIsNotNone(hud.multi_photo_refs[1])

                    hud._update_multi_tiles(slotted3, now=t0 + 80)
                    hud.root.update_idletasks()
                    self.assertEqual(hud.multi_session_ids, ["", "claude-slot_a", "", ""])
                    self.assertIsNone(hud.multi_photo_refs[0])
                    self.assertEqual(hud.multi_tiles[0]["name_lbl"].cget("text"), "대기 슬롯")
                    self.assertEqual(hud.multi_tiles[0]["img_lbl"].cget("text"), "감지된 세션 없음")
                    self.assertIsNotNone(hud.multi_photo_refs[1])
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

                # New session C fills the vacated slot 0 while claude-slot_a stays in slot 1
                j_c = claude_proj / "slot_c.jsonl"
                j_c.write_text(json.dumps({"cwd": "C:/Projects/SlotC", "message": {"role": "user", "content": "Working"}}), encoding="utf-8")
                os.utime(j_c, (t0 + 85, t0 + 85))
                os.utime(j_a, (t0 + 84, t0 + 84))
                s4 = ai_pov_hud.collect_pov_sessions(now=t0 + 86)
                slotted4 = ai_pov_hud.sync_cctv_slots(s4, now=t0 + 86)
                self.assertEqual([s.session_id if s else "" for s in slotted4], ["claude-slot_c", "claude-slot_a", "", ""])

    def test_hud_poll_once_and_multi_tiles_skip_redundant_widget_reconfigs(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claude_proj = root / "claude" / "C--Users-test-NoFlicker"
            claude_proj.mkdir(parents=True)
            img_path = root / "steady.png"
            img_path.write_bytes(_make_png_bytes((212, 136, 78), (320, 180)))

            j_a = claude_proj / "steady_a.jsonl"
            j_a.write_text(
                json.dumps({
                    "cwd": "C:/Projects/SteadyA",
                    "message": {"role": "user", "content": [{"type": "text", "text": f"See {img_path}"}]},
                }),
                encoding="utf-8",
            )
            j_b = claude_proj / "steady_b.jsonl"
            j_b.write_text(
                json.dumps({"cwd": "C:/Projects/SteadyB", "message": {"role": "user", "content": "No image"}}),
                encoding="utf-8",
            )
            t_now = time.time()
            os.utime(j_a, (t_now - 2, t_now - 2))
            os.utime(j_b, (t_now - 3, t_now - 3))
            os.utime(img_path, (t_now - 2, t_now - 2))

            with _patched_paths(root / "state", root / "claude", root / "brain", root / "shots"):
                hud = ai_pov_hud.AiPovHud(pinned=True, watch_mode="multi", enable_tray=False, enable_mutex=False)
                try:
                    hud.root.update()
                    # First poll populates tiles, header, and menu
                    hud.poll_once()
                    hud.root.update_idletasks()
                    self.assertEqual(hud.multi_session_ids[:2], ["claude-steady_a", "claude-steady_b"])

                    # Repeated polls with unchanged state MUST NOT re-config labels/images or rebuild menu
                    with (
                        patch.object(hud.multi_tiles[0]["img_lbl"], "config", wraps=hud.multi_tiles[0]["img_lbl"].config) as t0_img,
                        patch.object(hud.multi_tiles[1]["img_lbl"], "config", wraps=hud.multi_tiles[1]["img_lbl"].config) as t1_img,
                        patch.object(hud.multi_tiles[3]["img_lbl"], "config", wraps=hud.multi_tiles[3]["img_lbl"].config) as t3_img,
                        patch.object(hud.multi_tiles[0]["name_lbl"], "config", wraps=hud.multi_tiles[0]["name_lbl"].config) as t0_name,
                        patch.object(hud.source_lbl, "config", wraps=hud.source_lbl.config) as src_cfg,
                        patch.object(hud.identity_lbl, "config", wraps=hud.identity_lbl.config) as id_cfg,
                        patch.object(hud.target_menu, "delete", wraps=hud.target_menu.delete) as menu_del,
                        patch.object(hud, "_set_alpha_raw", wraps=hud._set_alpha_raw) as alpha_spy,
                    ):
                        hud.poll_once()
                        hud.poll_once()
                        hud._set_watch_mode("multi")

                        self.assertEqual(t0_img.call_count, 0)
                        self.assertEqual(t1_img.call_count, 0)
                        self.assertEqual(t3_img.call_count, 0)
                        self.assertEqual(t0_name.call_count, 0)
                        self.assertEqual(src_cfg.call_count, 0)
                        self.assertEqual(id_cfg.call_count, 0)
                        self.assertEqual(menu_del.call_count, 0)
                        self.assertEqual(alpha_spy.call_count, 0)

                    # History drawer open with unchanged items must not re-decode thumbnails on repeated polls
                    hud._toggle_history_drawer()
                    hud.root.update_idletasks()
                    with patch.object(hud.history_slots[0]["thumb"], "config", wraps=hud.history_slots[0]["thumb"].config) as h_thumb:
                        hud.poll_once()
                        hud.poll_once()
                        self.assertEqual(h_thumb.call_count, 0)
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_transient_image_loss_rapid_scan_cooldown_and_auto_hysteresis(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img1_path = root / "scan1.png"
            img2_path = root / "scan2.png"
            img1_path.write_bytes(_make_png_bytes((212, 136, 78), (160, 90)))
            img2_path.write_bytes(_make_png_bytes((90, 170, 220), (160, 90)))
            now = time.time()

            img1 = ai_pov_hud.ExtractedImage(
                source="Antigravity",
                origin_kind="file",
                image_id="file:scan1:1",
                label="AG · scan1.png",
                mtime=now,
                file_path=img1_path,
            )
            img2 = ai_pov_hud.ExtractedImage(
                source="Antigravity",
                origin_kind="file",
                image_id="file:scan2:2",
                label="AG · scan2.png",
                mtime=now,
                file_path=img2_path,
            )

            with _patched_paths(root / "state", root / "claude", root / "brain", root / "shots"):
                hud = ai_pov_hud.AiPovHud(pinned=True, watch_mode="multi", enable_tray=False, enable_mutex=False)
                try:
                    hud.root.update()
                    sess_with_img = ai_pov_hud.PovSessionInfo(
                        session_id="ag-scan-1",
                        source="Antigravity",
                        label="AG Scan 1",
                        title="Step 1",
                        detail="Working",
                        active=True,
                        activity_mtime=now,
                        session_file="",
                        image=img1,
                    )
                    sess_no_img = ai_pov_hud.PovSessionInfo(
                        session_id="ag-scan-1",
                        source="Antigravity",
                        label="AG Scan 1",
                        title="Step 2",
                        detail="Working",
                        active=True,
                        activity_mtime=now,
                        session_file="",
                        image=None,
                    )
                    sess_img2 = ai_pov_hud.PovSessionInfo(
                        session_id="ag-scan-1",
                        source="Antigravity",
                        label="AG Scan 1",
                        title="Step 3",
                        detail="Working",
                        active=True,
                        activity_mtime=now,
                        session_file="",
                        image=img2,
                    )

                    # Initial image renders immediately
                    hud._update_multi_tiles([sess_with_img, None, None, None], now=now)
                    self.assertEqual(hud.multi_rendered_ids[0], "file:scan1:1")
                    first_ref = hud.multi_photo_refs[0]
                    self.assertIsNotNone(first_ref)

                    # Transient image=None polls do NOT wipe the displayed frame within grace
                    with patch.object(hud.multi_tiles[0]["img_lbl"], "config", wraps=hud.multi_tiles[0]["img_lbl"].config) as img_cfg:
                        for _ in range(ai_pov_hud.IMAGE_LOSS_GRACE_POLLS):
                            hud._update_multi_tiles([sess_no_img, None, None, None], now=now)
                        self.assertEqual(img_cfg.call_count, 0)
                        self.assertIs(hud.multi_photo_refs[0], first_ref)

                        # Exceeding grace clears back to waiting state
                        hud._update_multi_tiles([sess_no_img, None, None, None], now=now)
                        self.assertEqual(img_cfg.call_count, 1)
                        self.assertIsNone(hud.multi_photo_refs[0])

                    # Re-render img1, then verify rapid swap to img2 is held during cooldown
                    hud._update_multi_tiles([sess_with_img, None, None, None], now=now)
                    self.assertEqual(hud.multi_rendered_ids[0], "file:scan1:1")
                    with patch.object(hud.multi_tiles[0]["img_lbl"], "config", wraps=hud.multi_tiles[0]["img_lbl"].config) as img_cfg:
                        hud._update_multi_tiles([sess_img2, None, None, None], now=now)
                        self.assertEqual(img_cfg.call_count, 0)
                        self.assertEqual(hud.multi_rendered_ids[0], "file:scan1:1")

                        # After cooldown elapses, img2 renders cleanly
                        hud._multi_tile_last_swap_at[0] -= ai_pov_hud.IMAGE_SWAP_COOLDOWN_SEC + 0.5
                        hud._update_multi_tiles([sess_img2, None, None, None], now=now)
                        self.assertEqual(img_cfg.call_count, 1)
                        self.assertEqual(hud.multi_rendered_ids[0], "file:scan2:2")

                    # Mode switching must NOT dip alpha below HUD_ALPHA_MAX
                    with patch.object(hud, "_set_alpha_raw", wraps=hud._set_alpha_raw) as alpha_spy:
                        hud._set_watch_mode("auto")
                        low_alphas = [c.args[0] for c in alpha_spy.call_args_list if c.args and c.args[0] < 0.9]
                        self.assertEqual(low_alphas, [])

                    # Auto-mode session hysteresis prevents 1s ping-pong between 2 active sessions
                    s_a = ai_pov_hud.PovSessionInfo(
                        session_id="ag-alpha",
                        source="Antigravity",
                        label="Alpha",
                        title="A",
                        detail="A",
                        active=True,
                        activity_mtime=now,
                        session_file="",
                    )
                    s_b = ai_pov_hud.PovSessionInfo(
                        session_id="claude-beta",
                        source="Claude",
                        label="Beta",
                        title="B",
                        detail="B",
                        active=True,
                        activity_mtime=now + 1.0,
                        session_file="",
                    )
                    snap_a = ai_pov_hud._snapshot_from_sessions([s_a], now=now)
                    res1 = hud._stabilize_auto_snapshot([s_a, s_b], snap_a, now)
                    self.assertEqual(res1.session_id, "ag-alpha")
                    snap_b = ai_pov_hud._snapshot_from_sessions([s_b, s_a], now=now)
                    res2 = hud._stabilize_auto_snapshot([s_b, s_a], snap_b, now)
                    self.assertEqual(res2.session_id, "ag-alpha")
                    hud._auto_challenger_since -= ai_pov_hud.AUTO_SESSION_SWITCH_DEBOUNCE_SEC + 0.5
                    res3 = hud._stabilize_auto_snapshot([s_b, s_a], snap_b, now)
                    self.assertEqual(res3.session_id, "claude-beta")
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()

    def test_codex_ag_background_bbs_detection_and_top_left_banner(self) -> None:
        from datetime import datetime, timezone, timedelta

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_day = root / "codex" / "2026" / "12" / "16"
            codex_day.mkdir(parents=True)
            ag_root = root / "brain"
            ag_conv = ag_root / "bgconv-4b2890de"
            (ag_conv / ".system_generated" / "logs").mkdir(parents=True)
            (ag_conv / ".system_generated" / "tasks").mkdir(parents=True)

            codex_log = codex_day / "rollout-2026-12-16-01a27d41-ef68-7f41-ab9a-f42cb3f39310.jsonl"
            codex_log.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "session_meta",
                                "payload": {
                                    "id": "01a27d41-ef68-7f41-ab9a-f42cb3f39310",
                                    "cwd": "C:\\Users\\delig\\Documents\\Codex\\2026-12-16\\brainwire-lava-free-flight",
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "type": "response_item",
                                "payload": {
                                    "type": "custom_tool_call",
                                    "name": "exec",
                                    "input": "node --test server/tests/lava_sim.test.js",
                                },
                            }
                        ),
                    ]
                ),
                encoding="utf-8",
            )

            transcript = ag_conv / ".system_generated" / "logs" / "transcript.jsonl"
            transcript.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "USER_INPUT", "content": "[Goal] C:\\Users\\delig\\Desktop\\app dev\\ue-asset-atlas HUD 작업"}),
                        json.dumps(
                            {
                                "type": "GENERIC",
                                "status": "RUNNING",
                                "content": "Tool is running as a background task with task id: bgconv-4b2890de/task-202\nTask Description: codex exec resume",
                            }
                        ),
                    ]
                ),
                encoding="utf-8",
            )
            task_log = ag_conv / ".system_generated" / "tasks" / "task-202.log"
            task_log.write_text("Running lava air combat Phase 2\n", encoding="utf-8")

            now = time.time()
            os.utime(codex_log, (now - 3, now - 3))
            os.utime(transcript, (now - 120, now - 120))
            os.utime(task_log, (now - 2, now - 2))

            future_iso = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
            past_iso = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
            bbs_reg = root / "machine-registry-v1.json"
            bbs_reg.write_text(
                json.dumps(
                    {
                        "tasks": {
                            "t-live": {
                                "taskId": "bb-live-plaza",
                                "status": "active",
                                "canonicalRoot": "C:\\Users\\delig\\Desktop\\app dev\\brainwire-wt-3d",
                                "allowedPaths": ["public/games/plaza/world.js"],
                                "objective": "Plaza library entrance",
                                "owner": {"agentId": "codex", "sessionId": "auto-codex-plaza"},
                                "reservation": {"expiresAt": future_iso},
                                "updatedAt": datetime.now(timezone.utc).isoformat(),
                            },
                            "t-expired": {
                                "taskId": "bb-expired-old",
                                "status": "active",
                                "canonicalRoot": "C:\\Users\\delig\\Desktop\\app dev\\OldApp",
                                "allowedPaths": ["old.js"],
                                "objective": "Expired task",
                                "owner": {"agentId": "antigravity", "sessionId": "old-sess"},
                                "reservation": {"expiresAt": past_iso},
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            with _patched_paths(
                root / "state",
                root / "claude",
                ag_root,
                root / "shots",
                codex_dir=root / "codex",
                bbs_file=bbs_reg,
                enable_proc_scan=False,
            ):
                sessions = ai_pov_hud.collect_pov_sessions(now=now, limit=10)
                by_id = {s.session_id: s for s in sessions}
                self.assertIn("codex-01a27d41-ef68-7f41-ab9a-f42cb3f39310", by_id)
                self.assertTrue(by_id["codex-01a27d41-ef68-7f41-ab9a-f42cb3f39310"].active)
                self.assertEqual(by_id["codex-01a27d41-ef68-7f41-ab9a-f42cb3f39310"].project_name, "brainwire-lava-free-flight")

                # Old transcript mtime (120s) + fresh task-202.log (2s) MUST count as active
                self.assertIn("ag-bgconv-4b2890de", by_id)
                self.assertTrue(by_id["ag-bgconv-4b2890de"].active)
                self.assertIn("task-202", by_id["ag-bgconv-4b2890de"].title)

                # Live BBS task detected; expired BBS task excluded
                bbs_live = ai_pov_hud.collect_bbs_active_tasks(now=now)
                self.assertEqual([t["task_id"] for t in bbs_live], ["bb-live-plaza"])

                st = ai_pov_hud.cmd_status()
                self.assertIn("지금", st["bg_status_banner"])
                self.assertIn("프로젝트 진행중", st["bg_status_banner"])
                self.assertGreaterEqual(st["bg_active_count"], 2)

                hud = ai_pov_hud.AiPovHud(
                    pinned=True,
                    minimized=True,
                    preset="top-left",
                    watch_mode="multi",
                    enable_tray=False,
                    enable_mutex=False,
                )
                try:
                    hud.poll_once()
                    hud.root.update_idletasks()
                    self.assertEqual((hud.pos_x, hud.pos_y), (18, 44))
                    self.assertIn("지금", hud.compact_title_lbl.cget("text"))
                    self.assertIn("프로젝트 진행중", hud.compact_title_lbl.cget("text"))
                    self.assertIn("지금", hud.bg_banner_lbl.cget("text"))
                    self.assertIn("●", hud.live_lbl.cget("text"))
                    self.assertIn("진행중", hud.live_lbl.cget("text"))
                finally:
                    hud._cleanup_pid()
                    hud.root.destroy()


if __name__ == "__main__":
    unittest.main()
