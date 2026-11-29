"""Testler için sahte OpenAI uyumlu sunucu (127.0.0.1, akışlı yanıt destekli)."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeLLM:
    def __init__(self, reply_fn=None, reasoning: str = "", think_tags: bool = False, chunk: int = 7,
                 delay: float = 0.0, model: str = "sahte-model"):
        self.reply_fn = reply_fn or (lambda body: "Merhaba, ben Feride.")
        self.reasoning = reasoning
        self.think_tags = think_tags
        self.chunk = chunk
        self.delay = delay
        self.model = model
        self.requests: list[dict] = []
        self.status_override: tuple[int, str] | None = None
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.rstrip("/") == "/v1/models":
                    body = json.dumps({"object": "list", "data": [{"id": fake.model}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                fake.requests.append(body)
                if fake.status_override:
                    code, text = fake.status_override
                    data = text.encode()
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                reply = fake.reply_fn(body)
                if fake.think_tags:
                    reply = "<think>önce düşüneyim</think>" + reply
                if not body.get("stream"):
                    data = json.dumps({"choices": [{"message": {"role": "assistant", "content": reply}}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    if fake.reasoning:
                        self._ev({"choices": [{"delta": {"reasoning_content": fake.reasoning}}]})
                    for i in range(0, len(reply), fake.chunk):
                        if fake.delay:
                            time.sleep(fake.delay)
                        self._ev({"choices": [{"delta": {"content": reply[i:i + fake.chunk]}}]})
                    self._ev({"choices": [{"delta": {}, "finish_reason": "stop"}]})
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                self.close_connection = True

            def _ev(self, obj):
                self.wfile.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def profile(self, **kw) -> dict:
        p = {"ad": "sahte", "base_url": self.url, "model": "", "api_key": "", "dusunme_kapali": True}
        p.update(kw)
        return p
