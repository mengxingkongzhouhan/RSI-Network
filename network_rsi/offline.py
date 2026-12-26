"""Deterministic, zero-cost responses for the ADRS HTTP adapter. No LLM."""
import json
import os
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from pathlib import Path

HERE = Path(__file__).resolve().parent


def example(i):
    expr = [
        "cap_a / (cap_a + cap_b)",
        "a / max(0.001, a + b)",
        "min(1, max(0, (a - b + offered) / (2 * offered)))",
    ][i % 3]
    body = "" if i % 3 == 0 else (
        "    a = max(0, cap_a - bg_a)\n    b = max(0, cap_b - bg_b)\n")
    return (HERE / "initial_program.py").read_text().replace(
        "    return 0.5", body + "    return " + expr)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        prompt = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not prompt.get("messages"):
            return self.send_error(400)
        code = self.server.generator(self.server.index)
        if self.server.diff:
            # Exercise OpenEvolve's own patch application against the sampled parent.
            text = prompt["messages"][-1]["content"]
            parent = text.split("# Current Program\n```cpp\n")[-1].split("\n```")[0]
            code = f"<<<<<<< SEARCH\n{parent.rstrip()}\n=======\n{code.rstrip()}\n>>>>>>> REPLACE"
        self.server.index += 1
        body = json.dumps({"choices":[{"index":0, "finish_reason":"stop",
                            "message":{"role":"assistant","content":code}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@contextmanager
def local_api(generator=example, *, diff=False):
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    with HTTPServer(("127.0.0.1",0), Handler) as server:
        server.index = 0
        server.generator = generator
        server.diff = diff
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1"
        finally:
            server.shutdown()
            thread.join()
