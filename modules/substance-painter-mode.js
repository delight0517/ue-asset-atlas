export const moduleId = "substance-painter-mode";
export const contractVersion = 1;

export function init({ activity }, restoredState = {}) {
  const styleId = "substance-painter-mode";
  const styleHash = "substance-painter-mode-css-v1";
  const existingStyle = document.querySelector(`link[data-module-style="${styleId}"]`);
  let styleReady;
  if (existingStyle?.dataset.hash === styleHash && existingStyle.sheet) {
    styleReady = Promise.resolve(true);
  } else {
    existingStyle?.remove();
    const style = document.createElement("link");
    style.rel = "stylesheet";
    style.dataset.moduleStyle = styleId;
    style.dataset.hash = styleHash;
    const styleUrl = new URL("/modules/substance-painter-mode.css", location.href);
    styleUrl.searchParams.set("v", styleHash);
    style.href = styleUrl.href;
    styleReady = new Promise(resolve => {
      style.onload = () => resolve(true);
      style.onerror = () => resolve(false);
    });
    document.head.append(style);
  }
  const abort = new AbortController();
  const { signal } = abort;
  let dialog = null;
  let frame = null;
  let sessionStarted = false;
  let isOpen = false;
  let endActivity = null;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "sp-mode-launch";
  button.textContent = "🎨 Texture Paint";
  button.setAttribute("aria-haspopup", "dialog");
  button.setAttribute("aria-expanded", "false");
  button.title = "Open the Painter-like texture workspace";

  function closeDialog() {
    if (!dialog) return;
    dialog.hidden = true;
    isOpen = false;
    button.setAttribute("aria-expanded", "false");
    endActivity?.();
    endActivity = null;
    button.focus({ preventScroll: true });
  }
  function finishSession() {
    if (sessionStarted && !window.confirm("Texture Paint 세션을 끝낼까요? 저장하지 않은 작업은 브라우저 안에만 남아 있을 수 있습니다.")) return;
    closeDialog();
    frame?.remove();
    dialog?.remove();
    frame = null;
    dialog = null;
    sessionStarted = false;
  }
  async function openDialog() {
    if (!await styleReady) {
      const status = document.getElementById("module-update-status");
      if (status) { status.hidden = false; status.textContent = "Painter mode styles failed to load."; }
      return;
    }
    if (!dialog) {
      dialog = document.createElement("section");
      dialog.className = "sp-mode-dialog";
      dialog.setAttribute("role", "dialog");
      dialog.setAttribute("aria-modal", "true");
      dialog.setAttribute("aria-label", "Texture Paint workspace");
      const bar = document.createElement("header");
      bar.className = "sp-mode-bar";
      const title = document.createElement("strong");
      title.textContent = "Texture Paint · TextureCraft";
      const hint = document.createElement("span");
      hint.textContent = "Ctrl/⌘+Shift+E exports textures · Ctrl/⌘+S saves the project";
      const end = document.createElement("button");
      end.type = "button";
      end.textContent = "세션 종료";
      end.addEventListener("click", finishSession, { signal });
      bar.append(title, hint, end);
      frame = document.createElement("iframe");
      frame.className = "sp-mode-frame";
      frame.title = "TextureCraft painting workspace";
      frame.allow = "webgpu; clipboard-read; clipboard-write";
      frame.src = "/texture-paint/index.html?webgl";
      frame.addEventListener("load", () => { sessionStarted = true; }, { once: true, signal });
      dialog.append(bar, frame);
      document.body.append(dialog);
      dialog.addEventListener("keydown", event => {
        if (event.key === "Escape") { event.preventDefault(); closeDialog(); }
        if (event.key === "Tab") {
          const focusable = [...dialog.querySelectorAll("button, iframe")];
          if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable.at(-1).focus(); }
          else if (!event.shiftKey && document.activeElement === focusable.at(-1)) { event.preventDefault(); focusable[0].focus(); }
        }
      }, { signal });
    }
    dialog.hidden = false;
    isOpen = true;
    button.setAttribute("aria-expanded", "true");
    endActivity = activity?.begin?.("texture-paint-session") || null;
    dialog.querySelector("button").focus({ preventScroll: true });
  }
  const host = document.querySelector(".topbar .main-nav") || document.querySelector(".topbar");
  if (host) host.append(button);
  button.addEventListener("click", openDialog, { signal });
  if (restoredState.open) openDialog();

  return {
    snapshot: () => ({ open: isOpen, sessionStarted }),
    canReload: () => !sessionStarted,
    dispose: () => {
      if (sessionStarted) return;
      abort.abort();
      endActivity?.();
      dialog?.remove();
      button.remove();
    }
  };
}

