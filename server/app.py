"""Optional LAN/mobile companion server (FastAPI + uvicorn)."""
import threading
import time

from server.api import CompanionAPI, CompanionError

MOBILE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>Lingua Lab companion</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;background:#101714;color:#e8f2ec}
main{max-width:520px;margin:0 auto;padding:18px}
h1{font-size:20px;letter-spacing:.08em;text-transform:uppercase;color:#9fd3b8;margin:6px 0 14px}
.card{background:#18231e;border:1px solid #2b3b32;border-radius:14px;padding:20px;margin-bottom:14px}
.front{font-size:30px;font-weight:700;margin:6px 0 16px}
.back{font-size:22px;color:#b7e3c9;margin:6px 0 16px}
button{font:inherit;border:0;border-radius:10px;padding:12px 14px;background:#244434;color:#e8f2ec;margin:4px 4px 0 0}
button.primary{background:#2f7a55;font-weight:700}button:active{transform:translateY(1px)}
input{font:inherit;width:100%;padding:12px;border-radius:10px;border:1px solid #33473b;background:#0d1511;color:#e8f2ec}
.muted{color:#8fa79a;font-size:13px}.row{display:flex;gap:8px;flex-wrap:wrap}
.rate button{flex:1;min-width:70px}audio{width:100%;margin:8px 0}
</style></head><body><main>
<h1>Lingua Lab</h1>
<div id="login" class="card"><p>Enter the PIN shown in the desktop app's Connection tab.</p>
<input id="pin" type="password" inputmode="numeric" autocomplete="current-password" placeholder="PIN">
<p><button class="primary" id="enter">Open</button></p><p class="muted" id="login-note"></p></div>
<div id="app" hidden>
  <div class="card"><div class="muted" id="meta"></div>
    <div class="front" id="front"></div><div class="back" id="back" hidden></div>
    <audio id="audio" controls hidden></audio>
    <div class="row"><button class="primary" id="reveal">Show answer</button>
    <button id="refresh">Next due</button></div>
    <div class="row rate" id="ratings" hidden>
      <button data-r="1">Again</button><button data-r="2">Hard</button>
      <button data-r="3">Good</button><button data-r="4">Easy</button>
    </div>
    <p class="muted" id="note"></p>
  </div>
  <p class="muted">Read-only beyond the review you submit. Data stays on the desktop.</p>
</div>
<script>
const $ = id => document.getElementById(id);
let token = sessionStorage.getItem("lingua-pin") || "";
let card = null;
async function api(path, options = {}) {
  const response = await fetch(path, {...options, headers: {"Authorization": "Bearer " + token, "Content-Type": "application/json", ...(options.headers || {})}});
  if (response.status === 401) { showLogin("That PIN was not accepted."); throw new Error("unauthorized"); }
  if (!response.ok) { const detail = await response.text(); throw new Error(detail || "Request failed"); }
  return response;
}
function showLogin(note = "") {
  $("login").hidden = false; $("app").hidden = true; $("login-note").textContent = note; sessionStorage.removeItem("lingua-pin");
  token = "";
}
async function loadDue() {
  const response = await api("/api/due"); const rows = await response.json();
  $("note").textContent = rows.length ? "" : "No cards are due right now.";
  if (!rows.length) { card = null; $("front").textContent = "All caught up."; $("back").hidden = true; $("ratings").hidden = true; $("audio").hidden = true; return; }
  card = rows[0]; $("front").textContent = card.front; $("back").textContent = card.back; $("back").hidden = true;
  $("ratings").hidden = true; $("reveal").hidden = false;
  $("meta").textContent = card.language + " · " + card.topic + " · due " + new Date(card.due * 1000).toLocaleString();
  if (card.audio) { $("audio").src = "/api/audio/" + encodeURIComponent(card.id) + "?token=" + encodeURIComponent(token); $("audio").hidden = false; }
  else { $("audio").hidden = true; $("audio").removeAttribute("src"); }
}
async function rate(rating) {
  if (!card) return;
  try {
    const response = await api("/api/review", {method: "POST", body: JSON.stringify({card_id: card.id, rating})});
    const result = await response.json();
    $("note").textContent = "Saved. Next due " + new Date(result.due * 1000).toLocaleString() + ".";
    await loadDue();
  } catch (error) { $("note").textContent = "Could not save that review."; }
}
$("enter").onclick = async () => {
  token = $("pin").value.trim();
  try { await api("/api/status"); sessionStorage.setItem("lingua-pin", token); $("login").hidden = true; $("app").hidden = false; loadDue(); }
  catch (error) { $("login-note").textContent = "Could not open. Check the PIN and the address."; }
};
$("reveal").onclick = () => { $("back").hidden = false; $("ratings").hidden = false; $("reveal").hidden = true; };
$("refresh").onclick = () => loadDue();
document.querySelectorAll("[data-r]").forEach(button => button.onclick = () => rate(Number(button.dataset.r)));
if (token) { api("/api/status").then(() => { $("login").hidden = true; $("app").hidden = false; loadDue(); }).catch(() => {}); }
</script></main></body></html>
"""


def create_app(api: CompanionAPI):
    """Build the FastAPI app. Raises a clear error when FastAPI is missing."""
    try:
        from fastapi import Body, FastAPI, HTTPException, Request
        from fastapi.responses import FileResponse, HTMLResponse
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise RuntimeError("The companion server needs FastAPI and uvicorn: pip install .[companion]") from exc

    app = FastAPI(title="Lingua Lab companion", docs_url=None, redoc_url=None, openapi_url=None)
    failures: dict[str, list[float]] = {}
    failure_lock = threading.Lock()

    def require(request: Request, allow_query: bool = False) -> None:
        value = request.headers.get("authorization")
        if not value and allow_query:
            value = request.query_params.get("token")
        host = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with failure_lock:
            recent = [stamp for stamp in failures.get(host, []) if now - stamp < 60]
            failures[host] = recent
            if len(recent) >= 5:
                raise HTTPException(status_code=429, detail="Too many PIN attempts. Wait one minute.")
        if not api.check_token(value):
            with failure_lock:
                failures.setdefault(host, []).append(now)
            raise HTTPException(status_code=401, detail="PIN required")
        with failure_lock:
            failures.pop(host, None)

    @app.get("/", response_class=HTMLResponse)
    def home():
        return HTMLResponse(MOBILE_HTML)

    @app.get("/api/status")
    def status(request: Request):
        require(request)
        return api.stats()

    @app.get("/api/due")
    def due(request: Request, limit: int = 60):
        require(request)
        return api.due(limit)

    @app.post("/api/review")
    def review(request: Request, payload: dict = Body(...)):
        require(request)
        try:
            return api.review(str(payload.get("card_id") or ""), payload.get("rating"))
        except CompanionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @app.get("/api/audio/{card_id}")
    def audio(card_id: str, request: Request):
        require(request, allow_query=True)
        path = api.audio_for(card_id)
        if path is None:
            raise HTTPException(status_code=404, detail="no audio for that card")
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    return app


class CompanionServer:
    """Run uvicorn on a background thread, with a clean stop."""

    def __init__(self, api: CompanionAPI, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.api = api
        self.host = host
        self.port = int(port)
        self._server = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self.error = ""

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> str:
        if self.running:
            return f"http://{self.host}:{self.port}/"
        try:
            import uvicorn
        except ImportError as exc:
            raise RuntimeError("The companion server needs uvicorn: pip install .[companion]") from exc
        app = create_app(self.api)
        config = uvicorn.Config(app, host=self.host, port=self.port, log_level="warning", access_log=False)
        self._server = uvicorn.Server(config)
        self._ready.clear()
        self.error = ""

        def run() -> None:
            try:
                self._server.run()
            except BaseException as exc:  # noqa: BLE001 - surfaced in the window
                self.error = str(exc) or "The server stopped before it was ready."
            finally:
                self._ready.set()

        self._thread = threading.Thread(target=run, name="lingua-companion", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self._server.started:
                return f"http://{self.host}:{self.port}/"
            if self._ready.is_set():
                break
            time.sleep(0.05)
        self.stop()
        raise RuntimeError(self.error or f"The server could not listen on {self.host}:{self.port}.")

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None
        self._server = None


__all__ = ["MOBILE_HTML", "CompanionServer", "create_app"]
