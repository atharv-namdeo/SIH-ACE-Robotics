#!/usr/bin/env python3
# Runs on the Pi to start the drone's camera stream, writes raw H.264 to stdout.
# --ip/--command-port/--stream-port are specific to how this drone unit's
# firmware is configured -- check your own unit if it uses the plutocam
# library defaults (192.168.4.1, 8065/7065) instead.
import os

PLUTOCAM = "/home/PI_USERNAME/pluto-venv/bin/plutocam"

os.execv(PLUTOCAM, [
    PLUTOCAM,
    "--ip", "192.168.0.1",
    "--command-port", "7065",
    "--stream-port", "7065",
    "stream", "start",
    "--out-file", "-",
])
