import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { contractVersion, init, moduleId } from "../dist/modules/windows-side-panel.js";

const ROOT = path.resolve(import.meta.dirname, "..");

test("index.html mounts #windows-side-panel-root, links stylesheet, and exposes release fallback zip", () => {
  const html = fs.readFileSync(path.join(ROOT, "dist", "index.html"), "utf8");
  assert.match(html, /id="windows-side-panel-root"/);
  assert.match(html, /data-module-style="windows-side-panel"/);
  assert.match(html, /UE-Asset-Atlas-SidePanel-v\d+\.\d+\.\d+-Windows\.zip/);
});

test("windows-side-panel renders local control deck and cleans up listeners", async () => {
  assert.equal(contractVersion, 1);
  assert.equal(moduleId, "windows-side-panel");

  const listeners = new Map();
  const rootEl = {
    innerHTML: "",
    dataset: {
      releaseZip: "https://github.com/delight0517/ue-asset-atlas/releases/download/v1.0.0/UE-Asset-Atlas-SidePanel-v1.0.0-Windows.zip",
    },
    contains: () => true,
    addEventListener(type, fn) {
      listeners.set(type, fn);
    },
    removeEventListener(type, fn) {
      if (listeners.get(type) === fn) listeners.delete(type);
    },
  };

  const prevDoc = globalThis.document;
  globalThis.document = {
    getElementById(id) {
      return id === "windows-side-panel-root" ? rootEl : null;
    },
  };

  try {
    const instance = init({
      isLocalApp: true,
      fetchImpl: async url => {
        assert.match(url, /\/__api\/side_panel\/status$/);
        return {
          async json() {
            return {
              ok: true,
              guard_installed: true,
              guard_running: true,
              mode: "always_visible",
              side_autohide: false,
              edge: "right",
              registry_autohide: false,
              yasb_installed: true,
              yasb_running: true,
              mcp_installed: true,
              bundle_size_bytes: 124679,
              mcp_snippet: '{"mcpServers":{"yasb-focus-mcp":{"command":"python","args":["server.py"]}}}',
            };
          },
        };
      },
    });

    await new Promise(resolve => setTimeout(resolve, 15));

    assert.equal(instance.canReload(), true);
    assert.deepEqual(instance.snapshot(), { installYasb: true });
    assert.match(rootEl.innerHTML, /href="\/__api\/side_panel\/download"/);
    assert.match(rootEl.innerHTML, /data-wsp-edge="right"/);
    assert.match(rootEl.innerHTML, /Guard 실행중/);
    assert.match(rootEl.innerHTML, /YASB ON/);

    instance.dispose();
    assert.equal(listeners.size, 0);
  } finally {
    globalThis.document = prevDoc;
  }
});

test("windows-side-panel renders public website download mode safely", () => {
  const listeners = new Map();
  const rootEl = {
    innerHTML: "",
    dataset: {
      releaseZip: "https://github.com/delight0517/ue-asset-atlas/releases/download/v1.0.0/UE-Asset-Atlas-SidePanel-v1.0.0-Windows.zip",
    },
    contains: () => true,
    addEventListener(type, fn) {
      listeners.set(type, fn);
    },
    removeEventListener(type, fn) {
      if (listeners.get(type) === fn) listeners.delete(type);
    },
  };

  const prevDoc = globalThis.document;
  globalThis.document = {
    getElementById(id) {
      return id === "windows-side-panel-root" ? rootEl : null;
    },
  };

  try {
    const instance = init({ isLocalApp: false });
    assert.match(rootEl.innerHTML, /UE-Asset-Atlas-SidePanel-v1\.0\.0-Windows\.zip/);
    assert.doesNotMatch(rootEl.innerHTML, /wsp-install-local-btn/);
    instance.dispose();
    assert.equal(listeners.size, 0);
  } finally {
    globalThis.document = prevDoc;
  }
});
