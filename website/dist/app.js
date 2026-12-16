import { ActivityTracker } from "/runtime/activity.js";
import { CctvSlotTracker } from "/runtime/cctv-slots.js";
import { HotReloadManager } from "/runtime/hot-reload.js";
import { Preferences } from "/runtime/preferences.js";

const recoveryKey = "asset-atlas:dev-recovery:v1";
const isDevRequested = new URLSearchParams(location.search).get("dev") === "1" && ["127.0.0.1", "localhost", "::1"].includes(location.hostname);
const statusNode = document.getElementById("module-update-status");
const activity = new ActivityTracker();
const preferences = new Preferences();
const context = Object.freeze({ activity, preferences });
let recovery = readRecovery();
let lastManifest = null;
let hmrServer = false;
let reloadScheduled = false;
let pollBusy = false;
const failedStyleHashes = new Set();

function readRecovery() {
  try { return JSON.parse(sessionStorage.getItem(recoveryKey) || "null"); }
  catch { return null; }
}

function storeRecovery(value) {
  try { sessionStorage.setItem(recoveryKey, JSON.stringify(value)); }
  catch { report("Session restore storage is unavailable; a full page reload may lose preview settings."); }
}

function clearRecovery() {
  try { sessionStorage.removeItem(recoveryKey); } catch { /* session storage is optional */ }
  recovery = null;
}

function report(message) {
  if (statusNode) {
    statusNode.hidden = false;
    statusNode.textContent = message;
    statusNode.title = message;
  }
}

async function fetchJson(path) {
  const response = await fetch(path, { cache: "no-store", credentials: "same-origin" });
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.json();
}

async function importFeature(definition, hash) {
  const source = new URL(definition.src, location.href);
  if (source.origin !== location.origin || !source.pathname.startsWith("/modules/")) throw new Error(`Feature source must be a same-origin module path: ${definition.src}`);
  source.searchParams.set("v", hash);
  return import(source.href);
}

const manager = new HotReloadManager({
  context,
  importFeature,
  canApply: () => !document.hidden && activity.isIdle,
  report,
  persistState: (id, state) => {
    const features = { ...(recovery?.features || {}), [id]: state };
    storeRecovery({ ...(recovery || {}), features });
  }
});

function shellState() {
  const active = document.activeElement;
  return {
    features: manager.snapshotAll(),
    scrollX: window.scrollX,
    scrollY: window.scrollY,
    focusId: active?.id || null,
    timestamp: Date.now()
  };
}

async function updateStyles(styles) {
  for (const style of styles || []) {
    const styleUrl = new URL(style.src, location.href);
    if (styleUrl.origin !== location.origin || !(styleUrl.pathname === "/styles.css" || styleUrl.pathname.startsWith("/modules/"))) {
      report(`Ignored style outside the local feature allowlist: ${style.src}`);
      continue;
    }
    const current = document.querySelector(`link[data-module-style="${CSS.escape(style.id)}"]`);
    if (!current || current.dataset.hash === style.hash) continue;
    if (failedStyleHashes.has(`${style.id}:${style.hash}`)) continue;
    const response = await fetch(style.src, { cache: "no-store", credentials: "same-origin" });
    if (!response.ok) { failedStyleHashes.add(`${style.id}:${style.hash}`); report(`Style update failed for ${style.id}; previous style remains active.`); continue; }
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.dataset.moduleStyle = style.id;
    link.dataset.hash = style.hash;
    styleUrl.searchParams.set("v", style.hash);
    link.href = styleUrl.href;
    const loaded = new Promise(resolve => {
      link.onload = () => resolve(true);
      link.onerror = () => resolve(false);
    });
    document.head.append(link);
    if (!await loaded) { link.remove(); failedStyleHashes.add(`${style.id}:${style.hash}`); report(`Style update failed for ${style.id}; previous style remains active.`); continue; }
    current.remove();
    report(`Live style update applied: ${style.id}.`);
  }
}

async function refreshModules(manifest) {
  if (!manager.canApplyFeatures()) return false;
  await updateStyles(manifest.styles);
  const result = await manager.apply(manifest);
  if (result.status === "updated") {
    clearRecovery();
    report(`Live update applied: ${result.changed.join(", ")}.`);
    return true;
  }
  return false;
}

function scheduleShellReload(manifest) {
  if (reloadScheduled || !manager.canApplyFeatures()) return false;
  reloadScheduled = true;
  storeRecovery(shellState());
  report("Core or page structure changed; saving preview state and reloading safely…");
  lastManifest = manifest;
  setTimeout(() => location.reload(), 120);
  return true;
}

async function pollForChanges() {
  if (!hmrServer || pollBusy || document.hidden) return;
  pollBusy = true;
  try {
    const manifest = await fetchJson("/__dev__/manifest");
    if (statusNode?.textContent.startsWith("Live update check failed;")) {
      statusNode.textContent = "LOCAL HOT RELOAD ON";
      statusNode.title = statusNode.textContent;
    }
    if (!lastManifest) { lastManifest = manifest; return; }
    if (manifest.shellHash !== lastManifest.shellHash) {
      if (scheduleShellReload(manifest)) return;
      report(`Core update waiting for a safe moment${activity.activeLabels.length ? ` (${activity.activeLabels.join(", ")})` : " (finish the current control interaction)"}.`);
      return;
    }
    const changed = JSON.stringify(manifest.modules.map(({ id, hash }) => [id, hash])) !== JSON.stringify(lastManifest.modules.map(({ id, hash }) => [id, hash])) || JSON.stringify(manifest.styles.map(({ id, hash }) => [id, hash])) !== JSON.stringify(lastManifest.styles.map(({ id, hash }) => [id, hash]));
    if (changed) {
      if (manager.canApplyFeatures()) {
        const applied = await refreshModules(manifest);
        if (applied) lastManifest = manifest;
        else if (manifest.styles.every(style => !style.hash || document.querySelector(`link[data-module-style="${CSS.escape(style.id)}"]`)?.dataset.hash === style.hash)) lastManifest = manifest;
      } else {
        report(`Feature update waiting for a safe moment${activity.activeLabels.length ? ` (${activity.activeLabels.join(", ")})` : " (finish the current control interaction)"}.`);
      }
    }
  } catch (error) {
    report(`Live update check failed; the current app remains active. ${error.message}`);
  } finally { pollBusy = false; }
}

async function boot() {
  let manifest = await fetchJson("/modules.json");
  if (isDevRequested) {
    try {
      const liveManifest = await fetchJson("/__dev__/manifest");
      if (liveManifest.dev) { manifest = liveManifest; lastManifest = liveManifest; hmrServer = true; }
    } catch { hmrServer = false; }
  }
  if (manifest.contractVersion !== 1 || !Array.isArray(manifest.modules)) throw new Error("Feature manifest contract mismatch.");
  const states = recovery?.features || {};
  for (const definition of manifest.modules) {
    try { await manager.register(definition, definition.hash, states[definition.id]); }
    catch (error) { report(`Feature ${definition.id} could not start; other features remain available. ${error.message}`); }
  }
  if (recovery) {
    window.scrollTo(recovery.scrollX || 0, recovery.scrollY || 0);
    if (recovery.focusId) document.getElementById(recovery.focusId)?.focus({ preventScroll: true });
    clearRecovery();
  }
  await updateStyles(manifest.styles);
  if (statusNode) {
    statusNode.hidden = false;
    statusNode.textContent = hmrServer ? "LOCAL HOT RELOAD ON" : "MODULES ACTIVE";
    statusNode.title = statusNode.textContent;
  }
  if (hmrServer) {
    setInterval(pollForChanges, 700);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) pollForChanges(); });
  }
}

boot().catch(error => {
  report(`App startup failed safely. ${error.message}`);
  console.error("UE Asset Atlas module boot failed", error);
});


// === Atlas Workspace Switcher & Router (Game Section vs AI Hub Section) ===
(() => {
  const WS_KEY = "atlas_workspace_mode";
  const tab3d = document.getElementById("ws-tab-3d");
  const tabHub = document.getElementById("ws-tab-hub");
  const hubSection = document.getElementById("atlas-hub");
  const gameSection = document.getElementById("atlas-game-section");
  const navGame = document.getElementById("nav-game");
  const navHub = document.getElementById("nav-hub");
  const mainEl = document.getElementById("top");
  if (!tab3d || !tabHub || !hubSection || !mainEl) return;

  const HUB_HASHES = new Set([
    "#hub",
    "#ai-hub",
    "#ai-hub-presentation",
    "#presentation-hub-root",
    "#ai-hub-vision",
    "#ai-pov-cam-card",
  ]);
  const GAME_HASHES = new Set([
    "#game",
    "#pipeline-studio",
    "#tutorial",
    "#side-panel",
    "#how",
    "#sharing",
    "#ai",
    "#setup",
    "#limits",
  ]);

  const setWorkspace = (mode, opts = {}) => {
    const isHub = mode === "hub";
    const hubWasHidden = hubSection.hidden;
    tab3d.classList.toggle("is-active", !isHub);
    tab3d.setAttribute("aria-selected", String(!isHub));
    tabHub.classList.toggle("is-active", isHub);
    tabHub.setAttribute("aria-selected", String(isHub));
    hubSection.hidden = !isHub;
    if (isHub && hubWasHidden) {
      hubSection.classList.remove("is-entering");
      void hubSection.offsetWidth;
      hubSection.classList.add("is-entering");
    } else if (!isHub) {
      hubSection.classList.remove("is-entering");
    }

    if (gameSection) {
      gameSection.hidden = isHub;
    } else {
      for (const child of mainEl.children) {
        if (child.id === "atlas-hub") continue;
        child.hidden = isHub;
      }
    }

    if (navGame) navGame.hidden = isHub;
    if (navHub) navHub.hidden = !isHub;
    if (document.body) {
      document.body.dataset.workspace = isHub ? "hub" : "game";
    }

    try {
      localStorage.setItem(WS_KEY, isHub ? "hub" : "3d-game");
    } catch {}

    if (opts.updateHash && globalThis.history?.replaceState) {
      const targetHash = isHub ? "#hub" : "#game";
      if (location.hash !== targetHash) {
        history.replaceState(null, "", targetHash);
      }
    }
  };

  window.__atlasSetWorkspace = setWorkspace;

  tab3d.addEventListener("click", () => setWorkspace("3d-game", { updateHash: true }));
  tabHub.addEventListener("click", () => setWorkspace("hub", { updateHash: true }));

  const routeFromLocation = () => {
    const params = new URLSearchParams(location.search);
    const secParam = (params.get("section") || params.get("ws") || "").toLowerCase();
    const h = (location.hash || "").toLowerCase();
    if (secParam === "hub" || secParam === "ai-hub" || HUB_HASHES.has(h)) {
      setWorkspace("hub");
      return true;
    }
    if (secParam === "game" || secParam === "3d-game" || GAME_HASHES.has(h)) {
      setWorkspace("3d-game");
      return true;
    }
    return false;
  };

  window.addEventListener("hashchange", routeFromLocation);

  document.querySelectorAll(".hub-copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.getAttribute("data-copy") || "";
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        const prev = btn.textContent;
        btn.textContent = "복사됨 ✓";
        setTimeout(() => { btn.textContent = prev; }, 1400);
      } catch {}
    });
  });

  if (!routeFromLocation()) {
    let saved = "3d-game";
    try { saved = localStorage.getItem(WS_KEY) || "3d-game"; } catch {}
    setWorkspace(saved === "hub" ? "hub" : "3d-game");
  }

  // === AI POV Cam (Atlas Hub live control, CCTV 2x2 multiview, 1h history & PiP preview) ===
  const povCard = document.getElementById("ai-pov-cam-card");
  if (povCard) {
    const statusPill = document.getElementById("pov-cam-status-pill");
    const sourceBadge = document.getElementById("pov-cam-source-badge");
    const viewportLabel = document.getElementById("pov-cam-viewport-label");
    const modeBadge = document.getElementById("pov-cam-mode-badge");
    const fileBadge = document.getElementById("pov-cam-file-badge");
    const titleEl = document.getElementById("pov-cam-title");
    const detailEl = document.getElementById("pov-cam-detail");
    const captionEl = document.getElementById("pov-cam-caption");
    const feedbackEl = document.getElementById("pov-cam-feedback");
    const singleStage = document.getElementById("pov-cam-single-stage");
    const cctvGrid = document.getElementById("pov-cam-cctv-grid");
    const previewImg = document.getElementById("pov-cam-preview-img");
    const placeholderEl = document.getElementById("pov-cam-placeholder");
    const launchBtn = document.getElementById("pov-cam-launch-btn");
    const launchMultiBtn = document.getElementById("pov-cam-launch-multi-btn");
    const modeSelect = document.getElementById("pov-cam-mode-select");
    const modeMultiBtn = document.getElementById("pov-cam-mode-multi-btn");
    const modeSingleBtn = document.getElementById("pov-cam-mode-single-btn");
    const modeAutoBtn = document.getElementById("pov-cam-mode-auto-btn");
    const pinBtn = document.getElementById("pov-cam-pin-btn");
    const minimizeBtn = document.getElementById("pov-cam-minimize-btn");
    const hideBtn = document.getElementById("pov-cam-hide-btn");
    const stopBtn = document.getElementById("pov-cam-stop-btn");
    const refreshBtn = document.getElementById("pov-cam-refresh-btn");
    const presetSelect = document.getElementById("pov-cam-preset-select");
    const windowCountEl = document.getElementById("pov-cam-window-count");
    const sessionsListEl = document.getElementById("pov-cam-sessions-list");
    const historyMetaEl = document.getElementById("pov-cam-history-meta");
    const historyListEl = document.getElementById("pov-cam-history-list");
    const historyScopeBtn = document.getElementById("pov-cam-history-scope-btn");
    const historyCleanupBtn = document.getElementById("pov-cam-history-cleanup-btn");
    const historyClearBtn = document.getElementById("pov-cam-history-clear-btn");
    const historyLiveBtn = document.getElementById("pov-cam-history-live-btn");

    const host = globalThis.location?.hostname || "";
    const isLocal = host === "127.0.0.1" || host === "localhost" || host === "::1";
    let lastImageKey = "";
    let lastCctvKey = "";
    const lastCctvTileState = ["", "", "", ""];
    const lastCctvTilePill = ["", "", "", ""];
    const lastCctvSessionIds = ["", "", "", ""];
    const lastCctvImageMissPolls = [0, 0, 0, 0];
    const lastCctvImageSwapAt = [0, 0, 0, 0];
    let lastSingleTargetSid = "";
    let lastSingleImageMissPolls = 0;
    let lastSingleImageSwapAt = 0;
    const CCTV_IMAGE_COOLDOWN_MS = 1500;
    const IMAGE_LOSS_GRACE_POLLS = 2;
    let lastSessionsKey = "";
    let lastHistoryItemsKey = "";
    let lastHistorySelectedId = "";
    let currentViewportMode = "";
    let viewportSwapTimer = 0;
    let selectedPreviewSession = "";
    let selectedHistoryEntry = null;
    let historyIncludeAll = false;
    let clearArmedUntil = 0;
    let clearArmTimer = 0;
    let uiModeOverride = "";
    let latestData = null;
    let latestHistoryPayload = null;
    let povBusy = false;
    let inflightControlCount = 0;
    const cctvTracker = new CctvSlotTracker();

    const setText = (el, value) => {
      if (!el) return;
      const next = String(value ?? "");
      if (el.textContent !== next) el.textContent = next;
    };

    const setHidden = (el, nextHidden) => {
      if (!el) return;
      const val = Boolean(nextHidden);
      if (el.hidden !== val) el.hidden = val;
    };

    const toggleClass = (el, cls, force) => {
      if (!el) return;
      const next = Boolean(force);
      if (el.classList.contains(cls) !== next) el.classList.toggle(cls, next);
    };

    const setAttr = (el, name, value) => {
      if (!el) return;
      const next = String(value ?? "");
      if (el.getAttribute(name) !== next) el.setAttribute(name, next);
    };

    const escapeHtml = (value) =>
      String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");

    const swapPreviewImage = (imgEl, nextSrc, onReady) => {
      if (!imgEl || !nextSrc) return;
      if (imgEl.dataset.currentSrc === nextSrc && imgEl.getAttribute("src")) {
        imgEl.classList.remove("is-swapping");
        onReady?.();
        return;
      }
      if (imgEl.dataset.pendingSrc === nextSrc) return;
      imgEl.dataset.pendingSrc = nextSrc;
      if (typeof Image !== "function") {
        delete imgEl.dataset.pendingSrc;
        imgEl.dataset.currentSrc = nextSrc;
        imgEl.classList.remove("is-swapping");
        imgEl.src = nextSrc;
        onReady?.();
        return;
      }
      const loader = new Image();
      const applyLoaded = () => {
        if (imgEl.dataset.pendingSrc !== nextSrc) return;
        delete imgEl.dataset.pendingSrc;
        imgEl.dataset.currentSrc = nextSrc;
        imgEl.classList.remove("is-swapping");
        imgEl.src = nextSrc;
        onReady?.();
      };
      const onError = () => {
        if (imgEl.dataset.pendingSrc === nextSrc) {
          delete imgEl.dataset.pendingSrc;
        }
        imgEl.classList.remove("is-swapping");
      };
      loader.addEventListener("load", applyLoaded, { once: true });
      loader.addEventListener("error", onError, { once: true });
      loader.src = nextSrc;
    };

    const switchViewportPane = (nextMode) => {
      if (!singleStage || !cctvGrid) return;
      const showEl = nextMode === "multi" ? cctvGrid : singleStage;
      const hideEl = nextMode === "multi" ? singleStage : cctvGrid;
      if (currentViewportMode === nextMode) {
        if (
          !viewportSwapTimer &&
          hideEl.hidden &&
          !showEl.hidden &&
          showEl.classList.contains("hub-pov-view-visible")
        ) {
          return;
        }
        clearTimeout(viewportSwapTimer);
        viewportSwapTimer = 0;
        hideEl.hidden = true;
        hideEl.classList.remove("hub-pov-view-leaving", "hub-pov-view-entering", "hub-pov-view-visible");
        showEl.hidden = false;
        showEl.classList.remove("hub-pov-view-leaving", "hub-pov-view-entering");
        showEl.classList.add("hub-pov-view-visible");
        return;
      }
      const isInitial = currentViewportMode === "";
      currentViewportMode = nextMode;
      clearTimeout(viewportSwapTimer);
      if (isInitial) {
        hideEl.hidden = true;
        hideEl.classList.remove("hub-pov-view-leaving", "hub-pov-view-entering", "hub-pov-view-visible");
        showEl.hidden = false;
        showEl.classList.remove("hub-pov-view-leaving", "hub-pov-view-entering");
        showEl.classList.add("hub-pov-view-visible");
        return;
      }
      hideEl.classList.remove("hub-pov-view-visible", "hub-pov-view-entering");
      hideEl.classList.add("hub-pov-view-leaving");
      viewportSwapTimer = setTimeout(() => {
        viewportSwapTimer = 0;
        hideEl.hidden = true;
        hideEl.classList.remove("hub-pov-view-leaving");
        showEl.hidden = false;
        showEl.classList.remove("hub-pov-view-leaving", "hub-pov-view-visible");
        showEl.classList.add("hub-pov-view-entering");
        void showEl.offsetWidth;
        requestAnimationFrame(() => {
          showEl.classList.remove("hub-pov-view-entering");
          showEl.classList.add("hub-pov-view-visible");
        });
      }, 130);
    };

    const ensureCctvTiles = () => {
      if (!cctvGrid || cctvGrid.dataset.hydrated === "1") return;
      cctvGrid.dataset.hydrated = "1";
      cctvGrid.innerHTML = [0, 1, 2, 3]
        .map(
          (idx) => `
          <div class="hub-pov-cctv-tile is-empty" data-slot-idx="${idx}">
            <div class="hub-pov-cctv-head">
              <span class="hub-pov-cctv-ch">CAM 0${idx + 1}</span>
              <span class="hub-pov-pill">○ 대기 슬롯</span>
              <button class="button button-quiet hub-pov-cctv-lock" type="button" data-pov-action="lock" data-session-id="" hidden>🔒 크게</button>
            </div>
            <div class="hub-pov-cctv-screen">
              <img alt="실시간 AI 시야" hidden>
              <span class="hub-pov-cctv-wait">감지된 AI 세션 없음</span>
            </div>
            <div class="hub-pov-cctv-foot">
              <strong>대기 슬롯</strong>
              <small>새 Claude / Antigravity 작업 대기</small>
            </div>
          </div>`
        )
        .join("");
    };

    const renderCctvGrid = (slots, options = {}) => {
      if (!cctvGrid) return;
      ensureCctvTiles();
      const fromPoll = Boolean(options?.fromPoll);
      const nowMs = Date.now();
      const list = Array.isArray(slots) ? slots.slice(0, 4) : [];
      while (list.length < 4) list.push(null);
      const key = list
        .map((s) => {
          if (!s) return "empty";
          const remSec = s.active ? "live" : Math.max(0, Math.ceil((s.graceRemainingMs ?? 0) / 1000));
          return `${s.session_id}:${remSec}:${s.image_available ? 1 : 0}:${s.image_id || s.image_updated_at || ""}:${s.title || ""}`;
        })
        .join("|");
      if (!fromPoll && key === lastCctvKey && cctvGrid.children.length === 4) return;
      let anyDeferredImage = false;

      const tileEls = Array.from(cctvGrid.querySelectorAll(".hub-pov-cctv-tile"));
      for (let idx = 0; idx < 4; idx++) {
        const tile = tileEls[idx];
        if (!tile) continue;
        const sess = list[idx];
        const ch = `CAM 0${idx + 1}`;
        const chEl = tile.querySelector(".hub-pov-cctv-ch");
        const pillEl = tile.querySelector(".hub-pov-pill");
        const lockEl = tile.querySelector(".hub-pov-cctv-lock");
        const imgEl = tile.querySelector(".hub-pov-cctv-screen img");
        const waitEl = tile.querySelector(".hub-pov-cctv-wait");
        const footStrong = tile.querySelector(".hub-pov-cctv-foot strong");
        const footSmall = tile.querySelector(".hub-pov-cctv-foot small");

        if (!sess) {
          lastCctvSessionIds[idx] = "";
          lastCctvImageMissPolls[idx] = 0;
          lastCctvImageSwapAt[idx] = 0;
          if (lastCctvTileState[idx] !== "empty") {
            lastCctvTileState[idx] = "empty";
            tile.classList.add("is-empty");
            tile.classList.remove("is-live");
            tile.removeAttribute("data-pov-action");
            tile.setAttribute("data-session-id", "");
            tile.title = "";
            setText(chEl, ch);
            if (lockEl) {
              setHidden(lockEl, true);
              lockEl.setAttribute("data-session-id", "");
            }
            if (imgEl) {
              setHidden(imgEl, true);
              delete imgEl.dataset.pendingSrc;
              imgEl.dataset.currentSrc = "";
              imgEl.removeAttribute("src");
            }
            if (waitEl) {
              setHidden(waitEl, false);
              setText(waitEl, "감지된 AI 세션 없음");
            }
            setText(footStrong, "대기 슬롯");
            setText(footSmall, "새 Claude / Antigravity 작업 대기");
          }
          if (lastCctvTilePill[idx] !== "empty") {
            lastCctvTilePill[idx] = "empty";
            if (pillEl) {
              setText(pillEl, "○ 대기 슬롯");
              pillEl.classList.remove("is-live");
            }
          }
          continue;
        }

        const slotSessionChanged = lastCctvSessionIds[idx] !== sess.session_id;
        if (slotSessionChanged) {
          lastCctvSessionIds[idx] = sess.session_id;
          lastCctvImageMissPolls[idx] = 0;
          lastCctvImageSwapAt[idx] = 0;
        }

        const rawSrc = String(sess.source || "AI").toUpperCase();
        const src = rawSrc === "ANTIGRAVITY" ? "AG" : rawSrc;
        const lbl = sess.label || sess.session_id;
        const fname = sess.file_name || "";
        const title = sess.title || "";
        const remSec = Math.max(0, Math.ceil((sess.graceRemainingMs ?? 0) / 1000));
        const pillText = sess.active ? "● LIVE" : `○ IDLE · ${remSec}s`;
        const pillKey = `${sess.active ? 1 : 0}:${pillText}`;
        if (lastCctvTilePill[idx] !== pillKey) {
          lastCctvTilePill[idx] = pillKey;
          toggleClass(tile, "is-live", sess.active);
          if (pillEl) {
            setText(pillEl, pillText);
            toggleClass(pillEl, "is-live", sess.active);
          }
        }

        const imgToken = sess.image_available && isLocal ? String(sess.image_id || sess.image_updated_at || idx) : "";
        const structKey = `${sess.session_id}:${src}:${lbl}:${fname}:${title}:${sess.image_available ? 1 : 0}:${imgToken}`;
        if (lastCctvTileState[idx] === structKey) continue;

        tile.classList.remove("is-empty");
        toggleClass(tile, "is-live", sess.active);
        setAttr(tile, "data-pov-action", "lock");
        setAttr(tile, "data-session-id", sess.session_id);
        if (tile.title !== "클릭해 이 화면만 크게 고정") tile.title = "클릭해 이 화면만 크게 고정";

        setText(chEl, `${ch} · ${src}`);
        if (lockEl) {
          setHidden(lockEl, false);
          setAttr(lockEl, "data-session-id", sess.session_id);
        }
        setText(footStrong, lbl);
        setText(footSmall, `${fname ? `[${fname}] ` : ""}${title}`);

        let tileCommitted = true;
        if (sess.image_available && isLocal && imgEl) {
          lastCctvImageMissPolls[idx] = 0;
          const nextUrl = `/__api/ai_pov_hud/preview?session_id=${encodeURIComponent(sess.session_id)}&v=${encodeURIComponent(imgToken)}`;
          if (imgEl.alt !== `${lbl} 실시간 시야`) imgEl.alt = `${lbl} 실시간 시야`;
          const alreadyShowing = Boolean(imgEl.dataset.currentSrc && imgEl.getAttribute("src") && !imgEl.hidden);
          const srcChanged = imgEl.dataset.currentSrc !== nextUrl;
          const withinCooldown =
            alreadyShowing && !slotSessionChanged && srcChanged && (nowMs - lastCctvImageSwapAt[idx]) < CCTV_IMAGE_COOLDOWN_MS;
          if (withinCooldown) {
            tileCommitted = false;
            anyDeferredImage = true;
          } else {
            if (srcChanged) lastCctvImageSwapAt[idx] = nowMs;
            swapPreviewImage(imgEl, nextUrl, () => {
              if (lastCctvSessionIds[idx] !== sess.session_id) return;
              setHidden(imgEl, false);
              setHidden(waitEl, true);
            });
          }
        } else {
          const alreadyShowing = Boolean(imgEl && imgEl.dataset.currentSrc && imgEl.getAttribute("src") && !imgEl.hidden);
          let holdExisting = false;
          if (alreadyShowing && !slotSessionChanged) {
            if (fromPoll) lastCctvImageMissPolls[idx] += 1;
            holdExisting = lastCctvImageMissPolls[idx] <= IMAGE_LOSS_GRACE_POLLS;
          }
          if (holdExisting) {
            tileCommitted = false;
            anyDeferredImage = true;
          } else {
            if (imgEl) {
              setHidden(imgEl, true);
              delete imgEl.dataset.pendingSrc;
              imgEl.dataset.currentSrc = "";
              imgEl.removeAttribute("src");
            }
            if (waitEl) {
              setHidden(waitEl, false);
              const activeWaitText =
                sess.active && (sess.project_name || sess.title)
                  ? `⚙️ ${sess.project_name || lbl} 진행중`
                  : "👁️ 시각 입력 대기 중";
              setText(waitEl, activeWaitText);
            }
          }
        }
        if (tileCommitted) {
          lastCctvTileState[idx] = structKey;
        }
      }
      lastCctvKey = anyDeferredImage ? "" : key;
    };

    const renderHistoryTimeline = (data, explicitHist) => {
      const hist = explicitHist || latestHistoryPayload;
      const items = Array.isArray(hist?.items)
        ? hist.items
        : Array.isArray(data?.history_items)
          ? data.history_items
          : [];
      const summary = hist || data?.history_summary || {};
      const recent1h = Number(summary.recent_1h_count ?? items.filter((it) => it.in_1h_window !== false).length ?? 0);
      const totalCnt = Number(summary.total_count ?? items.length ?? 0);
      const totalMb = (Number(summary.total_bytes ?? 0) / (1024 * 1024)).toFixed(2);
      const retHours = Number(summary.retention_hours ?? 72);

      setText(historyMetaEl, `최근 1시간 ${recent1h}장 · 보관 ${totalCnt}장 (${totalMb} MB) · ${retHours}시간 경과 시 자동 전체 삭제`);
      if (historyScopeBtn) {
        setText(historyScopeBtn, historyIncludeAll ? "🕒 최근 1시간만 보기" : "📅 전체 보관(72h) 보기");
        toggleClass(historyScopeBtn, "is-active", historyIncludeAll);
      }
      if (!historyListEl) return;
      const selId = selectedHistoryEntry?.id || "";
      const itemsKey = `${historyIncludeAll ? "all" : "1h"}:${items
        .slice(0, 48)
        .map((it) => it.id)
        .join(",")}`;
      if (itemsKey === lastHistoryItemsKey && historyListEl.querySelectorAll(".hub-pov-history-card").length > 0) {
        if (selId !== lastHistorySelectedId) {
          lastHistorySelectedId = selId;
          historyListEl.querySelectorAll(".hub-pov-history-card").forEach((card) => {
            card.classList.toggle("is-selected", card.getAttribute("data-history-id") === selId);
          });
        }
        return;
      }
      if (itemsKey === lastHistoryItemsKey && selId === lastHistorySelectedId) return;
      lastHistoryItemsKey = itemsKey;
      lastHistorySelectedId = selId;

      if (items.length === 0) {
        historyListEl.innerHTML = `<small class="hub-pov-empty">${
          historyIncludeAll
            ? "보관된 스샷 히스토리가 없습니다."
            : "지난 1시간 내 새로 감지된 AI 스크린샷이 아직 없습니다. AI가 화면을 보면 저용량(640×360 WebP)으로 자동 저장됩니다."
        }</small>`;
        return;
      }

      historyListEl.innerHTML = items
        .slice(0, 48)
        .map((item) => {
          const id = escapeHtml(item.id);
          const rawSrc = String(item.source || "AI").toUpperCase();
          const src = escapeHtml(rawSrc === "ANTIGRAVITY" ? "AG" : rawSrc);
          const tlabel = escapeHtml(item.time_label || "");
          const rel = escapeHtml(item.relative_label || "");
          const kb = Math.max(1, Math.round(Number(item.bytes || 0) / 1024));
          const title = escapeHtml(item.title || item.label || "");
          const isSel = selId === item.id;
          const imgSrc = isLocal ? `/__api/ai_pov_hud/history_preview?id=${encodeURIComponent(item.id)}` : "";
          return `
            <button class="hub-pov-history-card${isSel ? " is-selected" : ""}" type="button" data-history-id="${id}" title="${title} (${item.orig_dimensions || ""} → ${item.thumb_dimensions || ""})">
              <div class="hub-pov-history-thumb">
                ${imgSrc ? `<img src="${imgSrc}" alt="${tlabel} ${src}" loading="lazy">` : `<span>${src}</span>`}
                <span class="hub-pov-history-time">${tlabel}</span>
              </div>
              <div class="hub-pov-history-info">
                <span class="hub-pov-source">${src}</span>
                <small>${rel} · ${kb}KB</small>
              </div>
            </button>`;
        })
        .join("");
    };

    const createSessionRowEl = () => {
      const row = document.createElement("div");
      row.className = "hub-pov-session-row";
      row.innerHTML = `
        <div class="hub-pov-session-main" data-pov-action="preview" data-session-id="" title="클릭해 이 세션의 최근 화면 미리보기">
          <div class="hub-pov-session-badges">
            <span class="hub-pov-source"></span>
            <span class="hub-pov-pill" data-role="live-pill"></span>
            <span class="hub-pov-pill" data-role="win-pill"></span>
            <code class="hub-pov-file-chip" hidden></code>
          </div>
          <strong class="hub-pov-session-label"></strong>
          <small class="hub-pov-session-title"></small>
        </div>
        <div class="hub-pov-session-controls">
          <button class="button button-quiet hub-pov-mini-btn" type="button" data-pov-action="lock" data-session-id=""></button>
          <button class="button button-quiet hub-pov-mini-btn" type="button" data-role="launch-btn" data-pov-action="launch" data-session-id=""></button>
          <button class="button button-quiet hub-pov-mini-btn" type="button" data-role="min-btn" data-pov-action="minimize" data-session-id="" hidden></button>
          <select class="hub-pov-mini-select" aria-label="창 배치 위치" data-pov-preset-session="">
            <option value="cascade">나란히</option>
            <option value="bottom-left">↙ 좌하</option>
            <option value="bottom-right">↘ 우하</option>
            <option value="top-left">↖ 좌상</option>
            <option value="top-right">↗ 우상</option>
          </select>
          <button class="button button-quiet hub-pov-mini-btn" type="button" data-role="stop-btn" data-pov-action="stop" data-session-id="" hidden>⏹️ 닫기</button>
        </div>`;
      return row;
    };

    const patchSessionRowEl = (row, sess, isLockedMain, isSel) => {
      const sid = String(sess.session_id || "");
      const source = String(sess.source || "AI").toUpperCase();
      const label = String(sess.label || sid);
      const fileName = String(sess.file_name || "");
      const title = String(sess.title || "");

      toggleClass(row, "is-selected", isSel);
      setAttr(row, "data-session-id", sid);

      const mainEl = row.querySelector(".hub-pov-session-main");
      setAttr(mainEl, "data-session-id", sid);

      const srcEl = row.querySelector(".hub-pov-source");
      setText(srcEl, source);

      const liveEl = row.querySelector("[data-role='live-pill']");
      if (liveEl) {
        setText(liveEl, sess.active ? "● LIVE" : "○ IDLE");
        toggleClass(liveEl, "is-live", sess.active);
      }

      const winEl = row.querySelector("[data-role='win-pill']");
      if (winEl) {
        let winTxt = "미실행";
        let isWarn = false;
        let isRunning = false;
        if (sess.running) {
          if (sess.hidden) {
            winTxt = `트레이 숨김 (PID ${sess.pid ?? "?"})`;
            isWarn = true;
          } else if (sess.minimized) {
            winTxt = `컴팩트 바 (PID ${sess.pid ?? "?"})`;
            isRunning = true;
          } else {
            winTxt = `창 열림 (PID ${sess.pid ?? "?"})`;
            isRunning = true;
          }
        }
        setText(winEl, winTxt);
        toggleClass(winEl, "is-warn", isWarn);
        toggleClass(winEl, "is-running", isRunning);
      }

      const chipEl = row.querySelector(".hub-pov-file-chip");
      if (chipEl) {
        setHidden(chipEl, !fileName);
        if (fileName) setText(chipEl, `📄 ${fileName}`);
      }

      setText(row.querySelector(".hub-pov-session-label"), label);
      setText(row.querySelector(".hub-pov-session-title"), title);

      const lockBtn = row.querySelector("[data-pov-action='lock']");
      if (lockBtn) {
        setAttr(lockBtn, "data-session-id", sid);
        setText(lockBtn, isLockedMain ? "🔒 고정중" : "🔒 이것만 보기");
        toggleClass(lockBtn, "button-primary", isLockedMain);
        toggleClass(lockBtn, "button-quiet", !isLockedMain);
      }

      const launchBtnEl = row.querySelector("[data-role='launch-btn']");
      if (launchBtnEl) {
        setAttr(launchBtnEl, "data-session-id", sid);
        const action = !sess.running ? "launch" : sess.hidden ? "show" : "hide";
        const text = !sess.running ? "🪟 독립 창" : sess.hidden ? "👁️ 재열기" : "▽ 숨김";
        const primary = Boolean(sess.running && sess.hidden);
        setAttr(launchBtnEl, "data-pov-action", action);
        setText(launchBtnEl, text);
        toggleClass(launchBtnEl, "button-primary", primary);
        toggleClass(launchBtnEl, "button-quiet", !primary);
      }

      const minBtnEl = row.querySelector("[data-role='min-btn']");
      if (minBtnEl) {
        setHidden(minBtnEl, !sess.running);
        if (sess.running) {
          setAttr(minBtnEl, "data-session-id", sid);
          setAttr(minBtnEl, "data-pov-action", sess.minimized ? "restore" : "minimize");
          setText(minBtnEl, sess.minimized ? "▢ 복원" : "— 최소화");
        }
      }

      const selEl = row.querySelector("select.hub-pov-mini-select");
      if (selEl) {
        setAttr(selEl, "data-pov-preset-session", sid);
        setAttr(selEl, "aria-label", `${label} 창 배치 위치`);
        const presetVal = String(sess.preset || "cascade");
        if (selEl.value !== presetVal && document.activeElement !== selEl) {
          selEl.value = presetVal;
        }
      }

      const stopBtnEl = row.querySelector("[data-role='stop-btn']");
      if (stopBtnEl) {
        setHidden(stopBtnEl, !sess.running);
        if (sess.running) setAttr(stopBtnEl, "data-session-id", sid);
      }
    };

    const renderSessionRows = (sessions, windowsCount) => {
      if (windowCountEl) {
        const activeCount = Array.isArray(sessions) ? sessions.filter((s) => s.active).length : 0;
        setText(windowCountEl, `활성 ${activeCount} · 열린 창 ${windowsCount ?? 0}개`);
      }
      if (!sessionsListEl) return;
      if (!Array.isArray(sessions) || sessions.length === 0) {
        if (lastSessionsKey !== "empty" || !sessionsListEl.querySelector(".hub-pov-empty")) {
          lastSessionsKey = "empty";
          sessionsListEl.innerHTML = `<small class="hub-pov-empty">감지된 Claude/Antigravity/Codex/BBS 세션이 아직 없습니다.</small>`;
        }
        return;
      }
      const activeEl = document.activeElement;
      if (activeEl && sessionsListEl.contains(activeEl) && activeEl.tagName === "SELECT") {
        return;
      }

      const visibleSessions = sessions.slice(0, 8);
      const nextSessionsKey = visibleSessions
        .map((sess) => {
          const isLockedMain =
            latestData?.watch_mode === "single" && latestData?.target_session_id === sess.session_id;
          const isSel = selectedPreviewSession === sess.session_id || isLockedMain;
          return [
            sess.session_id,
            sess.active ? 1 : 0,
            sess.running ? 1 : 0,
            sess.pid ?? "",
            sess.hidden ? 1 : 0,
            sess.minimized ? 1 : 0,
            sess.preset || "cascade",
            sess.label || "",
            sess.file_name || "",
            sess.title || "",
            isLockedMain ? 1 : 0,
            isSel ? 1 : 0,
          ].join(":");
        })
        .join("|");
      if (nextSessionsKey === lastSessionsKey && sessionsListEl.querySelectorAll(".hub-pov-session-row").length === visibleSessions.length) {
        return;
      }
      lastSessionsKey = nextSessionsKey;

      const emptyNode = sessionsListEl.querySelector(".hub-pov-empty");
      if (emptyNode) emptyNode.remove();

      const existingRows = Array.from(sessionsListEl.querySelectorAll(":scope > .hub-pov-session-row"));
      while (existingRows.length > visibleSessions.length) {
        existingRows.pop()?.remove();
      }
      for (let idx = 0; idx < visibleSessions.length; idx++) {
        const sess = visibleSessions[idx];
        const isLockedMain =
          latestData?.watch_mode === "single" && latestData?.target_session_id === sess.session_id;
        const isSel = selectedPreviewSession === sess.session_id || isLockedMain;
        let row = existingRows[idx];
        if (!row) {
          row = createSessionRowEl();
          sessionsListEl.appendChild(row);
        }
        patchSessionRowEl(row, sess, isLockedMain, isSel);
      }
    };

    const renderPovState = (data) => {
      if (!data || !data.ok) return;
      latestData = data;
      const effectiveMode = uiModeOverride || data.watch_mode || "auto";
      if (statusPill) {
        if (data.running) {
          const modeLabel = data.hidden ? "숨김" : data.minimized ? "컴팩트" : "실행중";
          setText(statusPill, `● HUD ${modeLabel} (PID ${data.pid ?? "?"})`);
        } else {
          setText(statusPill, "○ HUD 대기 (미실행)");
        }
      }
      if (minimizeBtn) {
        setText(minimizeBtn, data.minimized ? "▢ 전체 복원" : "— 최소화 / 복원");
        toggleClass(minimizeBtn, "button-primary", data.minimized);
        toggleClass(minimizeBtn, "button-quiet", !data.minimized);
      }
      if (hideBtn) {
        setText(hideBtn, data.hidden ? "👁️ 트레이 재열기" : "▽ 트레이로 숨김");
        toggleClass(hideBtn, "button-primary", data.hidden);
        toggleClass(hideBtn, "button-quiet", !data.hidden);
      }
      if (pinBtn) {
        setText(pinBtn, data.pinned ? "📌 고정 해제" : "📌 고정 띄우기");
        toggleClass(pinBtn, "button-primary", data.pinned);
        toggleClass(pinBtn, "button-quiet", !data.pinned);
      }
      if (
        presetSelect &&
        data.preset &&
        ["bottom-left", "bottom-right", "top-left", "top-right", "cascade"].includes(data.preset) &&
        presetSelect.value !== data.preset &&
        document.activeElement !== presetSelect
      ) {
        presetSelect.value = data.preset;
      }
      if (
        modeSelect &&
        ["single", "multi", "auto"].includes(effectiveMode) &&
        modeSelect.value !== effectiveMode &&
        document.activeElement !== modeSelect
      ) {
        modeSelect.value = effectiveMode;
      }
      for (const [mval, mbtn] of [
        ["multi", modeMultiBtn],
        ["single", modeSingleBtn],
        ["auto", modeAutoBtn],
      ]) {
        if (!mbtn) continue;
        const on = effectiveMode === mval;
        toggleClass(mbtn, "is-active", on);
        if (mbtn.getAttribute("aria-pressed") !== String(on)) {
          mbtn.setAttribute("aria-pressed", String(on));
        }
      }
      if (modeBadge) {
        const modeTextMap = {
          single: "🔒 단일 고정",
          multi: "🎬 CCTV 2x2 멀티뷰",
          auto: "🔄 최신 자동",
        };
        setText(modeBadge, modeTextMap[effectiveMode] || "🔄 최신 자동");
      }

      const sessions = Array.isArray(data.sessions) ? data.sessions : [];
      const cctvSlots = cctvTracker.update(data, Date.now());
      const activePreviewTarget = selectedPreviewSession
        ? sessions.find((s) => s.session_id === selectedPreviewSession) || data
        : data;

      if (fileBadge) {
        const lbl = activePreviewTarget.label || activePreviewTarget.source || "대기 중";
        const fname = activePreviewTarget.file_name || "";
        setText(fileBadge, fname ? `📄 ${lbl} [${fname}]` : `📄 ${lbl}`);
      }

      const showHistoryFrame = Boolean(selectedHistoryEntry);
      const showCctvWall = !showHistoryFrame && effectiveMode === "multi";

      setHidden(historyLiveBtn, !showHistoryFrame);

      if (showHistoryFrame) {
        setText(viewportLabel, "HISTORY SNAPSHOT");
        setText(sourceBadge, `${String(selectedHistoryEntry.source || "AI").toUpperCase()} · ${selectedHistoryEntry.time_label || ""}`);
        setText(titleEl, `🕒 ${selectedHistoryEntry.title || selectedHistoryEntry.label || "저장된 스샷"}`);
        setText(detailEl, `저장 해상도 ${selectedHistoryEntry.thumb_dimensions || ""} (원본 ${selectedHistoryEntry.orig_dimensions || ""}) · ${selectedHistoryEntry.relative_label || ""}`);
        setText(captionEl, `🕒 히스토리 열람 중 · [🔴 라이브 복귀]를 누르면 실시간으로 돌아갑니다.`);
        switchViewportPane("single");
        if (previewImg && placeholderEl && isLocal) {
          const hKey = `hist:${selectedHistoryEntry.id}`;
          if (hKey !== lastImageKey) {
            lastImageKey = hKey;
            swapPreviewImage(
              previewImg,
              `/__api/ai_pov_hud/history_preview?id=${encodeURIComponent(selectedHistoryEntry.id)}`,
              () => {
                setHidden(previewImg, false);
                setHidden(placeholderEl, true);
              }
            );
          } else if (previewImg.dataset.currentSrc) {
            setHidden(previewImg, false);
            setHidden(placeholderEl, true);
          }
        }
      } else if (showCctvWall) {
        const slottedActive = cctvSlots.filter(Boolean);
        const liveCount = Math.max(Number(data.bg_active_count || 0), slottedActive.filter((s) => s.active).length);
        const bgBanner = String(data.bg_status_banner || "").trim();
        const bgDetail = String(data.bg_status_detail || "").trim();
        setText(viewportLabel, "CCTV 2x2 LIVE");
        setText(sourceBadge, `MULTI · ${liveCount} LIVE`);
        setText(
          titleEl,
          bgBanner && liveCount > 0
            ? `🎬 ${bgBanner} (활성 ${liveCount}개)`
            : `🎬 CCTV 2x2 멀티뷰 · 활성 ${liveCount}개 / 연결 ${slottedActive.length}개`
        );
        setText(
          detailEl,
          bgDetail && liveCount > 0
            ? `${bgDetail} · 4개 카메라 슬롯 고정 (IDLE 60s 후 자동 해제)`
            : "4개 카메라 타일 슬롯 고정 · IDLE 종료 60초 후 마지막 화면 자동 제거 (히스토리 유지)"
        );
        setText(captionEl, "🎬 CCTV 멀티뷰 슬롯 고정 · 각 타일 클릭 시 단일 고정 전환");
        renderCctvGrid(cctvSlots, { fromPoll: true });
        switchViewportPane("multi");
      } else {
        setText(viewportLabel, "POV PREVIEW");
        switchViewportPane("single");
        const stateTag = activePreviewTarget.active ? "LIVE" : "IDLE";
        setText(sourceBadge, `${String(activePreviewTarget.source || "IDLE").toUpperCase()} · ${stateTag}`);
        setText(titleEl, activePreviewTarget.title || "AI POV 대기 중");
        setText(detailEl, activePreviewTarget.detail || "");
        const dims = activePreviewTarget.image_dimensions ? ` (${activePreviewTarget.image_dimensions})` : "";
        setText(
          captionEl,
          activePreviewTarget.image_label
            ? `👁️ ${activePreviewTarget.image_label}${dims}`
            : activePreviewTarget.image_available
              ? "👁️ 최근 캡처 캐시 표시 중"
              : "캡처 소스: 없음"
        );
        if (previewImg && placeholderEl) {
          const singleSid = String(selectedPreviewSession || activePreviewTarget.session_id || "auto");
          const singleChanged = singleSid !== lastSingleTargetSid;
          if (singleChanged) {
            lastSingleTargetSid = singleSid;
            lastSingleImageMissPolls = 0;
            lastSingleImageSwapAt = 0;
          }
          if (activePreviewTarget.image_available && isLocal) {
            lastSingleImageMissPolls = 0;
            const nextKey = `${selectedPreviewSession || "auto"}:${activePreviewTarget.image_id || activePreviewTarget.image_updated_at || "cached"}`;
            const nowMs = Date.now();
            const alreadyShowing = Boolean(previewImg.dataset.currentSrc && previewImg.getAttribute("src") && !previewImg.hidden);
            const withinCooldown =
              alreadyShowing && !singleChanged && nextKey !== lastImageKey && (nowMs - lastSingleImageSwapAt) < CCTV_IMAGE_COOLDOWN_MS;
            if (!withinCooldown && nextKey !== lastImageKey) {
              lastImageKey = nextKey;
              lastSingleImageSwapAt = nowMs;
              const qs = new URLSearchParams({ v: String(activePreviewTarget.image_id || activePreviewTarget.image_updated_at || "cached") });
              if (selectedPreviewSession) qs.set("session_id", selectedPreviewSession);
              swapPreviewImage(previewImg, `/__api/ai_pov_hud/preview?${qs.toString()}`, () => {
                setHidden(previewImg, false);
                setHidden(placeholderEl, true);
              });
            } else if (alreadyShowing) {
              setHidden(previewImg, false);
              setHidden(placeholderEl, true);
            }
          } else {
            const alreadyShowing = Boolean(previewImg.dataset.currentSrc && previewImg.getAttribute("src") && !previewImg.hidden);
            if (alreadyShowing && !singleChanged && lastSingleImageMissPolls < IMAGE_LOSS_GRACE_POLLS) {
              lastSingleImageMissPolls += 1;
            } else {
              lastImageKey = "";
              delete previewImg.dataset.pendingSrc;
              previewImg.dataset.currentSrc = "";
              previewImg.removeAttribute("src");
              setHidden(previewImg, true);
              setHidden(placeholderEl, false);
            }
          }
        }
      }
      renderSessionRows(sessions, data.window_count ?? 0);
      renderHistoryTimeline(data, null);
    };

    const fetchHistoryList = async () => {
      if (!isLocal) return;
      try {
        const res = await fetch(`/__api/ai_pov_hud/history?all=${historyIncludeAll ? "1" : "0"}`, { cache: "no-store" });
        const hdata = await res.json();
        if (hdata && hdata.ok) {
          latestHistoryPayload = hdata;
          if (latestData) renderHistoryTimeline(latestData, hdata);
        }
      } catch {}
    };

    const refreshPov = async () => {
      if (!isLocal) {
        if (statusPill) statusPill.textContent = "로컬 Atlas 앱 전용";
        if (feedbackEl) feedbackEl.textContent = "로컬 Atlas 앱(ue_asset_atlas.exe) 또는 dev_server에서 실시간 제어가 활성화됩니다.";
        return;
      }
      if (povBusy || inflightControlCount > 0) return;
      povBusy = true;
      try {
        const res = await fetch("/__api/ai_pov_hud/status", { cache: "no-store" });
        const data = await res.json();
        if (inflightControlCount > 0) return;
        if (uiModeOverride && data?.watch_mode === uiModeOverride) {
          uiModeOverride = "";
        }
        renderPovState(data);
        if (historyIncludeAll) {
          await fetchHistoryList();
        } else {
          latestHistoryPayload = null;
          renderHistoryTimeline(data, null);
        }
      } catch (err) {
        if (feedbackEl) feedbackEl.textContent = `상태 조회 실패: ${err.message}`;
      } finally {
        povBusy = false;
      }
    };

    const postPov = async (endpoint, payload) => {
      if (!isLocal) {
        if (feedbackEl) feedbackEl.textContent = "명령어를 복사해 로컬 터미널에서 실행해 주세요.";
        return null;
      }
      if (feedbackEl) feedbackEl.textContent = "요청 처리 중...";
      inflightControlCount++;
      try {
        const res = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload || {}),
          cache: "no-store",
        });
        const data = await res.json();
        if (data?.ok && data.watch_mode) {
          uiModeOverride = "";
        }
        renderPovState(data);
        if (feedbackEl) feedbackEl.textContent = data.message || (data.ok ? "완료되었습니다." : "실패했습니다.");
        return data;
      } catch (err) {
        if (feedbackEl) feedbackEl.textContent = `실행 오류: ${err.message}`;
        return null;
      } finally {
        inflightControlCount = Math.max(0, inflightControlCount - 1);
      }
    };

    const applyWatchMode = (nextMode) => {
      selectedHistoryEntry = null;
      uiModeOverride = nextMode;
      if (modeSelect) modeSelect.value = nextMode;
      if (latestData) renderPovState(latestData);
      const targetSid =
        nextMode === "single"
          ? selectedPreviewSession || latestData?.target_session_id || latestData?.sessions?.[0]?.session_id || ""
          : "";
      postPov("/__api/ai_pov_hud/control", {
        action: "set_mode",
        watch_mode: nextMode,
        target_session_id: targetSid,
      });
    };

    launchBtn?.addEventListener("click", () => {
      const m = uiModeOverride || modeSelect?.value || "auto";
      postPov("/__api/ai_pov_hud/launch", {
        pin: m === "single" || m === "multi" || Boolean(latestData?.pinned),
        watch_mode: m,
        target_session_id: selectedPreviewSession || latestData?.target_session_id || "",
        preset: presetSelect?.value || "bottom-left",
      });
    });
    launchMultiBtn?.addEventListener("click", () => postPov("/__api/ai_pov_hud/launch_multi", {}));
    modeMultiBtn?.addEventListener("click", () => applyWatchMode("multi"));
    modeSingleBtn?.addEventListener("click", () => applyWatchMode("single"));
    modeAutoBtn?.addEventListener("click", () => applyWatchMode("auto"));
    modeSelect?.addEventListener("change", () => applyWatchMode(modeSelect.value));
    pinBtn?.addEventListener("click", () => {
      if (latestData?.running) {
        postPov("/__api/ai_pov_hud/control", { action: latestData.pinned ? "unpin" : "pin" });
      } else {
        postPov("/__api/ai_pov_hud/launch", {
          pin: true,
          watch_mode: uiModeOverride || modeSelect?.value || "auto",
          target_session_id: selectedPreviewSession || latestData?.target_session_id || "",
          preset: presetSelect?.value || "bottom-left",
        });
      }
    });
    minimizeBtn?.addEventListener("click", () => {
      if (latestData?.running) {
        postPov("/__api/ai_pov_hud/control", { action: latestData.minimized ? "restore" : "minimize" });
      } else {
        postPov("/__api/ai_pov_hud/launch", {
          pin: true,
          minimized: true,
          watch_mode: uiModeOverride || modeSelect?.value || "auto",
          target_session_id: selectedPreviewSession || latestData?.target_session_id || "",
          preset: presetSelect?.value || "bottom-left",
        });
      }
    });
    hideBtn?.addEventListener("click", () =>
      postPov("/__api/ai_pov_hud/control", { action: latestData?.hidden ? "show" : "hide" })
    );
    stopBtn?.addEventListener("click", () => postPov("/__api/ai_pov_hud/stop", { all: true }));
    refreshBtn?.addEventListener("click", () => refreshPov());
    presetSelect?.addEventListener("change", () =>
      postPov("/__api/ai_pov_hud/control", { action: "configure", preset: presetSelect.value })
    );

    cctvGrid?.addEventListener("click", (event) => {
      const target = event.target?.closest?.("[data-pov-action='lock']");
      if (!target) return;
      const sid = target.getAttribute("data-session-id") || "";
      if (!sid) return;
      selectedPreviewSession = sid;
      selectedHistoryEntry = null;
      uiModeOverride = "single";
      if (modeSelect) modeSelect.value = "single";
      if (latestData) renderPovState(latestData);
      if (latestData?.running) {
        postPov("/__api/ai_pov_hud/control", { action: "set_mode", watch_mode: "single", target_session_id: sid });
      } else {
        postPov("/__api/ai_pov_hud/launch", {
          pin: true,
          watch_mode: "single",
          target_session_id: sid,
          preset: presetSelect?.value || "bottom-left",
        });
      }
    });

    historyListEl?.addEventListener("click", (event) => {
      const btn = event.target?.closest?.("[data-history-id]");
      if (!btn) return;
      const eid = btn.getAttribute("data-history-id") || "";
      const items = latestHistoryPayload?.items || latestData?.history_items || [];
      const found = items.find((it) => it.id === eid);
      if (!found) return;
      selectedHistoryEntry = found;
      if (latestData) renderPovState(latestData);
    });

    historyLiveBtn?.addEventListener("click", () => {
      selectedHistoryEntry = null;
      lastImageKey = "";
      if (latestData) renderPovState(latestData);
    });

    historyScopeBtn?.addEventListener("click", async () => {
      historyIncludeAll = !historyIncludeAll;
      lastHistoryItemsKey = "";
      await fetchHistoryList();
    });

    historyCleanupBtn?.addEventListener("click", async () => {
      const res = await postPov("/__api/ai_pov_hud/history_cleanup", {});
      if (res?.ok) {
        latestHistoryPayload = res;
        lastHistoryItemsKey = "";
        if (latestData) renderHistoryTimeline(latestData, res);
      }
    });

    historyClearBtn?.addEventListener("click", async () => {
      const nowMs = Date.now();
      if (nowMs > clearArmedUntil) {
        clearArmedUntil = nowMs + 4500;
        historyClearBtn.textContent = "⚠️ 한 번 더 클릭: 전체 삭제";
        historyClearBtn.classList.add("button-primary");
        clearTimeout(clearArmTimer);
        clearArmTimer = setTimeout(() => {
          clearArmedUntil = 0;
          historyClearBtn.textContent = "🗑️ 전체 삭제";
          historyClearBtn.classList.remove("button-primary");
        }, 4500);
        return;
      }
      clearTimeout(clearArmTimer);
      clearArmedUntil = 0;
      historyClearBtn.textContent = "🗑️ 전체 삭제";
      historyClearBtn.classList.remove("button-primary");
      selectedHistoryEntry = null;
      const res = await postPov("/__api/ai_pov_hud/history_clear", {});
      if (res?.ok) {
        latestHistoryPayload = res;
        lastHistoryItemsKey = "";
        lastImageKey = "";
        await refreshPov();
      }
    });

    sessionsListEl?.addEventListener("click", (event) => {
      const target = event.target?.closest?.("[data-pov-action]");
      if (!target) return;
      const action = target.getAttribute("data-pov-action");
      const sid = target.getAttribute("data-session-id") || "";
      if (!sid) return;
      if (action === "preview") {
        selectedHistoryEntry = null;
        uiModeOverride = "single";
        selectedPreviewSession = selectedPreviewSession === sid ? "" : sid;
        if (latestData) renderPovState(latestData);
        return;
      }
      if (action === "lock") {
        selectedPreviewSession = sid;
        selectedHistoryEntry = null;
        uiModeOverride = "single";
        if (modeSelect) modeSelect.value = "single";
        if (latestData?.running) {
          postPov("/__api/ai_pov_hud/control", {
            action: "set_mode",
            watch_mode: "single",
            target_session_id: sid,
          });
        } else {
          postPov("/__api/ai_pov_hud/launch", {
            pin: true,
            watch_mode: "single",
            target_session_id: sid,
            preset: presetSelect?.value || "bottom-left",
          });
        }
        return;
      }
      if (action === "launch") {
        const rowSel = sessionsListEl.querySelector(`select[data-pov-preset-session="${CSS.escape(sid)}"]`);
        postPov("/__api/ai_pov_hud/launch", {
          session_id: sid,
          watch_mode: "single",
          target_session_id: sid,
          pin: true,
          preset: rowSel?.value || "cascade",
        });
        return;
      }
      if (action === "stop") {
        postPov("/__api/ai_pov_hud/stop", { session_id: sid });
        return;
      }
      if (["hide", "show", "minimize", "restore"].includes(action)) {
        postPov("/__api/ai_pov_hud/control", { action, session_id: sid });
      }
    });

    sessionsListEl?.addEventListener("change", (event) => {
      const sel = event.target?.closest?.("[data-pov-preset-session]");
      if (!sel) return;
      const sid = sel.getAttribute("data-pov-preset-session") || "";
      if (!sid) return;
      postPov("/__api/ai_pov_hud/control", { action: "configure", session_id: sid, preset: sel.value });
    });

    tabHub.addEventListener("click", () => refreshPov());

    if (isLocal) {
      refreshPov();
      setInterval(() => {
        if (!hubSection.hidden && !document.hidden) refreshPov();
      }, 3000);
      setInterval(() => {
        if (hubSection.hidden || document.hidden || !latestData) return;
        const effectiveMode = uiModeOverride || latestData.watch_mode || "auto";
        if (selectedHistoryEntry || effectiveMode !== "multi") return;
        const slots = cctvTracker.tick(Date.now());
        const slottedActive = slots.filter(Boolean);
        const liveCount = slottedActive.filter((s) => s.active).length;
        setText(sourceBadge, `MULTI · ${liveCount} LIVE`);
        setText(titleEl, `🎬 CCTV 2x2 멀티뷰 · 활성 ${liveCount}개 / 연결 ${slottedActive.length}개`);
        renderCctvGrid(slots, { fromPoll: false });
      }, 1000);
    }
  }
})();
