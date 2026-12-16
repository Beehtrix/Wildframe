import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OK_PATHS = {"/health", "/ready", "/metrics"}


class Handler(BaseHTTPRequestHandler):
    def _reply(self):
        ok = self.path.split("?", 1)[0] in OK_PATHS
        body = b'{"status":"ok"}' if ok else b'{"detail":"deliberately broken release"}'
        self.send_response(200 if ok else 500)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _reply

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("SERVER_PORT", "8000"))), Handler).serve_forever()
