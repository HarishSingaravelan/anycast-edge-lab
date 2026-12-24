"""The anycast service: a web server that says which PoP answered, and its health check.

The server's BGP announces the service address only while the address exists on the loopback.
When the web server stops answering, the health check removes the address, and BGP withdraws
the route by itself.
"""

import subprocess
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

role, name, address = sys.argv[1:4]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        # /slow sends one byte every 100 ms for 15 seconds, to see what happens to long connections.
        slow = self.path == "/slow"
        body = b"." * 150 if slow else name.encode() + b"\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not slow:
            self.wfile.write(body)
            return
        for i in range(len(body)):
            self.wfile.write(body[i : i + 1])
            time.sleep(0.1)

    def log_message(self, *args):
        pass


def healthy():
    try:
        with urllib.request.urlopen("http://127.0.0.1/", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def health_check():
    failures, announced = 0, None
    while True:
        failures = 0 if healthy() else failures + 1
        want = failures < 3 if announced else failures == 0
        if want != announced:
            action = "replace" if want else "del"
            subprocess.run(["ip", "addr", action, f"{address}/32", "dev", "lo"], check=False)
            announced = want
        time.sleep(1)


if role == "web":
    ThreadingHTTPServer(("0.0.0.0", 80), Handler).serve_forever()
else:
    health_check()
