"""OpenAI uyumlu yerel model istemcisi (llama-server vb.): akışlı yanıt, düşünme kapatma, iptal."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Iterator
from urllib.parse import urlparse


class LlmError(Exception):
    """unavailable: sunucu kapalı ya da model henüz yükleniyor (iş biraz sonra yeniden denenebilir)."""

    def __init__(self, message: str = "", unavailable: bool = False):
        super().__init__(message)
        self.unavailable = unavailable


def _is_local(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1") or host.endswith(".localhost")


class ThinkFilter:
    """Akış içinde <think>...</think> bloklarını ayıklar (parçalar etiket ortasında bölünse bile)."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.buf = ""
        self.inside = False

    def feed(self, text: str) -> str:
        self.buf += text
        out = []
        while self.buf:
            if self.inside:
                j = self.buf.find(self.CLOSE)
                if j < 0:
                    keep = len(self.CLOSE) - 1
                    self.buf = self.buf[-keep:] if len(self.buf) > keep else self.buf
                    return "".join(out)
                self.buf = self.buf[j + len(self.CLOSE):]
                self.inside = False
            else:
                j = self.buf.find(self.OPEN)
                if j < 0:
                    # etiketin başlangıcı olabilecek son birkaç karakteri sakla
                    safe = len(self.buf)
                    for k in range(1, len(self.OPEN)):
                        if self.buf.endswith(self.OPEN[:k]):
                            safe = len(self.buf) - k
                            break
                    out.append(self.buf[:safe])
                    self.buf = self.buf[safe:]
                    return "".join(out)
                out.append(self.buf[:j])
                self.buf = self.buf[j + len(self.OPEN):]
                self.inside = True
        return "".join(out)

    def flush(self) -> str:
        rest = "" if self.inside else self.buf
        self.buf = ""
        return rest


class LlmClient:
    def __init__(self, profile: dict, timeout: float = 900.0, allow_remote: bool = False):
        self.base = (profile.get("base_url") or "http://127.0.0.1:8080/v1").rstrip("/")
        if not allow_remote and not _is_local(self.base):
            raise LlmError(f"Yalnızca yerel uç noktalara izin var: {self.base}")
        self.model = profile.get("model") or ""
        self.api_key = profile.get("api_key") or ""
        self.no_think = profile.get("dusunme_kapali", True)
        self.timeout = timeout
        self.name = profile.get("ad") or self.base

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _open(self, path: str, body: dict | None = None, timeout: float | None = None):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, headers=self._headers(),
                                     method="GET" if body is None else "POST")
        try:
            return urllib.request.urlopen(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="replace")[:400]
            except OSError:
                pass
            if "exceed_context_size" in detail or "context" in detail.lower() and e.code == 400:
                raise LlmError("Bağlam penceresi doldu: istem çok uzun (sohbeti temizleyin).") from e
            if e.code == 503:  # llama-server model yüklenirken 503 "Loading model" döndürür
                raise LlmError(f"Model sunucusu henüz hazır değil (503): {detail}", unavailable=True) from e
            raise LlmError(f"Model sunucusu hata verdi ({e.code}): {detail}") from e
        except (urllib.error.URLError, OSError) as e:
            raise LlmError(f"Model sunucusuna ulaşılamadı ({self.base}): {getattr(e, 'reason', e)}",
                           unavailable=True) from e

    def models(self) -> list[str]:
        with self._open("/models", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("id") for m in data.get("data", []) if m.get("id")]

    def resolve_model(self) -> str:
        if not self.model:
            ids = self.models()
            if not ids:
                raise LlmError("Sunucu hiç model bildirmedi")
            self.model = ids[0]
        return self.model

    def health(self) -> dict:
        try:
            ids = self.models()
            return {"ok": True, "modeller": ids, "secili": self.model or (ids[0] if ids else "")}
        except LlmError as e:
            return {"ok": False, "hata": str(e)}

    def _body(self, messages, temperature, max_tokens, stream) -> dict:
        body = {"model": self.resolve_model(), "messages": messages, "stream": stream,
                "temperature": temperature, "max_tokens": max_tokens, "cache_prompt": True}
        if self.no_think:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        return body

    def stream_chat(self, messages: list[dict], temperature: float = 0.6, max_tokens: int = 700,
                    cancel: threading.Event | None = None, on_reasoning=None) -> Iterator[str]:
        """İçerik parçalarını üretir; düşünme (reasoning_content / <think>) çıktıya karışmaz."""
        flt = ThinkFilter()
        resp = self._open("/chat/completions", self._body(messages, temperature, max_tokens, True))
        try:
            for raw in resp:
                if cancel is not None and cancel.is_set():
                    return
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if obj.get("error"):
                    raise LlmError(str(obj["error"].get("message") if isinstance(obj["error"], dict) else obj["error"]))
                for ch in obj.get("choices") or []:
                    delta = ch.get("delta") or {}
                    if delta.get("reasoning_content") and on_reasoning:
                        on_reasoning(delta["reasoning_content"])
                    piece = delta.get("content")
                    if piece:
                        out = flt.feed(piece)
                        if out:
                            yield out
            rest = flt.flush()
            if rest:
                yield rest
        finally:
            resp.close()

    def chat(self, messages: list[dict], temperature: float = 0.3, max_tokens: int = 700,
             cancel: threading.Event | None = None) -> str:
        return "".join(self.stream_chat(messages, temperature, max_tokens, cancel)).strip()


class ServerLocks:
    """Aynı sunucuya aynı anda tek istek (llama-server tek yuva); farklı sunucular paralel."""

    def __init__(self):
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def get(self, base_url: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(base_url.rstrip("/"), threading.Lock())
