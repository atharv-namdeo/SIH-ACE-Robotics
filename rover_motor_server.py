
import socket
import time
import threading
from urllib.parse import urlsplit, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from gpiozero import Motor

SPEED = 0.8
WATCHDOG_TIMEOUT_S = 0.6

left = Motor(forward=23, backward=24, enable=18)
right = Motor(forward=5, backward=6, enable=19)

state_lock = threading.Lock()
last_command_ts = time.time()
current_direction = "stop"
last_seq = -1

DIRECTIONS = {
    "forward": lambda: (left.forward(SPEED), right.forward(SPEED)),
    "backward": lambda: (left.backward(SPEED), right.backward(SPEED)),
    "left": lambda: (left.backward(SPEED), right.forward(SPEED)),
    "right": lambda: (left.forward(SPEED), right.backward(SPEED)),
    "stop": lambda: (left.stop(), right.stop()),
}

def apply(direction):
    global current_direction, last_command_ts
    DIRECTIONS[direction]()
    with state_lock:
        current_direction = direction
        last_command_ts = time.time()

def accept_seq(seq):
    # Drop-oldest gate: a command whose seq is not newer than the last one
    # actually applied is stale (arrived out of order over the network) and
    # must not be allowed to override a fresher command. seq=None (no
    # ordering info supplied, e.g. the autonomous-drive loop) always passes.
    global last_seq
    if seq is None:
        return True
    with state_lock:
        if seq <= last_seq:
            return False
        last_seq = seq
        return True

def watchdog_loop():
    while True:
        time.sleep(0.1)
        with state_lock:
            idle = time.time() - last_command_ts
            driving = current_direction != "stop"
        if driving and idle > WATCHDOG_TIMEOUT_S:
            print("[motor-server] watchdog: no command in "
                  f"{WATCHDOG_TIMEOUT_S}s, stopping", flush=True)
            apply("stop")

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        split = urlsplit(self.path)
        parts = split.path.strip("/").split("/")
        if split.path.strip("/") == "ping":
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif len(parts) == 2 and parts[0] == "drive" and parts[1] in DIRECTIONS:
            direction = parts[1]
            seq_raw = parse_qs(split.query).get("seq", [None])[0]
            seq = int(seq_raw) if seq_raw is not None and seq_raw.isdigit() else None

            if accept_seq(seq):
                apply(direction)
                body = ('{"ok": true, "direction": "' + direction + '"}').encode()
            else:
                body = ('{"ok": true, "direction": "' + direction + '", "ignored": true}').encode()

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt, *args):
        pass

if __name__ == "__main__":
    threading.Thread(target=watchdog_loop, daemon=True).start()
    print("[motor-server] listening on :5055", flush=True)
    ThreadingHTTPServer.address_family = socket.AF_INET6
    server = ThreadingHTTPServer(("::", 5055), Handler)
    try:
        server.serve_forever()
    finally:
        left.stop()
        right.stop()
