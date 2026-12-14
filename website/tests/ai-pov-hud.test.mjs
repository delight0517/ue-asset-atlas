import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { setTimeout as delay } from "node:timers/promises";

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
    assert.ok(Array.isArray(data.windows));
    assert.equal(typeof data.window_count, "number");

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
