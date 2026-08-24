#!/usr/bin/env python3
"""L298N motor driver on the Pi's own GPIO -- forward/back/left/right, 5s
each, looping forever until interrupted.

Wiring (Pi physical pin -> L298N), as wired by the user:
  Pin 6  (GND)         -> GND
  Pin 12 (GPIO18, PWM) -> ENA  (Motor A speed)
  Pin 16 (GPIO23)      -> IN1  (Motor A direction)
  Pin 18 (GPIO24)      -> IN2  (Motor A direction)
  Pin 29 (GPIO5)       -> IN3  (Motor B direction)
  Pin 31 (GPIO6)       -> IN4  (Motor B direction)
  Pin 35 (GPIO19, PWM) -> ENB  (Motor B speed)
  (IN3/IN4/ENB moved off GPIO25/26/13 to rule out a Pi-side GPIO fault)

Motor A is treated as the LEFT side, Motor B as the RIGHT side. If the
physical rover actually turns the wrong way, swap MOTOR_A/MOTOR_B below --
no rewiring needed.
"""
import sys
import time
from gpiozero import Motor

STEP_SECONDS = 5
SPEED = 0.7  # 0.0-1.0; not full power so the first run isn't a surprise

left = Motor(forward=23, backward=24, enable=18)  # IN1, IN2, ENA
right = Motor(forward=5, backward=6, enable=19)   # IN3, IN4, ENB


def log(msg):
    print(f"[motors] {msg}", flush=True)


def stop_all():
    left.stop()
    right.stop()


try:
    log("starting forward/back/left/right loop, 5s per step, Ctrl+C to stop")
    while True:
        log("forward")
        left.forward(SPEED)
        right.forward(SPEED)
        time.sleep(STEP_SECONDS)

        log("backward")
        left.backward(SPEED)
        right.backward(SPEED)
        time.sleep(STEP_SECONDS)

        log("left (tank turn)")
        left.backward(SPEED)
        right.forward(SPEED)
        time.sleep(STEP_SECONDS)

        log("right (tank turn)")
        left.forward(SPEED)
        right.backward(SPEED)
        time.sleep(STEP_SECONDS)

except KeyboardInterrupt:
    pass
finally:
    stop_all()
    log("stopped, motors idle")
