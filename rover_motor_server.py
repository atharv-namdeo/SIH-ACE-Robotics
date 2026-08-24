#!/usr/bin/env python3
"""Tiny HTTP motor control server for manual (WASD) driving.

Runs persistently on the Pi so the gpiozero Motor objects stay alive
between requests -- a fresh SSH exec per keypress would be far too slow
for real-time control. Listens on :5055.

  GET /drive/<direction>   direction in forward|backward|left|right|stop

Includes a watchdog: if no request arrives for 600ms, motors auto-stop.
This is the safety net for "browser tab closed / network dropped while a
key was held" -- the frontend re-sends the held direction every ~150ms,
so the watchdog only ever fires when that stream actually stops.
"""
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from gpiozero import Motor

SPEED = 0.8
WATCHDOG_TIMEOUT_S = 0.6

left = Motor(forward=23, backward=24, enable=18)  # IN1, IN2, ENA
right = Motor(forward=5, backward=6, enable=19)   # IN3, IN4, ENB (moved off 25/26/13 to rule out a Pi-side GPIO fault)

state_lock = threading.Lock()
last_command_ts = time.time()
current_direction = "stop"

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
        parts = self.path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "drive" and parts[1] in DIRECTIONS:
            apply(parts[1])
            body = ('{"ok": true, "direction": "' + parts[1] + '"}').encode()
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
        pass  # keep quiet -- one request per ~150ms while driving


if __name__ == "__main__":
    threading.Thread(target=watchdog_loop, daemon=True).start()
    print("[motor-server] listening on :5055", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", 5055), Handler)
    try:
        server.serve_forever()
    finally:
        left.stop()
        right.stop()
