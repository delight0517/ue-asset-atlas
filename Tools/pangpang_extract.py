"""Extract PangPang's procedural models using a private headless browser."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading

def main():
    p = argparse.ArgumentParser()
    for name in ("game", "browser", "blender", "out"):
        p.add_argument("--" + name, required=True, type=Path)
    a = p.parse_args()
    game = a.game.resolve(strict=True)
    out = a.out.resolve()
    if game.name != "pangpang" or not (game / "world3d.js").is_file():
        raise ValueError("Expected PangPang game directory")
    if out.exists():
        raise ValueError("Output already exists")
    token = secrets.token_urlsafe(24)
    done = threading.Event()
    result = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        snapshot = Path(tmp) / "snapshot.json"
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(game.parent), **kwargs)
            def log_message(self, *args):
                pass
            def do_GET(self):
                if self.path != "/pangpang/probe-" + token:
                    return super().do_GET()
                page = """<canvas width="64" height="64"></canvas><script type="module">
                try {
                  await import('./world3d.js');
                  const w = window.PangWorld3D.create(document.querySelector('canvas'));
                  if (!w) throw Error(window.PangWorld3D.lastError);
                  const data = w.proceduralSnapshot();
                  await fetch('/result-TOKEN', {method:'POST', body:JSON.stringify(data)});
                  w.dispose();
                } catch(e) {
                  await fetch('/error-TOKEN', {method:'POST', body:String(e.stack || e)});
                }
                </script>""".replace("TOKEN", token).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(page)
            def do_POST(self):
                if self.path not in ("/result-" + token, "/error-" + token):
                    self.send_error(404)
                    return
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 8 * 1024 * 1024:
                    self.send_error(413)
                    return
                data = self.rfile.read(size)
                if self.path.startswith("/result-"):
                    try:
                        doc = json.loads(data)
                        if doc.get("schema") != "atlas.pangpang.procedural.v1":
                            raise ValueError("Invalid snapshot")
                        snapshot.write_bytes(data)
                    except Exception as e:
                        result["error"] = str(e)
                else:
                    result["error"] = data.decode("utf-8", errors="replace")
                self.send_response(200)
                self.end_headers()
                done.set()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        proc = None
        try:
            url = f"http://127.0.0.1:{server.server_port}/pangpang/probe-{token}"
            proc = subprocess.Popen([str(a.browser), "--headless=new", "--no-first-run",
                "--disable-background-networking", "--enable-unsafe-swiftshader",
                "--use-angle=swiftshader", "--user-data-dir=" + str(Path(tmp) / "profile"), url],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not done.wait(30):
                raise TimeoutError("Browser snapshot timed out")
            if result or not snapshot.exists():
                raise RuntimeError(result.get("error", "Snapshot missing"))
        finally:
            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            server.shutdown()
            server.server_close()
        script = Path(__file__).resolve().parents[1] / "Integrations/Blender/pangpang_import.py"
        subprocess.run([str(a.blender), "--background", "--factory-startup",
            "--python-exit-code", "1", "--python", str(script), "--",
            "--snapshot", str(snapshot), "--out", str(out)], check=True, timeout=120)
    print(out)

if __name__ == "__main__":
    main()
