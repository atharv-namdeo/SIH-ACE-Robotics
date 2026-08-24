#!/usr/bin/env python3
"""Isolated per-motor test -- run each motor alone, one direction at a time,
with clear pauses, so a human watching can tell exactly which motor/
direction is silent."""
import time
from gpiozero import Motor

STEP = 2.5
SPEED = 0.8

left = Motor(forward=23, backward=24, enable=18)  # IN1, IN2, ENA
right = Motor(forward=5, backward=6, enable=19)   # IN3, IN4, ENB (moved off 25/26/13)


def log(msg):
    print(f"[diag] {msg}", flush=True)


def pause(msg, seconds=2):
    log(msg)
    time.sleep(seconds)


try:
    pause("=== TEST START in 2s: watch the rover now ===")

    pause("LEFT motor FORWARD")
    left.forward(SPEED)
    time.sleep(STEP)
    left.stop()

    pause("LEFT motor BACKWARD")
    left.backward(SPEED)
    time.sleep(STEP)
    left.stop()

    pause("RIGHT motor FORWARD")
    right.forward(SPEED)
    time.sleep(STEP)
    right.stop()

    pause("RIGHT motor BACKWARD")
    right.backward(SPEED)
    time.sleep(STEP)
    right.stop()

    log("=== TEST COMPLETE ===")
finally:
    left.stop()
    right.stop()
