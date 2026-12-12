bl_info = {
    "name": "Atlas Antigravity Floating Chat",
    "author": "UE Asset Atlas",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Asset Atlas / Ctrl+Alt+A",
    "description": "Opens a lightweight floating Antigravity AI chat popup beside Blender with live scene context",
    "category": "Development",
}

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

_CTX_CACHE_PATH = os.path.join(tempfile.gettempdir(), "atlas_blender_context.json")
_ATLAS_REPO_DIR = r"C:\Users\delig\Desktop\app dev\ue-asset-atlas"


def _find_agy_exe() -> str | None:
    found = shutil.which("agy")
    if found:
        return found
    cand = os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.EXE")
    return cand if os.path.isfile(cand) else None


def _query_blender_mcp_scene(host: str = "127.0.0.1", port: int = 9876) -> dict | None:
    try:
        with socket.create_connection((host, port), timeout=0.6) as sock:
            sock.sendall((json.dumps({"type": "get_scene_info", "params": {}}) + "\n").encode("utf-8"))
            data = b""
            sock.settimeout(0.8)
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if b"\n" in data:
                    break
            if data:
                return json.loads(data.decode("utf-8").splitlines()[0])
    except Exception:
        return None
    return None


def _run_popup_app():
    import tkinter as tk
    from tkinter import scrolledtext

    BG = "#181512"
    PANEL = "#231e19"
    ACCENT = "#d4884e"
    TEXT = "#f5efe6"
    MUTED = "#bfaea0"
    USER_BG = "#2e261f"

    state = {"conv_id": None, "busy": False}
    agy_exe = _find_agy_exe()

    root = tk.Tk()
    root.title("Antigravity · Blender Assistant")
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    w, h = 430, 620
    x = max(20, sw - w - 28)
    y = max(40, (sh - h) // 2)
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.configure(bg=BG)
    root.attributes("-topmost", True)

    # Header bar
    hdr = tk.Frame(root, bg=PANEL, padx=10, pady=8)
    hdr.pack(fill="x")
    tk.Label(
        hdr,
        text="ANTIGRAVITY × BLENDER",
        bg=PANEL,
        fg=ACCENT,
        font=("Segoe UI", 10, "bold"),
    ).pack(side="left")

    topmost_var = tk.BooleanVar(value=True)
    tk.Checkbutton(
        hdr,
        text="Pin Top",
        variable=topmost_var,
        command=lambda: root.attributes("-topmost", bool(topmost_var.get())),
        bg=PANEL,
        fg=MUTED,
        selectcolor=BG,
        activebackground=PANEL,
        activeforeground=TEXT,
        font=("Segoe UI", 8),
    ).pack(side="right")

    def _new_chat():
        state["conv_id"] = None
        chat_log.configure(state="normal")
        chat_log.delete("1.0", "end")
        chat_log.insert("end", "[새 대화 시작]\n블렌더 작업 요청을 입력하세요.\n\n", "sys")
        chat_log.configure(state="disabled")

    tk.Button(
        hdr,
        text="New Chat",
        command=_new_chat,
        bg=BG,
        fg=TEXT,
        relief="flat",
        padx=8,
        pady=2,
        font=("Segoe UI", 8),
    ).pack(side="right", padx=(0, 6))

    # Live context label
    ctx_var = tk.StringVar(value="Blender Context: 확인 중...")
    tk.Label(
        root,
        textvariable=ctx_var,
        bg=BG,
        fg=MUTED,
        anchor="w",
        padx=10,
        pady=4,
        font=("Segoe UI", 8),
    ).pack(fill="x")

    def _refresh_context_label():
        mcp = _query_blender_mcp_scene()
        if mcp and mcp.get("status") == "success":
            res = mcp.get("result", {})
            active = res.get("active_object") or "None"
            mode = res.get("mode") or "OBJECT"
            count = res.get("object_count", "?")
            ctx_var.set(f"Live MCP(9876) · Active: {active} ({mode}) · Objs: {count}")
        elif os.path.isfile(_CTX_CACHE_PATH):
            try:
                cached = json.load(open(_CTX_CACHE_PATH, encoding="utf-8"))
                ctx_var.set(
                    f"Cached · Active: {cached.get('active_object', 'None')} ({cached.get('mode', 'OBJECT')})"
                )
            except Exception:
                ctx_var.set("Blender Context: 연결 대기 (MCP 9876 미활성)")
        else:
            ctx_var.set("Blender Context: 연결 대기 (MCP 9876 미활성)")
        root.after(2500, _refresh_context_label)

    # Chat log
    chat_log = scrolledtext.ScrolledText(
        root,
        bg=PANEL,
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        wrap="word",
        padx=10,
        pady=8,
        font=("Segoe UI", 9),
    )
    chat_log.pack(fill="both", expand=True, padx=10, pady=(2, 6))
    chat_log.tag_config("user", foreground=ACCENT, font=("Segoe UI", 9, "bold"))
    chat_log.tag_config("sys", foreground=MUTED, font=("Segoe UI", 8, "italic"))
    chat_log.tag_config("bot", foreground=TEXT, font=("Segoe UI", 9))
    chat_log.insert(
        "end",
        "블렌더 옆 Antigravity 미니 채팅창입니다.\n요청을 입력하면 현재 블렌더 씬 컨텍스트와 함께 Antigravity에 전달됩니다.\n\n",
        "sys",
    )
    chat_log.configure(state="disabled")

    def _append(tag: str, msg: str):
        chat_log.configure(state="normal")
        chat_log.insert("end", msg, tag)
        chat_log.see("end")
        chat_log.configure(state="disabled")

    # Quick-action chips
    chips = tk.Frame(root, bg=BG, padx=10)
    chips.pack(fill="x", pady=(0, 6))

    def _send_prompt(raw_text: str):
        text = raw_text.strip()
        if not text or state["busy"]:
            return
        if not agy_exe:
            _append("sys", "[오류] agy.EXE를 찾을 수 없습니다.\n\n")
            return
        state["busy"] = True
        send_btn.configure(state="disabled", text="Running...")
        _append("user", f"You: {text}\n")
        _append("sys", "Antigravity가 작업 중입니다...\n")

        def _worker():
            ctx_snap = _query_blender_mcp_scene()
            if not ctx_snap and os.path.isfile(_CTX_CACHE_PATH):
                try:
                    ctx_snap = json.load(open(_CTX_CACHE_PATH, encoding="utf-8"))
                except Exception:
                    ctx_snap = {}
            prompt = (
                f"[Blender Popup Request]\n"
                f"Blender Live Context: {json.dumps(ctx_snap, ensure_ascii=False)}\n"
                f"User Request: {text}"
            )
            cmd = [agy_exe, "-p", prompt, "--output-format", "json", "--mode", "auto"]
            if os.path.isdir(_ATLAS_REPO_DIR):
                cmd.extend(["--add-dir", _ATLAS_REPO_DIR])
            if state["conv_id"]:
                cmd.extend(["--conversation", state["conv_id"]])
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=300,
                )
                out = (proc.stdout or "").strip()
                reply_text = out
                try:
                    data = json.loads(out)
                    if data.get("conversation_id"):
                        state["conv_id"] = data["conversation_id"]
                    reply_text = data.get("response") or data.get("error") or out
                except Exception:
                    if proc.stderr:
                        reply_text = out or proc.stderr.strip()
                root.after(0, lambda: _finish_reply(reply_text))
            except Exception as exc:
                root.after(0, lambda: _finish_reply(f"[실행 오류] {exc}"))

        def _finish_reply(reply_text: str):
            _append("bot", f"Antigravity: {reply_text.strip()}\n\n")
            state["busy"] = False
            send_btn.configure(state="normal", text="Send")

        threading.Thread(target=_worker, daemon=True).start()

    for label, preset in (
        ("Stitch & Split", "현재 블렌더 선택 오브젝트의 닿은 면을 Continuous Stitch & Clean Split 해줘."),
        ("Stylized Bake", "현재 블렌더 오브젝트에 Stylized Painterly 셰이더를 생성하고 베이킹해줘."),
        ("Polygon Fill", "현재 블렌더에서 Polygon Fill(4) 모드를 활성화해줘."),
        ("Clean Verts", "현재 블렌더 메시의 불필요한 콜리니어 버텍스를 정리해줘."),
    ):
        tk.Button(
            chips,
            text=label,
            command=lambda p=preset: _send_prompt(p),
            bg=USER_BG,
            fg=MUTED,
            relief="flat",
            padx=6,
            pady=2,
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(0, 4))

    # Input box + Send
    inp_frame = tk.Frame(root, bg=BG, padx=10, pady=8)
    inp_frame.pack(fill="x")
    entry = tk.Text(
        inp_frame,
        height=3,
        bg=PANEL,
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        wrap="word",
        font=("Segoe UI", 9),
    )
    entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

    def _on_send():
        txt = entry.get("1.0", "end").strip()
        if txt:
            entry.delete("1.0", "end")
            _send_prompt(txt)

    def _on_return(event):
        if not (event.state & 0x1):  # Enter without Shift sends
            _on_send()
            return "break"
        return None

    entry.bind("<Return>", _on_return)

    send_btn = tk.Button(
        inp_frame,
        text="Send",
        command=_on_send,
        bg=ACCENT,
        fg=BG,
        relief="flat",
        padx=14,
        pady=14,
        font=("Segoe UI", 9, "bold"),
    )
    send_btn.pack(side="right")

    _refresh_context_label()
    root.mainloop()


if __name__ == "__main__" and "--popup" in sys.argv:
    _run_popup_app()
else:
    import addon_utils
    import bpy

    _addon_keymaps = []

    def _write_blender_context_cache(context):
        obj = getattr(context, "active_object", None)
        payload = {
            "blend_file": bpy.data.filepath or "",
            "active_object": obj.name if obj else None,
            "mode": obj.mode if obj else "OBJECT",
            "selected_objects": [o.name for o in getattr(context, "selected_objects", ())],
            "materials": [m.name for m in (obj.data.materials if obj and obj.type == "MESH" else ()) if m],
        }
        try:
            with open(_CTX_CACHE_PATH, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _find_system_pythonw() -> str | None:
        return shutil.which("pythonw") or shutil.which("python")

    class WM_OT_atlas_open_antigravity_chat(bpy.types.Operator):
        """Open a small floating Antigravity AI chat popup beside Blender."""

        bl_idname = "wm.atlas_open_antigravity_chat"
        bl_label = "Open Antigravity Chat Popup"
        bl_options = {"REGISTER"}

        def execute(self, context):
            _write_blender_context_cache(context)
            try:
                addon_utils.enable("blender_game_mcp_bridge", default_set=False, persistent=False)
                if hasattr(bpy.ops, "atlas") and hasattr(bpy.ops.atlas, "mcp_bridge_start"):
                    bpy.ops.atlas.mcp_bridge_start("EXEC_DEFAULT")
            except Exception:
                pass

            py_exe = _find_system_pythonw()
            if not py_exe:
                self.report({"ERROR"}, "System pythonw/python not found for Tkinter popup.")
                return {"CANCELLED"}

            subprocess.Popen(
                [py_exe, os.path.abspath(__file__), "--popup"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0),
                close_fds=True,
            )
            self.report({"INFO"}, "Opened Antigravity floating chat popup beside Blender.")
            return {"FINISHED"}

    class VIEW3D_PT_atlas_antigravity_chat(bpy.types.Panel):
        bl_label = "Antigravity Chat"
        bl_idname = "VIEW3D_PT_atlas_antigravity_chat"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Asset Atlas"

        def draw(self, context):
            layout = self.layout
            box = layout.box()
            box.label(text="Antigravity 미니 채팅창", icon="CONSOLE")
            box.operator(
                WM_OT_atlas_open_antigravity_chat.bl_idname,
                text="Open Chat Popup (Ctrl+Alt+A)",
                icon="WINDOW",
            )

    _CLASSES = (
        WM_OT_atlas_open_antigravity_chat,
        VIEW3D_PT_atlas_antigravity_chat,
    )

    def register():
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
        wm = bpy.context.window_manager
        kc = wm.keyconfigs.addon if wm else None
        if kc is not None:
            km = kc.keymaps.new(name="Window", space_type="EMPTY")
            kmi = km.keymap_items.new(
                WM_OT_atlas_open_antigravity_chat.bl_idname,
                type="A",
                value="PRESS",
                ctrl=True,
                alt=True,
            )
            _addon_keymaps.append((km, kmi))

    def unregister():
        for km, kmi in _addon_keymaps:
            try:
                km.keymap_items.remove(kmi)
            except Exception:
                pass
        _addon_keymaps.clear()
        for cls in reversed(_CLASSES):
            bpy.utils.unregister_class(cls)
