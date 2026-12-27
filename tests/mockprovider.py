# tests/mockprovider.py
# A fake OpenAI-compatible provider for testing the brain without spending
# real quota. Each instance is scripted: a queue of responses served in order,
# then a default reply forever.
#
# Every behaviour the chain has to survive was found against a real provider
# and then reproduced here — streamed tool calls split across chunks, 429s with
# retry-after, 413s, 500s, empty completions — so a future change that breaks
# one of them fails a test instead of failing sir mid-sentence.
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Provider:
    """
    script entries (consumed in order, one per POST):
      ("status", code, retry_after)     an HTTP error, optionally with retry-after
      ("text", "hello")                 a normal reply (streamed if requested)
      ("tool", name, args_json, parts)  a tool call streamed in `parts` fragments
      ("empty",)                        HTTP 200 with no content at all
    After the script runs out, every request gets ("text", default).
    """

    def __init__(self, default="ok"):
        self.port = free_port()
        self.script = []
        self.default = default
        self.hits = 0
        self.requests = []          # bodies received, for asserting on payloads
        handler = self._handler()
        self.server = HTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.server.serve_forever,
                         kwargs={"poll_interval": 0.01}, daemon=True).start()

    def reset(self, default="ok"):
        self.script = []
        self.default = default
        self.hits = 0
        self.requests = []

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def stop(self):
        self.server.shutdown()

    def _handler(self):
        prov = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self._json(200, {"data": [{"id": "mock"}]})

            def _json(self, code, obj, headers=None):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, str(v))
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

            def _sse(self, chunks):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for c in chunks:
                    # ensure_ascii=False: real providers send raw UTF-8 bytes. The
                    # default escapes everything to \uXXXX, which would hide the
                    # ISO-8859-1 decoding bug this mock exists to reproduce.
                    self.wfile.write(
                        f"data: {json.dumps(c, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prov.hits += 1
                prov.requests.append(body)
                step = prov.script.pop(0) if prov.script else ("text", prov.default)
                stream = body.get("stream")
                kind = step[0]

                if kind == "status":
                    _, code, ra = step
                    self._json(code, {"error": {"message": f"mock {code}"}},
                               {"retry-after": ra} if ra is not None else None)
                    return
                if kind == "empty":
                    if stream:
                        self._sse([{"choices": [{"index": 0, "delta": {}}]}])
                    else:
                        self._json(200, {"choices": [{"message": {"content": ""}}]})
                    return
                if kind == "tool":
                    _, name, args, parts = step
                    n = max(1, parts)
                    size = max(1, len(args) // n)
                    pieces = [args[i:i + size] for i in range(0, len(args), size)]
                    chunks = [{"choices": [{"index": 0, "delta": {"tool_calls": [
                        {"index": 0, "id": "call_1", "type": "function",
                         "function": {"name": name, "arguments": ""}}]}}]}]
                    chunks += [{"choices": [{"index": 0, "delta": {"tool_calls": [
                        {"index": 0, "function": {"arguments": p}}]}}]} for p in pieces]
                    self._sse(chunks)
                    return
                # text
                text = step[1]
                if stream:
                    words = text.split(" ")
                    self._sse([{"choices": [{"index": 0, "delta": {
                        "content": w + (" " if i < len(words) - 1 else "")}}]}
                        for i, w in enumerate(words)])
                else:
                    self._json(200, {"choices": [{"message": {"content": text}}]})
        return H
