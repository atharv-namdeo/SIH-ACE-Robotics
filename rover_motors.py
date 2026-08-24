
import sys
import time
from gpiozero import Motor

STEP_SECONDS = 5
SPEED = 0.7

left = Motor(forward=23, backward=24, enable=18)
right = Motor(forward=5, backward=6, enable=19)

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
