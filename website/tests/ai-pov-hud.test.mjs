import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { setTimeout as delay } from "node:timers/promises";
import {
  CCTV_IDLE_GRACE_MS,
  CctvSlotTracker,
  resolveCctvSlots,
  resolveIdleTiming,
} from "../dist/runtime/cctv-slots.js";

const websiteRoot = path.resolve(import.meta.dirname, "..");

test("Atlas Hub embeds AI POV Cam card and live control hooks", () => {
  const html = fs.readFileSync(path.join(websiteRoot, "dist", "index.html"), "utf8");
  const js = fs.readFileSync(path.join(websiteRoot, "dist", "app.js"), "utf8");
  const css = fs.readFileSync(path.join(websiteRoot, "dist", "styles.css"), "utf8");

  assert.match(html, /id="atlas-hub"/);
  assert.match(html, /id="ai-pov-cam-card"/);
  assert.match(html, /id="pov-cam-launch-btn"/);
  assert.match(html, /id="pov-cam-launch-multi-btn"/);
  assert.match(html, /id="pov-cam-mode-select"/);
  assert.match(html, /id="pov-cam-mode-multi-btn"/);
  assert.match(html, /id="pov-cam-mode-single-btn"/);
  assert.match(html, /id="pov-cam-mode-auto-btn"/);
  assert.match(html, /id="pov-cam-viewport-stack"/);
  assert.match(html, /id="pov-cam-cctv-grid"/);
  assert.match(html, /id="pov-cam-history-section"/);
  assert.match(html, /id="pov-cam-history-list"/);
  assert.match(html, /id="pov-cam-history-cleanup-btn"/);
  assert.match(html, /id="pov-cam-history-clear-btn"/);
  assert.match(html, /id="pov-cam-mode-badge"/);
  assert.match(html, /id="pov-cam-file-badge"/);
  assert.match(html, /id="pov-cam-pin-btn"/);
  assert.match(html, /id="pov-cam-minimize-btn"/);
  assert.match(html, /id="pov-cam-hide-btn"/);
  assert.match(html, /id="pov-cam-stop-btn"/);
  assert.match(html, /id="pov-cam-preset-select"/);
  assert.match(html, /id="pov-cam-sessions-list"/);
  assert.match(html, /id="pov-cam-window-count"/);
  assert.match(html, /id="pov-cam-preview-img"/);

  assert.match(js, /\/__api\/ai_pov_hud\/status/);
  assert.match(js, /\/__api\/ai_pov_hud\/launch/);
  assert.match(js, /\/__api\/ai_pov_hud\/launch_multi/);
  assert.match(js, /\/__api\/ai_pov_hud\/control/);
  assert.match(js, /\/__api\/ai_pov_hud\/stop/);
  assert.match(js, /\/__api\/ai_pov_hud\/preview/);
  assert.match(js, /\/__api\/ai_pov_hud\/history/);
  assert.match(js, /\/__api\/ai_pov_hud\/history_preview/);
  assert.match(js, /\/__api\/ai_pov_hud\/history_cleanup/);
  assert.match(js, /\/__api\/ai_pov_hud\/history_clear/);
  assert.match(js, /switchViewportPane/);
  assert.match(js, /swapPreviewImage/);
  assert.match(js, /ensureCctvTiles/);
  assert.match(js, /\/runtime\/cctv-slots\.js/);
  assert.match(js, /CctvSlotTracker/);
  assert.match(js, /removeAttribute\("src"\)/);
  assert.match(js, /lastCctvTileState/);
  assert.match(js, /lastCctvTilePill/);
  assert.match(js, /lastCctvImageMissPolls/);
  assert.match(js, /lastCctvImageSwapAt/);
  assert.match(js, /CCTV_IMAGE_COOLDOWN_MS/);
  assert.match(js, /IMAGE_LOSS_GRACE_POLLS/);
  assert.match(js, /createSessionRowEl/);
  assert.match(js, /patchSessionRowEl/);
  assert.doesNotMatch(js, /sessionsListEl\.innerHTML\s*=\s*visibleSessions/);
  assert.match(js, /viewportSwapTimer\s*=\s*setTimeout\(\(\)\s*=>\s*\{\s*viewportSwapTimer\s*=\s*0;/);
  assert.match(js, /lastSessionsKey/);
  assert.match(js, /pendingSrc/);
  assert.doesNotMatch(css, /opacity:\s*0\.28/);
  assert.doesNotMatch(css, /\.hub-pov-cctv-screen img\s*\{[^}]*transition:/);
  assert.match(css, /\.hub-pov-deck/);
  assert.match(css, /\.hub-pov-sessions/);
  assert.match(css, /\.hub-pov-session-row/);
  assert.match(css, /\.hub-pov-cctv-grid/);
  assert.match(css, /\.hub-pov-viewport-stack/);
  assert.match(css, /\.hub-pov-view-leaving/);
  assert.match(css, /\.hub-pov-view-visible/);
  assert.match(css, /\.hub-pov-history/);
});

test("dev_server serves /__api/ai_pov_hud/status and /control with multi-session schema", async () => {
  const child = spawn("python", [path.join(websiteRoot, "dev_server.py"), "--port", "0"], {
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  child.stdout.setEncoding("utf8").on("data", chunk => { output += chunk; });
  child.stderr.setEncoding("utf8").on("data", chunk => { output += chunk; });

  try {
    let port;
    for (let attempt = 0; attempt < 40 && !port; attempt++) {
      const match = output.match(/http:\/\/127\.0\.0\.1:(\d+)\/\?dev=1/);
      if (match) port = Number(match[1]);
      else await delay(50);
    }
    assert.ok(port, `dev_server failed to start; output=${output}`);

    const statusResp = await fetch(`http://127.0.0.1:${port}/__api/ai_pov_hud/status`);
    assert.equal(statusResp.status, 200);
    const data = await statusResp.json();
    assert.equal(data.ok, true);
    assert.equal(typeof data.running, "boolean");
    assert.equal(typeof data.active, "boolean");
    assert.ok(Array.isArray(data.watched_dirs));
    assert.ok(data.watched_dirs.length >= 2);
    assert.ok(Array.isArray(data.sessions));
    assert.ok(Array.isArray(data.cctv_slots));
    assert.equal(data.cctv_slots.length, 4);
    assert.equal(data.cctv_idle_grace_sec, 60);
    assert.ok(Array.isArray(data.windows));
    assert.equal(typeof data.window_count, "number");
    assert.equal(typeof data.bg_status_banner, "string");
    assert.equal(typeof data.bg_active_count, "number");
    assert.ok(Array.isArray(data.bbs_active_tasks));

    const badCtrlResp = await fetch(`http://127.0.0.1:${port}/__api/ai_pov_hud/control`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "invalid_action" }),
    });
    assert.equal(badCtrlResp.status, 400);

    const cfgResp = await fetch(`http://127.0.0.1:${port}/__api/ai_pov_hud/control`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "set_mode",
        session_id: "test-session-1",
        watch_mode: "single",
        target_session_id: "test-session-1",
        preset: "bottom-right",
      }),
    });
    assert.equal(cfgResp.status, 200);
    const cfgData = await cfgResp.json();
    assert.equal(cfgData.ok, true);
    assert.equal(cfgData.preset, "bottom-right");
    assert.equal(cfgData.watch_mode, "single");

    const histResp = await fetch(`http://127.0.0.1:${port}/__api/ai_pov_hud/history`);
    assert.equal(histResp.status, 200);
    const histData = await histResp.json();
    assert.equal(histData.ok, true);
    assert.ok(Array.isArray(histData.items));
    assert.equal(histData.retention_hours, 72);

    const cleanResp = await fetch(`http://127.0.0.1:${port}/__api/ai_pov_hud/history_cleanup`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    assert.equal(cleanResp.status, 200);
    const cleanData = await cleanResp.json();
    assert.equal(cleanData.ok, true);
    assert.equal(typeof cleanData.cleanup?.deleted_count, "number");

    const badImgResp = await fetch(`http://127.0.0.1:${port}/__api/ai_pov_hud/history_preview?id=..%2Fsecret`);
    assert.equal(badImgResp.status, 404);
  } finally {
    child.kill();
    await new Promise(resolve => child.once("close", resolve));
  }
});

test("CctvSlotTracker pins slot order and clears IDLE sessions after 60s grace without shifting", () => {
  const tracker = new CctvSlotTracker();
  const base = 1_700_000_000_000;

  // Initial placement: A (older active) + B (newer active) -> B in slot 0, A in slot 1
  const sA1 = { session_id: "sess-a", active: true, activity_mtime: (base - 5000) / 1000, title: "A" };
  const sB1 = { session_id: "sess-b", active: true, activity_mtime: (base - 1000) / 1000, title: "B" };
  let slots = tracker.update([sB1, sA1], base);
  assert.deepEqual(slots.map(s => s?.session_id || null), ["sess-b", "sess-a", null, null]);

  // sess-a gets a newer update than sess-b -> slot positions MUST remain pinned
  const sA2 = { session_id: "sess-a", active: true, activity_mtime: (base + 4000) / 1000, title: "A2" };
  slots = tracker.update([sA2, sB1], base + 5000);
  assert.deepEqual(slots.map(s => s?.session_id || null), ["sess-b", "sess-a", null, null]);

  // sess-b becomes IDLE at t = base + 19_000 (activity_mtime was base - 1s, + 20s activeWindow)
  // At t = base + 70_000 (idleElapsed = 51s <= 60s), sess-b stays in slot 0 with 9s grace remaining
  const sBIdle = { session_id: "sess-b", active: false, activity_mtime: (base - 1000) / 1000, title: "B" };
  const sA3 = { session_id: "sess-a", active: true, activity_mtime: (base + 68000) / 1000, title: "A3" };
  slots = tracker.update([sA3, sBIdle], base + 70_000);
  assert.equal(slots[0]?.session_id, "sess-b");
  assert.equal(slots[0]?.active, false);
  assert.equal(slots[0]?.graceRemainingMs, 9_000);
  assert.equal(slots[1]?.session_id, "sess-a");

  // Local tick at t = base + 80_000 (idleElapsed = 61s > 60s): slot 0 clears cleanly, sess-a stays in slot 1!
  slots = tracker.tick(base + 80_000);
  assert.deepEqual(slots.map(s => s?.session_id || null), [null, "sess-a", null, null]);

  // New sess-c fills the empty slot 0 without moving sess-a from slot 1
  const sC = { session_id: "sess-c", active: true, activity_mtime: (base + 82000) / 1000, title: "C" };
  slots = tracker.update([sC, sA3, sBIdle], base + 83_000);
  assert.deepEqual(slots.map(s => s?.session_id || null), ["sess-c", "sess-a", null, null]);
});

test("resolveCctvSlots handles fallback idle timing, reactivation, and full-grid LIVE preemption", () => {
  const t0 = 1_700_000_000_000;
  // Without activity_mtime/idle_since, resolveIdleTiming uses prevIdleSinceMs or nowMs
  const tFirst = resolveIdleTiming({ session_id: "x", active: false }, t0);
  assert.equal(tFirst.eligible, true);
  assert.equal(tFirst.graceRemainingMs, CCTV_IDLE_GRACE_MS);
  const tLater = resolveIdleTiming({ session_id: "x", active: false }, t0 + 61_000, {
    prevIdleSinceMs: tFirst.idleSinceMs,
  });
  assert.equal(tLater.eligible, false);

  // Full 4-slot grid with 2 LIVE + 2 IDLE -> incoming LIVE preempts longest-IDLE slot only
  const prev = [
    { session_id: "s0", active: true, activity_mtime: t0 / 1000 },
    { session_id: "s1", active: false, idleSinceMs: t0 - 10_000 },
    { session_id: "s2", active: false, idleSinceMs: t0 - 45_000 },
    { session_id: "s3", active: true, activity_mtime: t0 / 1000 },
  ];
  const incoming = [
    { session_id: "s0", active: true, activity_mtime: t0 / 1000 },
    { session_id: "s1", active: false, idle_since: (t0 - 10_000) / 1000 },
    { session_id: "s2", active: false, idle_since: (t0 - 45_000) / 1000 },
    { session_id: "s3", active: true, activity_mtime: t0 / 1000 },
    { session_id: "s4", active: true, activity_mtime: (t0 + 1000) / 1000 },
  ];
  const resolved = resolveCctvSlots(incoming, prev, t0 + 1000);
  assert.deepEqual(resolved.map(s => s?.session_id), ["s0", "s1", "s4", "s3"]);

  // Reactivating s1 clears its idle state and keeps it pinned in slot 1 even after t0 + 70s
  const reactivated = resolveCctvSlots(
    [{ session_id: "s1", active: true, activity_mtime: (t0 + 70_000) / 1000 }],
    resolved,
    t0 + 70_000
  );
  assert.equal(reactivated[1]?.session_id, "s1");
  assert.equal(reactivated[1]?.active, true);
});
