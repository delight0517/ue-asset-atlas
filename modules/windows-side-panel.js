export const contractVersion = 1;
export const moduleId = "windows-side-panel";

const DEFAULT_RELEASE_ZIP =
  "https://github.com/delight0517/ue-asset-atlas/releases/download/v1.0.0/UE-Asset-Atlas-SidePanel-v1.0.0-Windows.zip";

const DEFAULT_MCP_SNIPPET = JSON.stringify(
  {
    mcpServers: {
      "yasb-focus-mcp": {
        command: "python",
        args: ["%LOCALAPPDATA%\\UEAssetAtlas\\SidePanel\\yasb-focus-mcp\\server.py"],
      },
    },
  },
  null,
  2
);

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function edgeLabel(edge) {
  switch (edge) {
    case "right":
      return "우측 (Right)";
    case "left":
      return "좌측 (Left)";
    case "top":
      return "상단 (Top)";
    case "bottom":
      return "하단 (Bottom)";
    default:
      return edge || "확인 중";
  }
}

function modeLabel(mode) {
  switch (mode) {
    case "always_visible":
      return "항상 표시";
    case "dock_autohide":
      return "항상 자동숨김";
    case "stardesk_guard":
      return "StarDesk 연동";
    default:
      return mode || "-";
  }
}

function detectLocalApp(context) {
  if (typeof context.isLocalApp === "boolean") return context.isLocalApp;
  const host = globalThis.location?.hostname || "";
  return host === "127.0.0.1" || host === "localhost" || host === "::1";
}

export function init(context = {}, restoredState = {}) {
  const root = document.getElementById("windows-side-panel-root");
  if (!root) {
    return { snapshot: () => ({}), canReload: () => true, dispose: () => {} };
  }

  const fetchImpl = context.fetchImpl || globalThis.fetch?.bind(globalThis);
  const isLocalApp = detectLocalApp(context);
  const releaseZipUrl = root.dataset?.releaseZip || DEFAULT_RELEASE_ZIP;

  const state = {
    status: null,
    busy: false,
    installYasb: restoredState.installYasb !== undefined ? Boolean(restoredState.installYasb) : true,
    bannerText: isLocalApp
      ? "Windows 사이드 패널 및 YASB 포커스 MCP 상태를 불러오는 중..."
      : "Windows 11 우측/사이드 작업 표시줄 제어기 + YASB 포커스 바 MCP 번들을 다운로드할 수 있습니다.",
    bannerTone: "normal",
    disposed: false,
  };

  async function apiGet(url) {
    if (!fetchImpl) throw new Error("fetch unavailable");
    const res = await fetchImpl(url, { cache: "no-store" });
    return res.json();
  }

  async function apiPost(url, payload) {
    if (!fetchImpl) throw new Error("fetch unavailable");
    const res = await fetchImpl(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
      cache: "no-store",
    });
    return res.json();
  }

  function render() {
    if (state.disposed) return;
    const st = state.status || {};
    const mcpSnippet = st.mcp_snippet || DEFAULT_MCP_SNIPPET;
    const sizeKb = st.bundle_size_bytes ? `${Math.max(1, Math.round(st.bundle_size_bytes / 1024))} KB` : "~125 KB";
    const bannerCls = state.bannerTone === "ok" ? "is-ok" : state.bannerTone === "warn" ? "is-warn" : "";

    const downloadHref = isLocalApp ? "/__api/side_panel/download" : releaseZipUrl;

    const statusPills = isLocalApp
      ? `
        <span class="wsp-pill ${st.guard_running ? "is-ok" : st.guard_installed ? "is-warn" : ""}">
          Guard ${st.guard_running ? "실행중" : st.guard_installed ? "설치됨" : "미설치"}
        </span>
        <span class="wsp-pill ${st.edge === "right" || st.edge === "left" ? "is-ok" : ""}">
          위치: ${escapeHtml(edgeLabel(st.edge))}
        </span>
        <span class="wsp-pill ${st.yasb_running ? "is-ok" : st.yasb_installed ? "is-warn" : ""}">
          YASB ${st.yasb_running ? "ON" : st.yasb_installed ? "설치됨" : "미설치"}
        </span>
        <span class="wsp-pill ${st.mcp_installed ? "is-ok" : ""}">
          MCP ${st.mcp_installed ? "설치됨" : "번들 내장"}
        </span>
      `
      : `
        <span class="wsp-pill is-ok">stardesk_taskbar_guard.exe (0.00% CPU)</span>
        <span class="wsp-pill is-ok">yasb-focus-mcp/server.py</span>
        <span class="wsp-pill">Windows 11 x64</span>
      `;

    const controlsColumn = isLocalApp
      ? `
        <article class="wsp-card">
          <h3>2. 작업 표시줄 위치 · 가드 제어</h3>
          <div class="wsp-field-row">
            <span class="wsp-field-label">작업 표시줄 화면 위치 (StuckRects3[12])</span>
            <div class="wsp-seg">
              ${[
                ["right", "우측"],
                ["left", "좌측"],
                ["bottom", "하단"],
                ["top", "상단"],
              ]
                .map(
                  ([val, lbl]) =>
                    `<button type="button" class="wsp-btn ${st.edge === val ? "is-active" : ""}" data-wsp-edge="${val}" ${
                      state.busy ? "disabled" : ""
                    }>${lbl}</button>`
                )
                .join("")}
            </div>
          </div>

          <div class="wsp-field-row">
            <span class="wsp-field-label">Taskbar Guard 정책 (현재: ${escapeHtml(modeLabel(st.mode))})</span>
            <div class="wsp-seg-3">
              ${[
                ["always_visible", "항상 표시"],
                ["dock_autohide", "자동 숨김"],
                ["stardesk_guard", "StarDesk 연동"],
              ]
                .map(
                  ([val, lbl]) =>
                    `<button type="button" class="wsp-btn ${st.mode === val ? "is-active" : ""}" data-wsp-mode="${val}" ${
                      state.busy ? "disabled" : ""
                    }>${lbl}</button>`
                )
                .join("")}
            </div>
          </div>

          <div class="wsp-actions">
            <button type="button" class="wsp-btn ${st.side_autohide ? "is-active" : ""}" data-wsp-side-autohide="${
              st.side_autohide ? "0" : "1"
            }" ${state.busy ? "disabled" : ""}>
              사이드 호버 숨김: ${st.side_autohide ? "ON" : "OFF"}
            </button>
            <button type="button" class="wsp-btn ${st.registry_autohide ? "is-active" : ""}" data-wsp-autohide="${
              st.registry_autohide ? "0" : "1"
            }" ${state.busy ? "disabled" : ""}>
              OS 자동숨김: ${st.registry_autohide ? "ON" : "OFF"} (안전 재시작)
            </button>
          </div>
          <p class="wsp-note">우측 작업 표시줄(<code>Settings[12]=2</code>)에서 <code>sideAutoHide=false</code>일 때 <code>ABM_SETSTATE</code> 무한 호출 및 <code>stardesk_guard</code> 덮어쓰기 충돌을 차단합니다.</p>
        </article>

        <article class="wsp-card">
          <h3>3. YASB 포커스 바 · MCP 연결</h3>
          <div class="wsp-actions">
            <button type="button" class="wsp-btn ${st.yasb_installed ? "" : "primary"}" data-wsp-yasb="install" ${
              state.busy ? "disabled" : ""
            }>YASB 설치 (winget)</button>
            <button type="button" class="wsp-btn ${st.yasb_running ? "is-active" : ""}" data-wsp-yasb="start" ${
              state.busy ? "disabled" : ""
            }>시작</button>
            <button type="button" class="wsp-btn" data-wsp-yasb="reload" ${state.busy ? "disabled" : ""}>새로고침</button>
            <button type="button" class="wsp-btn" data-wsp-yasb="stop" ${state.busy ? "disabled" : ""}>중지</button>
          </div>
          <div class="wsp-actions">
            <button type="button" class="wsp-btn" data-wsp-daemon="${st.guard_running ? "restart" : "start"}" ${
              state.busy ? "disabled" : ""
            }>Guard 데몬 ${st.guard_running ? "재시작" : "시작"}</button>
            <button type="button" class="wsp-btn" data-wsp-daemon="stop" ${state.busy ? "disabled" : ""}>데몬 중지</button>
            <button type="button" class="wsp-btn teal" data-wsp-copy-mcp="1">MCP 설정 복사</button>
          </div>
          <pre class="wsp-code">${escapeHtml(mcpSnippet)}</pre>
        </article>
      `
      : `
        <article class="wsp-card">
          <h3>2. 포함된 핵심 수정 사항</h3>
          <p><b>① Explorer CPU 50%+ 프리징 차단</b><br>Windows 11 우측 작업 표시줄(<code>Settings[12]=2</code>) + <code>sideAutoHide: false</code>에서 <code>ABM_GETSTATE == 0</code>일 때 3초마다 <code>ABM_SETSTATE</code>를 무한 재시도하던 루프를 제거했습니다.</p>
          <p><b>② <code>stardesk_guard</code> 덮어쓰기 충돌 방지</b><br>사이드 작업 표시줄과 <code>yasb-focus-mcp</code>의 <code>explorer.exe</code> 선종료→레지스트리 반영 변경 사항이 가드에 의해 되돌려지지 않도록 정책을 동기화합니다.</p>
        </article>

        <article class="wsp-card">
          <h3>3. 설치 &amp; YASB Focus MCP 연결</h3>
          <p>1) 좌측 버튼으로 <code>.zip</code> 번들을 내려받아 압축을 풉니다.<br>2) <code>Install-SidePanel.bat</code>을 실행합니다 (<code>stardesk_taskbar_guard.exe</code> 및 <code>yasb-focus-mcp</code> 설치).<br>3) 아래 JSON을 Claude / Antigravity / Codex MCP 설정에 추가합니다.</p>
          <div class="wsp-actions">
            <button type="button" class="wsp-btn teal" data-wsp-copy-mcp="1">MCP 설정 복사</button>
          </div>
          <pre class="wsp-code">${escapeHtml(mcpSnippet)}</pre>
        </article>
      `;

    root.innerHTML = `
      <div class="wsp-shell" data-wsp-local="${isLocalApp ? "1" : "0"}">
        <div class="wsp-head">
          <div>
            <span class="wsp-kicker">WINDOWS FOCUS WORKSPACE · SIDE PANEL &amp; YASB MCP</span>
            <h2>윈도우 사이드 패널 &amp; YASB 포커스 바/MCP</h2>
            <p class="wsp-sub">3D 작업 시 세로 화면 공간을 넓히는 Windows 우측/좌측 작업 표시줄 제어기(<code>stardesk_taskbar_guard</code>)와 YASB 포커스 바 MCP 서버(<code>yasb-focus-mcp</code>)를 다운로드·원클릭 설치합니다.</p>
          </div>
          <div class="wsp-pills">${statusPills}</div>
        </div>

        <div class="wsp-banner ${bannerCls}" role="status" aria-live="polite">
          <span>${escapeHtml(state.bannerText)}</span>
          ${
            isLocalApp
              ? `<button type="button" class="wsp-btn" data-wsp-refresh="1" ${state.busy ? "disabled" : ""}>상태 새로고침</button>`
              : ""
          }
        </div>

        <div class="wsp-grid">
          <article class="wsp-card">
            <h3>1. 패키지 다운로드 &amp; 1클릭 설치</h3>
            <p>사전 빌드된 <code>stardesk_taskbar_guard.exe</code> + Rust 전체 소스 + <code>yasb-focus-mcp/server.py</code> + 원클릭 설치 스크립트(<code>Install-SidePanel.bat</code>)가 하나의 <code>.zip</code>에 포함됩니다.</p>
            <div class="wsp-actions">
              <a id="wsp-download-zip-btn" class="wsp-btn primary" href="${escapeHtml(downloadHref)}" download="UE-Asset-Atlas-SidePanel-Windows.zip">⬇️ 사이드 패널 + YASB MCP 다운로드 (${escapeHtml(sizeKb)})</a>
              ${
                isLocalApp
                  ? `<button type="button" id="wsp-install-local-btn" class="wsp-btn teal" data-wsp-install="1" ${
                      state.busy ? "disabled" : ""
                    }>⚡ 이 PC에 바로 설치 &amp; 적용</button>`
                  : ""
              }
            </div>
            ${
              isLocalApp
                ? `<label class="wsp-check"><input type="checkbox" data-wsp-chk-yasb="1" ${
                    state.installYasb ? "checked" : ""
                  }> 설치 시 YASB 포커스 바도 함께 설치 (winget)</label>`
                : `<p class="wsp-note">로컬 <b>UE Asset Atlas</b> 데스크톱 앱을 실행하면 이 패널에서 즉시 설치·작업 표시줄 위치/자동숨김/YASB 제어도 가능합니다.</p>`
            }
          </article>
          ${controlsColumn}
        </div>
      </div>
    `;
  }

  async function refreshStatus(silent = false) {
    if (!isLocalApp || state.disposed) return;
    try {
      const json = await apiGet("/__api/side_panel/status");
      if (json && json.ok) {
        state.status = json;
        if (!silent) {
          state.bannerText = `준비됨 · 위치 ${edgeLabel(json.edge)} · 가드 ${
            json.guard_running ? "실행중" : json.guard_installed ? "설치됨" : "미설치"
          } · YASB ${json.yasb_running ? "ON" : json.yasb_installed ? "설치됨" : "미설치"}`;
          state.bannerTone = "ok";
        }
      } else if (!silent) {
        state.bannerText = json?.message || "사이드 패널 상태를 읽지 못했습니다.";
        state.bannerTone = "warn";
      }
    } catch (err) {
      if (!silent) {
        state.bannerText = `사이드 패널 상태 조회 실패: ${err.message}`;
        state.bannerTone = "warn";
      }
    }
    render();
  }

  async function runAction(url, payload, pendingText, okFallback) {
    if (state.busy || state.disposed) return;
    state.busy = true;
    state.bannerText = pendingText;
    state.bannerTone = "normal";
    render();
    try {
      const resp = await apiPost(url, payload);
      if (resp?.status) {
        state.status = resp.status;
      }
      state.bannerText = resp?.message || (resp?.ok ? okFallback : "작업 실패");
      state.bannerTone = resp?.ok ? "ok" : "warn";
    } catch (err) {
      state.bannerText = `요청 오류: ${err.message}`;
      state.bannerTone = "warn";
    } finally {
      state.busy = false;
      render();
    }
  }

  async function onClick(event) {
    const target = event.target.closest("button, a");
    if (!target || !root.contains(target)) return;

    if (target.dataset.wspRefresh) {
      await refreshStatus(false);
      return;
    }

    if (target.dataset.wspCopyMcp) {
      const text = state.status?.mcp_snippet || DEFAULT_MCP_SNIPPET;
      try {
        if (globalThis.navigator?.clipboard?.writeText) {
          await globalThis.navigator.clipboard.writeText(text);
        }
        state.bannerText = "YASB Focus MCP 설정 JSON을 클립보드에 복사했습니다.";
        state.bannerTone = "ok";
      } catch {
        state.bannerText = "클립보드 접근이 제한되었습니다. 아래 코드 박스를 직접 복사하세요.";
        state.bannerTone = "warn";
      }
      render();
      return;
    }

    if (target.dataset.wspInstall) {
      await runAction(
        "/__api/side_panel/install",
        {
          install_yasb: state.installYasb,
          start_daemon: true,
          start_yasb: state.installYasb,
        },
        "⏳ Windows 사이드 패널 · YASB 포커스 MCP 설치 중...",
        "설치 완료!"
      );
      return;
    }

    if (target.dataset.wspEdge) {
      const edge = target.dataset.wspEdge;
      await runAction(
        "/__api/side_panel/configure",
        { edge },
        `⏳ 작업 표시줄 위치를 ${edgeLabel(edge)}로 적용 중...`,
        "작업 표시줄 위치 적용 완료"
      );
      return;
    }

    if (target.dataset.wspMode) {
      const mode = target.dataset.wspMode;
      await runAction(
        "/__api/side_panel/configure",
        { mode },
        `⏳ 가드 정책을 ${modeLabel(mode)}로 변경 중...`,
        "가드 정책 변경 완료"
      );
      return;
    }

    if (target.dataset.wspSideAutohide !== undefined) {
      const enabled = target.dataset.wspSideAutohide === "1";
      await runAction(
        "/__api/side_panel/configure",
        { side_autohide: enabled },
        `⏳ 사이드 호버 숨김 ${enabled ? "ON" : "OFF"} 적용 중...`,
        "사이드 호버 숨김 설정 완료"
      );
      return;
    }

    if (target.dataset.wspAutohide !== undefined) {
      const enabled = target.dataset.wspAutohide === "1";
      await runAction(
        "/__api/side_panel/configure",
        { taskbar_autohide: enabled },
        `⏳ 작업 표시줄 자동숨김 ${enabled ? "ON" : "OFF"} 적용 (Explorer 안전 재시작)...`,
        "작업 표시줄 자동숨김 적용 완료"
      );
      return;
    }

    if (target.dataset.wspYasb) {
      const act = target.dataset.wspYasb;
      await runAction(
        "/__api/side_panel/configure",
        { yasb_action: act },
        `⏳ YASB (${act}) 실행 중...`,
        `YASB ${act} 완료`
      );
      return;
    }

    if (target.dataset.wspDaemon) {
      const act = target.dataset.wspDaemon;
      await runAction(
        "/__api/side_panel/configure",
        { daemon_action: act },
        `⏳ Guard 데몬 (${act}) 처리 중...`,
        `Guard 데몬 ${act} 완료`
      );
    }
  }

  function onChange(event) {
    const chk = event.target.closest("[data-wsp-chk-yasb]");
    if (chk) {
      state.installYasb = Boolean(chk.checked);
    }
  }

  root.addEventListener("click", onClick);
  root.addEventListener("change", onChange);
  render();
  if (isLocalApp && !context.disableInitialFetch) {
    refreshStatus(false);
  }

  return {
    snapshot() {
      return { installYasb: state.installYasb };
    },
    canReload() {
      return !state.busy;
    },
    dispose() {
      state.disposed = true;
      root.removeEventListener("click", onClick);
      root.removeEventListener("change", onChange);
    },
  };
}
