export const contractVersion = 1;
export const moduleId = "pipeline-studio";

const POLL_INTERVAL_MS = 1500;
const CHANNELS = [
  { id: "MATERIAL", label: "Final" },
  { id: "BASE_COLOR", label: "Albedo" },
  { id: "ROUGHNESS", label: "Rough" },
  { id: "METALLIC", label: "Metal" },
  { id: "NORMAL", label: "Normal" },
  { id: "EMISSION", label: "Emissive" },
  { id: "AO", label: "AO" },
];

const TOOL_ROLES = [
  {
    tone: "amber",
    title: "Atlas 원점 전송 vs 그대로 전송",
    body: "원점 정렬 ON은 씬 배치(위치/회전/스케일)를 유지한 채 임시 복사본만 (0,0,0)으로 내보냅니다. OFF는 월드 좌표 그대로 Painter로 보냅니다.",
  },
  {
    tone: "teal",
    title: "제자리 교체 (+인스턴스) vs 텍스처만",
    body: "제자리 교체는 Alt+D 링크드 메시와 컬렉션 인스턴스 전체의 지오메트리·재질을 원위치에서 한 번에 갱신합니다. 텍스처만 가져오기는 지오메트리를 건드리지 않습니다.",
  },
  {
    tone: "amber",
    title: "Z=0 정렬 / Ghost / Auto-Bake / Seam",
    body: "Atlas 보조 도구는 씬 내 정렬(바닥 Z=0, 격자 오프셋, 반투명 오버레이)과 베이크 전 하이폴리·시임 UV 준비를 전담합니다.",
  },
];

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtVec(vec, unit = "") {
  if (!Array.isArray(vec) || vec.length < 3) return "-";
  return vec.map(v => `${Number(v || 0).toFixed(2)}${unit}`).join(", ");
}

function stageBadgeText(status) {
  if (status === "ready") return "READY";
  if (status === "warn") return "CHECK";
  return "IDLE";
}

function extractImageCards(statusData) {
  const cards = [];
  const seen = new Set();
  const bs = statusData?.blender_state;
  const ex = bs?.exchange || statusData?.exchange;

  const pushMap = (groupLabel, mapObj) => {
    if (!mapObj || typeof mapObj !== "object") return;
    for (const [channel, filePath] of Object.entries(mapObj)) {
      const cleanPath = String(filePath || "").trim();
      if (!cleanPath || seen.has(cleanPath)) continue;
      seen.add(cleanPath);
      const fileName = cleanPath.split(/[\\/]/).pop() || channel;
      cards.push({
        group: groupLabel,
        channel,
        path: cleanPath,
        fileName,
        url: `/__api/blender_bridge/image?path=${encodeURIComponent(cleanPath)}`,
      });
    }
  };

  if (ex) {
    pushMap("PBR", ex.pbr_channels);
    pushMap("Mesh Map", ex.mesh_maps);
    if (Array.isArray(ex.texture_sets)) {
      for (const ts of ex.texture_sets) {
        pushMap(ts.name || "Set", ts.channels);
        pushMap(`${ts.name || "Set"} Bake`, ts.mesh_maps);
      }
    }
  }

  if (Array.isArray(statusData?.discovered_images)) {
    for (const filePath of statusData.discovered_images) {
      const cleanPath = String(filePath || "").trim();
      if (!cleanPath || seen.has(cleanPath)) continue;
      seen.add(cleanPath);
      const fileName = cleanPath.split(/[\\/]/).pop() || "image";
      cards.push({
        group: "Exchange",
        channel: fileName.replace(/\.[^.]+$/, "").split("_").pop() || "MAP",
        path: cleanPath,
        fileName,
        url: `/__api/blender_bridge/image?path=${encodeURIComponent(cleanPath)}`,
      });
    }
  }
  return cards.slice(0, 12);
}

function buildOfflineStages(statusData) {
  const atlas = statusData?.atlas_manifest;
  const sp = statusData?.sp_manifest;
  const painter = Boolean(statusData?.painter_live_link);
  const imgCount = Array.isArray(statusData?.discovered_images) ? statusData.discovered_images.length : 0;
  const assetName = atlas?.asset_name || sp?.asset_name || "오프라인 아틀라스 폴더";
  const hasOrigin = Boolean(atlas?.export_at_origin);
  return [
    {
      id: "selection",
      title: "1. 씬 · 인스턴스",
      status: "idle",
      summary: "Blender 연결 대기",
      detail: atlas ? `최근 기록: ${assetName}` : "상단 Blender 실행 또는 기존 Blender 활성화",
    },
    {
      id: "origin",
      title: "2. 원점 · 트랜스폼",
      status: atlas ? (hasOrigin ? "ready" : "warn") : "idle",
      summary: atlas ? (hasOrigin ? "원점(0,0,0) 기록됨" : "월드 좌표 기록") : "대기",
      detail: atlas ? `레이아웃 ${atlas.material_layout || "SETS"} · UV ${atlas.has_uv ? "정상" : "확인"}` : "원점 로컬 export 준비",
    },
    {
      id: "painter",
      title: "3. 베이크 · 섭페",
      status: painter ? "ready" : "idle",
      summary: painter ? "Painter Live Link ON" : "Painter 대기",
      detail: "Live Link :29876 · 29877 브릿지",
    },
    {
      id: "replace",
      title: "4. 제자리 교체",
      status: imgCount > 0 || sp ? "ready" : "idle",
      summary: imgCount > 0 ? `텍스처 ${imgCount}장 감지` : "매니페스트 대기",
      detail: "Alt+D / 컬렉션 인스턴스 위치·회전·스케일 유지",
    },
    {
      id: "unreal",
      title: "5. 언리얼 GLB",
      status: imgCount > 0 ? "ready" : "idle",
      summary: imgCount > 0 ? "패킹/GLB 준비 가능" : "재질 대기",
      detail: "glTF Occlusion + OpenGL Normal",
    },
  ];
}

function renderStagesHtml(stages, highlightedCol) {
  return stages
    .map((stage, index) => {
      const cls = stage.status === "ready" ? "is-ready" : stage.status === "warn" ? "is-warn" : "";
      const arrow = index < stages.length - 1 ? `<div class="ps-rail-arrow" aria-hidden="true">-&gt;</div>` : "";
      return `
        <button type="button" class="ps-stage-card ${cls}" data-stage-id="${escapeHtml(stage.id)}" data-active-highlight="${highlightedCol === stage.id ? "1" : "0"}">
          <div class="ps-stage-top">
            <span class="ps-stage-title">${escapeHtml(stage.title)}</span>
            <span class="ps-stage-badge">${stageBadgeText(stage.status)}</span>
          </div>
          <div class="ps-stage-summary">${escapeHtml(stage.summary)}</div>
          <div class="ps-stage-detail">${escapeHtml(stage.detail)}</div>
        </button>${arrow}
      `;
    })
    .join("");
}

function renderInstancesHtml(bs) {
  const instances = bs?.instances || [];
  if (!instances.length) {
    return `<div class="ps-empty">Blender에서 배치 오브젝트 또는 인스턴스를 선택하면 Alt+D / 컬렉션 목록이 즉시 표시됩니다.</div>`;
  }
  return instances
    .map(inst => {
      const cls = inst.is_active ? "is-active" : "";
      const kindCls = inst.is_collection_instance ? "col" : "";
      const kindLabel = inst.is_collection_instance ? "Collection" : inst.is_active ? "Active" : "Alt+D";
      return `
        <button type="button" class="ps-inst-row ${cls}" data-focus-object="${escapeHtml(inst.name)}">
          <div>
            <div class="ps-inst-name">${escapeHtml(inst.name)}</div>
            <div class="ps-inst-meta">Mesh: ${escapeHtml(inst.mesh_name)} · Loc (${fmtVec(inst.location)})</div>
          </div>
          <span class="ps-inst-kind ${kindCls}">${kindLabel}</span>
        </button>
      `;
    })
    .join("");
}

function renderMaterialsHtml(bs) {
  const mats = bs?.selected_items?.flatMap(it => it.material_slots || []) || [];
  if (!mats.length) {
    const names = bs?.materials || [];
    if (!names.length) return `<div class="ps-empty">할당된 재질 슬롯 정보가 아직 없습니다.</div>`;
    return `<div class="ps-mat-chips">${names.map(n => `<span class="ps-chip has">${escapeHtml(n)}</span>`).join("")}</div>`;
  }
  const seen = new Set();
  return mats
    .filter(m => {
      if (seen.has(m.name)) return false;
      seen.add(m.name);
      return true;
    })
    .map(m => {
      const chs = Array.isArray(m.channels) && m.channels.length ? m.channels : ["No Maps"];
      return `
        <div class="ps-mat-row">
          <div class="ps-mat-head">
            <span>${escapeHtml(m.name)}</span>
            <span class="ps-chip ${m.has_pbr ? "has" : ""}">${m.has_pbr ? escapeHtml(m.normal_format || "PBR") : "Empty"}${m.udim ? " · UDIM" : ""}</span>
          </div>
          <div class="ps-mat-chips">
            ${chs.map(c => `<span class="ps-chip ${c !== "No Maps" ? "has" : ""}">${escapeHtml(c)}</span>`).join("")}
          </div>
        </div>
      `;
    })
    .join("");
}

function renderTexturesHtml(images, bs) {
  const ex = bs?.exchange || {};
  const artifactsBar = `
    <div class="ps-mat-chips">
      <span class="ps-chip ${ex.fbx?.exists ? "has" : ""}">FBX ${ex.fbx?.exists ? `${ex.fbx.size_kb} KB` : "없음"}</span>
      <span class="ps-chip ${ex.high_fbx?.exists ? "has" : ""}">High ${ex.high_fbx?.exists ? `${ex.high_fbx.size_kb} KB` : "없음"}</span>
      <span class="ps-chip ${ex.unreal_glb?.exists ? "has" : ""}">GLB ${ex.unreal_glb?.exists ? `${ex.unreal_glb.size_kb} KB` : "없음"}</span>
    </div>
  `;
  if (!images.length) {
    return `${artifactsBar}<div class="ps-empty">Exchange 폴더에 내보낸 PBR 채널 / 베이크 맵 PNG가 생성되면 썸네일 미리보기가 자동으로 열립니다.</div>`;
  }
  return `
    ${artifactsBar}
    <div class="ps-tex-grid">
      ${images
        .map(
          img => `
        <button type="button" class="ps-tex-card" data-preview-url="${escapeHtml(img.url)}" data-preview-title="${escapeHtml(`${img.group} · ${img.channel}`)}" data-preview-path="${escapeHtml(img.path)}">
          <div class="ps-tex-thumb"><img src="${escapeHtml(img.url)}" alt="${escapeHtml(img.channel)}" loading="lazy"></div>
          <div class="ps-tex-meta">
            <b>${escapeHtml(img.channel)}</b>
            <small title="${escapeHtml(img.fileName)}">${escapeHtml(img.fileName)}</small>
          </div>
        </button>`
        )
        .join("")}
    </div>
  `;
}

export function init(context = {}, restoredState = {}) {
  const root = document.getElementById("pipeline-studio-root");
  if (!root) {
    return { snapshot: () => ({}), canReload: () => true, dispose: () => {} };
  }

  const fetchImpl = context.fetchImpl || globalThis.fetch?.bind(globalThis);
  const state = {
    statusData: null,
    loading: true,
    busyAction: "",
    bannerText: "Blender(:29877) 및 Exchange 폴더 상태를 불러오는 중...",
    bannerTone: "normal",
    autoPoll: restoredState.autoPoll !== undefined ? Boolean(restoredState.autoPoll) : true,
    selectedBlenderExe: restoredState.selectedBlenderExe || "",
    highlightedCol: restoredState.highlightedCol || "",
    lightbox: restoredState.lightbox || null,
    isDisposed: false,
  };

  let pollTimer = null;
  let inFlightStatus = false;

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
    if (state.isDisposed) return;
    const data = state.statusData || {};
    const blenderOk = Boolean(data.blender_connected && data.blender_state);
    const painterOk = Boolean(data.painter_live_link);
    const bs = blenderOk ? data.blender_state : null;
    const prefs = bs?.prefs || {
      export_at_origin: true,
      replace_selected_on_import: true,
      use_live_link: true,
      show_viewport_hud: true,
    };
    const activeItem = bs?.selected_items?.[0] || null;
    const stages = bs?.pipeline_stages?.length ? bs.pipeline_stages : buildOfflineStages(data);
    const imageCards = extractImageCards(data);
    const installed = Array.isArray(data.installed_blenders) ? data.installed_blenders : [];
    const currentBlender = state.selectedBlenderExe || installed[0]?.exe || "";
    const bannerCls = state.bannerTone === "success" ? "is-success" : state.bannerTone === "warn" ? "is-warn" : "";

    const lightboxHtml = state.lightbox
      ? `
        <div class="ps-lightbox" role="dialog" aria-modal="true" aria-label="Texture Preview" data-lightbox-backdrop="1">
          <div class="ps-lightbox-card">
            <div class="ps-lightbox-head">
              <div>
                <h4>${escapeHtml(state.lightbox.title)}</h4>
                <small style="color:#8fa0a8;font-family:var(--mono);font-size:11px;">${escapeHtml(state.lightbox.path)}</small>
              </div>
              <button type="button" class="ps-btn-sm" data-close-lightbox="1">닫기 (Esc)</button>
            </div>
            <img class="ps-lightbox-img" src="${escapeHtml(state.lightbox.url)}" alt="${escapeHtml(state.lightbox.title)}">
          </div>
        </div>`
      : "";

    root.innerHTML = `
      <div class="ps-shell" data-ps-connected="${blenderOk ? "1" : "0"}">
        <div class="ps-topbar">
          <div class="ps-title-group">
            <span class="ps-kicker">ATLAS PIPELINE STUDIO · LIVE ROUND-TRIP WORKBENCH</span>
            <div class="ps-title-row">
              <h2>원점·인스턴스·베이크 통합 컨트롤 덱</h2>
            </div>
            <p class="ps-subtitle">좁은 Blender N-패널을 벗어나 씬 트랜스폼 비교, Alt+D/컬렉션 인스턴스 추척, PBR 채널 미리보기 및 원클릭 왕복을 한 화면에서 제어합니다.</p>
          </div>
          <div class="ps-conn-strip">
            <span class="ps-pill ${blenderOk ? "is-online" : "is-amber"}">
              <i class="ps-pill-dot"></i>
              ${blenderOk ? `Blender ${escapeHtml(bs.blender_version)} · :29877` : "Blender :29877 대기"}
            </span>
            <span class="ps-pill ${painterOk ? "is-online" : ""}">
              <i class="ps-pill-dot"></i>
              ${painterOk ? "Painter Live :29876 ON" : "Painter :29876 오프라인"}
            </span>
            <button type="button" class="ps-btn-sm" data-open-export-dir="1">Exchange 폴더 열기</button>
          </div>
        </div>

        <div class="ps-toolbar">
          <div class="ps-toolbar-left">
            ${
              installed.length
                ? `<select class="ps-select" data-blender-select="1" aria-label="설치된 Blender 버전">
                    ${installed
                      .map(
                        item =>
                          `<option value="${escapeHtml(item.exe)}" ${
                            item.exe === currentBlender ? "selected" : ""
                          }>${escapeHtml(item.label)}</option>`
                      )
                      .join("")}
                   </select>`
                : ""
            }
            <button type="button" class="ps-btn-sm" data-launch-blender="1">Blender 실행</button>
            <button type="button" class="ps-btn-sm" data-sync-addons="1">애드온 동기화 (5.0~5.3)</button>
          </div>
          <div class="ps-toolbar-right">
            <button type="button" class="ps-btn-sm ${state.autoPoll ? "is-active" : ""}" data-toggle-poll="1">
              실시간 폴링 ${state.autoPoll ? "ON (1.5s)" : "OFF"}
            </button>
            <button type="button" class="ps-btn-sm" data-refresh-now="1">상태 새로고침</button>
          </div>
        </div>

        <div class="ps-status-banner ${bannerCls}">
          <span>${escapeHtml(state.bannerText)}</span>
          <small style="font-family:var(--mono);opacity:0.8;">${escapeHtml(data.export_dir || "")}</small>
        </div>

        <div class="ps-pipeline-rail" role="list" aria-label="5단계 에셋 파이프라인">
          ${renderStagesHtml(stages, state.highlightedCol)}
        </div>

        <div class="ps-grid">
          <!-- Column A -->
          <div class="ps-col">
            <section class="ps-card ${
              state.highlightedCol === "selection" || state.highlightedCol === "origin" ? "is-highlighted" : ""
            }">
              <div class="ps-card-head">
                <h3>씬 · 원점(0,0,0) · 인스턴스 검사기</h3>
                <span class="ps-card-tag">${bs ? `${bs.total_affected_instances}개 영향` : "오프라인"}</span>
              </div>

              <div class="ps-kv-grid">
                <div class="ps-kv">
                  <small>Active Asset</small>
                  <strong>${escapeHtml(bs?.active_object || data.atlas_manifest?.asset_name || "선택 없음")}</strong>
                </div>
                <div class="ps-kv">
                  <small>UV / Poly / High</small>
                  <strong>${
                    activeItem
                      ? `${activeItem.has_uv ? activeItem.uv_layers.join(",") : "UV 누락"} · ${activeItem.poly_count}f · High ${bs.high_poly_companions?.length || 0}`
                      : data.atlas_manifest
                      ? `${data.atlas_manifest.has_uv ? "UV 있음" : "UV 확인"} · ${data.atlas_manifest.material_layout || "SETS"}`
                      : "-"
                  }</strong>
                </div>
              </div>

              <div class="ps-pose-compare">
                <div class="ps-pose-box">
                  <small>SCENE WORLD POSE (보존됨)</small>
                  <div>Loc: ${activeItem ? fmtVec(activeItem.location) : "배치 좌표 유지"}</div>
                  <div>Rot: ${activeItem ? fmtVec(activeItem.rotation_deg, "°") : "회전 유지"}</div>
                  <div>Scl: ${activeItem ? fmtVec(activeItem.scale) : "스케일 유지"}</div>
                </div>
                <div class="ps-pose-arrow" aria-hidden="true">-&gt;</div>
                <div class="ps-pose-box is-origin">
                  <small>${prefs.export_at_origin ? "EXPORT PIVOT (원점 로컬)" : "EXPORT PIVOT (월드)"}</small>
                  <div>Loc: ${prefs.export_at_origin ? "0.00, 0.00, 0.00" : activeItem ? fmtVec(activeItem.location) : "월드"}</div>
                  <div>Rot: ${prefs.export_at_origin ? "0.00°, 0.00°, 0.00°" : activeItem ? fmtVec(activeItem.rotation_deg, "°") : "월드"}</div>
                  <div>Scl: 1.00, 1.00, 1.00 (Unbake)</div>
                </div>
              </div>

              <div class="ps-toggle-list">
                <button type="button" class="ps-toggle-row" data-pref-key="export_at_origin" data-pref-val="${prefs.export_at_origin ? "0" : "1"}" ${!blenderOk ? "disabled" : ""}>
                  <span class="ps-toggle-copy">
                    <b>원점(0,0,0) 로컬 기준 내보내기</b>
                    <small>임시 복사본만 원점 정렬 (Alt+D 배치 원본 유지)</small>
                  </span>
                  <span class="ps-switch ${prefs.export_at_origin ? "on" : ""}">${prefs.export_at_origin ? "ON" : "OFF"}</span>
                </button>
                <button type="button" class="ps-toggle-row" data-pref-key="replace_selected_on_import" data-pref-val="${prefs.replace_selected_on_import ? "0" : "1"}" ${!blenderOk ? "disabled" : ""}>
                  <span class="ps-toggle-copy">
                    <b>교체 시 선택 + 모든 인스턴스 제자리 유지</b>
                    <small>동일 메시 링크·컬렉션 인스턴스까지 일괄 갱신</small>
                  </span>
                  <span class="ps-switch ${prefs.replace_selected_on_import ? "on" : ""}">${prefs.replace_selected_on_import ? "ON" : "OFF"}</span>
                </button>
                <button type="button" class="ps-toggle-row" data-pref-key="show_viewport_hud" data-pref-val="${prefs.show_viewport_hud ? "0" : "1"}" ${!blenderOk ? "disabled" : ""}>
                  <span class="ps-toggle-copy">
                    <b>Blender 3D 뷰포트 하단 HUD 표시</b>
                    <small>N-패널을 열지 않아도 상태/인스턴스 개수 확인</small>
                  </span>
                  <span class="ps-switch ${prefs.show_viewport_hud ? "on" : ""}">${prefs.show_viewport_hud ? "ON" : "OFF"}</span>
                </button>
              </div>

              <div class="ps-card-head">
                <strong style="font-size:12px;">연동 인스턴스 목록</strong>
                <button type="button" class="ps-btn-sm" data-bridge-cmd="select_all_instances" ${!blenderOk || !bs?.selected_count ? "disabled" : ""}>인스턴스 전체 선택</button>
              </div>
              <div class="ps-inst-list">${renderInstancesHtml(bs)}</div>
            </section>
          </div>

          <!-- Column B -->
          <div class="ps-col">
            <section class="ps-card ${
              state.highlightedCol === "painter" || state.highlightedCol === "unreal" ? "is-highlighted" : ""
            }">
              <div class="ps-card-head">
                <h3>베이크 · 3D 채널 · PBR 재질 미리보기</h3>
                <span class="ps-card-tag amber">${imageCards.length}개 맵</span>
              </div>

              <div>
                <div style="font:600 10.5px/1.2 var(--mono);color:#93a2a9;margin-bottom:6px;">BLENDER 3D VIEWPORT CHANNEL SWITCH</div>
                <div class="ps-channel-bar">
                  ${CHANNELS.map(
                    ch =>
                      `<button type="button" class="ps-ch-btn ${bs?.view_channel === ch.id ? "is-current" : ""}" data-preview-channel="${ch.id}" ${
                        !blenderOk || !bs?.has_sp_mode ? "disabled" : ""
                      }>${escapeHtml(ch.label)}</button>`
                  ).join("")}
                </div>
              </div>

              <div class="ps-mat-list">${renderMaterialsHtml(bs)}</div>
              ${renderTexturesHtml(imageCards, bs)}
            </section>
          </div>

          <!-- Column C -->
          <div class="ps-col">
            <section class="ps-card ${state.highlightedCol === "replace" ? "is-highlighted" : ""}">
              <div class="ps-card-head">
                <h3>원클릭 양방향 제어 · 도구 역할</h3>
                <span class="ps-card-tag">${state.busyAction ? "실행중..." : "1-CLICK"}</span>
              </div>

              <div class="ps-action-stack">
                <button type="button" class="ps-action-btn primary" data-bridge-cmd="send_to_painter" ${!blenderOk ? "disabled" : ""}>
                  <strong><span>1. Substance Painter로 보내기</span><span>FBX</span></strong>
                  <span>선택 메시(또는 원점 임시 복사본) + _high 자동 동봉</span>
                </button>
                <button type="button" class="ps-action-btn" data-bridge-cmd="bake_and_send" ${!blenderOk ? "disabled" : ""}>
                  <strong><span>2. 트랜스폼·베이크 정리 후 전송</span><span>FIX + SEND</span></strong>
                  <span>미적용 스케일/누락 베이크 맵을 자동 처리 후 전송</span>
                </button>
                <button type="button" class="ps-action-btn teal" data-bridge-cmd="replace_instances" ${!blenderOk ? "disabled" : ""}>
                  <strong><span>3. 제자리 교체 (+모든 Alt+D/컬렉션)</span><span>REPLACE</span></strong>
                  <span>Painter 최신 메시+텍스처로 모든 인스턴스 제자리 업그레이드</span>
                </button>
                <button type="button" class="ps-action-btn" data-bridge-cmd="pull_textures" ${!blenderOk ? "disabled" : ""}>
                  <strong><span>4. 텍스처만 즉시 불러오기</span><span>TEXTURES</span></strong>
                  <span>지오메트리는 유지하고 PBR 텍스처 세트·채널만 갱신</span>
                </button>
                <button type="button" class="ps-action-btn" data-bridge-cmd="send_to_unreal" ${!blenderOk ? "disabled" : ""}>
                  <strong><span>5. Unreal Engine (.glb) 내보내기</span><span>UE5 GLB</span></strong>
                  <span>glTF Occlusion + OpenGL Normal 자동 변환 포함</span>
                </button>
                <button type="button" class="ps-btn-sm" data-bridge-cmd="open_pipeline_studio" ${!blenderOk ? "disabled" : ""}>
                  Blender 창 안에 Atlas Pipeline Studio 열기
                </button>
              </div>

              <div class="ps-role-table">
                ${TOOL_ROLES.map(
                  role => `
                  <div class="ps-role-item ${role.tone}">
                    <b>${escapeHtml(role.title)}</b>
                    <small>${escapeHtml(role.body)}</small>
                  </div>`
                ).join("")}
              </div>
            </section>
          </div>
        </div>
        ${lightboxHtml}
      </div>
    `;
  }

  async function refreshStatus(silent = false) {
    if (inFlightStatus || state.isDisposed) return;
    inFlightStatus = true;
    try {
      const json = await apiGet("/__api/blender_bridge/status");
      state.statusData = json;
      state.loading = false;
      if (!silent) {
        if (json.blender_connected && json.blender_state) {
          const bs = json.blender_state;
          state.bannerText = `연결됨 · Blender ${bs.blender_version} (${bs.active_object || "선택 없음"}, 영향 인스턴스 ${bs.total_affected_instances || 0}개)`;
          state.bannerTone = "success";
        } else {
          state.bannerText = "Blender 실시간 브릿지(:29877) 대기 중 — 기존 Exchange 아티팩트만 표시하고 있습니다.";
          state.bannerTone = "warn";
        }
      }
      render();
    } catch (err) {
      state.loading = false;
      state.bannerText = `상태 조회 실패: ${err.message}`;
      state.bannerTone = "warn";
      render();
    } finally {
      inFlightStatus = false;
    }
  }

  async function execCommand(command, params = {}) {
    if (state.busyAction) return;
    state.busyAction = command;
    state.bannerText = `Blender 명령 실행 중: ${command}...`;
    state.bannerTone = "normal";
    render();
    try {
      const resp = await apiPost("/__api/blender_bridge/exec", { command, params });
      if (resp.state) {
        state.statusData = { ...(state.statusData || {}), blender_connected: true, blender_state: resp.state };
      }
      state.bannerText = resp.message || resp.error || (resp.ok ? "완료" : "실패");
      state.bannerTone = resp.ok ? "success" : "warn";
    } catch (err) {
      state.bannerText = `명령 실행 실패: ${err.message}`;
      state.bannerTone = "warn";
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function onClick(event) {
    const target = event.target.closest("button, [data-lightbox-backdrop]");
    if (!target || !root.contains(target)) return;

    if (target.dataset.closeLightbox || (target.dataset.lightboxBackdrop && event.target === target)) {
      state.lightbox = null;
      render();
      return;
    }
    if (target.dataset.previewUrl) {
      state.lightbox = {
        url: target.dataset.previewUrl,
        title: target.dataset.previewTitle || "Texture Preview",
        path: target.dataset.previewPath || "",
      };
      render();
      return;
    }
    if (target.dataset.stageId) {
      state.highlightedCol = target.dataset.stageId;
      render();
      return;
    }
    if (target.dataset.togglePoll) {
      state.autoPoll = !state.autoPoll;
      resetTimer();
      render();
      return;
    }
    if (target.dataset.refreshNow) {
      await refreshStatus(false);
      return;
    }
    if (target.dataset.openExportDir) {
      const resp = await apiGet("/__api/blender_bridge/open_export_dir");
      state.bannerText = `Exchange 폴더 열기: ${resp.export_dir || ""}`;
      state.bannerTone = "success";
      render();
      return;
    }
    if (target.dataset.syncAddons) {
      state.bannerText = "Blender 5.0 / 5.2 / 5.3 / 5.2.5 Portable 애드온 해시 동기화 중...";
      state.bannerTone = "normal";
      render();
      const resp = await apiPost("/__api/blender_bridge/sync_addons", {});
      state.bannerText = resp.message || (resp.ok ? "동기화 완료" : "동기화 실패");
      state.bannerTone = resp.ok ? "success" : "warn";
      render();
      return;
    }
    if (target.dataset.launchBlender) {
      const exe = state.selectedBlenderExe ? `?exe=${encodeURIComponent(state.selectedBlenderExe)}` : "";
      const resp = await apiGet(`/__api/blender_bridge/launch_blender${exe}`);
      state.bannerText = resp.message || "Blender 실행 요청 완료";
      state.bannerTone = resp.ok ? "success" : "warn";
      render();
      return;
    }
    if (target.dataset.focusObject) {
      await execCommand("focus_object", { name: target.dataset.focusObject });
      return;
    }
    if (target.dataset.previewChannel) {
      await execCommand("set_preview_channel", { channel: target.dataset.previewChannel });
      return;
    }
    if (target.dataset.prefKey) {
      await execCommand("set_pref", { key: target.dataset.prefKey, value: target.dataset.prefVal === "1" });
      return;
    }
    if (target.dataset.bridgeCmd) {
      await execCommand(target.dataset.bridgeCmd, {});
    }
  }

  function onChange(event) {
    const sel = event.target.closest("[data-blender-select]");
    if (sel) {
      state.selectedBlenderExe = sel.value;
    }
  }

  function onKeyDown(event) {
    if (event.key === "Escape" && state.lightbox) {
      state.lightbox = null;
      render();
    }
  }

  function resetTimer() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (state.autoPoll && !state.isDisposed && !context.disablePolling) {
      pollTimer = setInterval(() => {
        if (typeof document !== "undefined" && document.hidden) return;
        refreshStatus(true);
      }, POLL_INTERVAL_MS);
    }
  }

  root.addEventListener("click", onClick);
  root.addEventListener("change", onChange);
  globalThis.window?.addEventListener("keydown", onKeyDown);

  render();
  refreshStatus(false);
  resetTimer();

  return {
    snapshot() {
      return {
        autoPoll: state.autoPoll,
        selectedBlenderExe: state.selectedBlenderExe,
        highlightedCol: state.highlightedCol,
        lightbox: state.lightbox,
      };
    },
    canReload() {
      return !state.busyAction;
    },
    dispose() {
      state.isDisposed = true;
      if (pollTimer) clearInterval(pollTimer);
      root.removeEventListener("click", onClick);
      root.removeEventListener("change", onChange);
      globalThis.window?.removeEventListener("keydown", onKeyDown);
    },
  };
}
