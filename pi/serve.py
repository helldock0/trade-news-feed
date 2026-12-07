"""Serves the feed's state.json to the desk's pages on the home network, and nothing else.

usage: python3 pi/serve.py <port>
The pages run in a browser, which only reads another machine's data if that machine allows it: hence the header.
"""
import http.server
import sys
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state.json"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/state.json":
            return self.send_error(404)
        try:
            body = STATE.read_bytes()
        except OSError:
            return self.send_error(503)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


http.server.ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1])), Handler).serve_forever()
