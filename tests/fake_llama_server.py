"""Servidor de mentira com a mesma interface do llama-server (só /health e /completion)."""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

args = sys.argv[1:]
port = int(args[args.index("--port") + 1])
if "--log-file" in args:
    with open(args[args.index("--log-file") + 1], "w", encoding="utf-8") as f:
        f.write("load_tensors: offloaded 35/35 layers to GPU\n")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send({"status": "ok"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["prompt"]
        texto = prompt.split("\n\n\n", 1)[1].split("<end_of_turn>")[0]
        alvo = prompt.split(" to ", 1)[1].split(" (", 1)[0]
        self._send({"content": f' "{alvo}: {texto}" \n\nNota: tradução.', "slot": body.get("id_slot")})


HTTPServer(("127.0.0.1", port), H).serve_forever()
