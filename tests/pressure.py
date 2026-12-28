"""A bounded, local-only load generator for the Docker metrics check."""

import http.server
import sys
import time
import urllib.request
import threading


class Data(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(65536)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"b" * 131072)

    def log_message(self, *args):
        pass


def network(end):
    req = urllib.request.Request("http://peer:8090/", data=b"a" * 65536)
    while time.monotonic() < end:
        with urllib.request.urlopen(req, timeout=3) as response:
            assert len(response.read()) == 131072
        time.sleep(0.04)


if __name__ == "__main__":
    if sys.argv[1] == "peer":
        http.server.HTTPServer(("0.0.0.0", 8090), Data).serve_forever()
    else:
        time.sleep(45)
        mem = bytearray(104 * 1024 * 1024)
        end = time.monotonic() + 30
        transfers = threading.Thread(target=network, args=(end,))
        transfers.start()
        while time.monotonic() < end:
            sum(range(15000))
        transfers.join()
        del mem
        time.sleep(35)
