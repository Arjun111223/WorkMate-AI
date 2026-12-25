"""Optional local API (FastAPI + WebSocket) so scripts or other apps on this PC
can send requests to WorkMate and watch its progress.

* Listens on 127.0.0.1 only.
* Every call needs the token stored in data/api_token.txt
  (header ``Authorization: Bearer <token>`` or ``?token=`` for the WebSocket).
* Requests go through exactly the same agent, permission checks and approvals
  as requests typed into the chat. The API cannot approve anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
import queue
import secrets
import threading
from typing import Callable

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from workmate.paths import DATA_DIR

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
PORT = 8765
TOKEN_FILE = DATA_DIR / "api_token.txt"


def api_token() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.exists():
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(tok) >= 32:
            return tok
    tok = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(tok, encoding="utf-8")
    return tok


class TaskIn(BaseModel):
    request: str


def build_app(token: str, commands: "queue.Queue", status: Callable[[], dict], hub: "EventHub"):
    app = FastAPI(title="WorkMate local API", docs_url=None, redoc_url=None, openapi_url=None)

    def auth(authorization: str = Header(default="")):
        if not secrets.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(status_code=401, detail="invalid token")

    @app.get("/api/status", dependencies=[Depends(auth)])
    def get_status():
        return status()

    @app.post("/api/tasks", dependencies=[Depends(auth)])
    def post_task(t: TaskIn):
        text = t.request.strip()
        if not text or len(text) > 4000:
            raise HTTPException(status_code=400, detail="request must be 1-4000 characters")
        commands.put(("submit", text))
        return {"accepted": True}

    @app.post("/api/stop", dependencies=[Depends(auth)])
    def post_stop():
        commands.put(("stop", "API"))
        return {"stopped": True}

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        if not secrets.compare_digest(socket.query_params.get("token", ""), token):
            await socket.close(code=4401)
            return
        await socket.accept()
        q = hub.subscribe()
        try:
            while True:
                msg = await q.get()
                await socket.send_text(msg)
        except WebSocketDisconnect:
            pass
        finally:
            hub.unsubscribe(q)

    return app


class EventHub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs.add(q)
        return q

    def unsubscribe(self, q) -> None:
        self._subs.discard(q)

    def publish(self, event) -> None:
        if self.loop is None or not self._subs:
            return
        d = event.to_dict()
        d["data"] = {k: v for k, v in d["data"].items() if k != "logged"}
        msg = json.dumps(d, default=str)

        def push():
            for q in list(self._subs):
                if not q.full():
                    q.put_nowait(msg)
        self.loop.call_soon_threadsafe(push)


class LocalServer:
    def __init__(self, status: Callable[[], dict]):
        self.commands: queue.Queue = queue.Queue()
        self.hub = EventHub()
        self._status = status
        self._server = None
        self._thread: threading.Thread | None = None
        self.error = ""

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        import uvicorn
        app = build_app(api_token(), self.commands, self._status, self.hub)
        config = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning", access_log=False)
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self.hub.loop = loop
            try:
                loop.run_until_complete(self._server.serve())
            except Exception as exc:
                self.error = str(exc)
                log.warning("local API stopped: %s", exc)
            finally:
                self.hub.loop = None
        self.error = ""
        self._thread = threading.Thread(target=run, name="workmate-api", daemon=True)
        self._thread.start()
        log.info("Local API listening on http://%s:%d", HOST, PORT)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(3)
        self._thread = None
