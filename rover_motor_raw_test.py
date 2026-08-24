#!/usr/bin/env python3
"""Raw GPIO test for the 'idle' motor (Motor B: IN3=5, IN4=6, ENB=19),
bypassing gpiozero's Motor class entirely -- just hard digital HIGH/LOW,
no PWM, full power, held for 5s. If this produces zero movement, the fault
is downstream of the Pi (wiring to the L298N, L298N to motor, or the motor
itself), not the Motor abstraction or GPIO pin selection."""
import time
from gpiozero import DigitalOutputDevice

in3 = DigitalOutputDevice(5)
in4 = DigitalOutputDevice(6)
enb = DigitalOutputDevice(19)

print("[raw] IN3=HIGH IN4=LOW ENB=HIGH (full power, forward) for 5s", flush=True)
in3.on()
in4.off()
enb.on()
time.sleep(5)

print("[raw] all off", flush=True)
in3.off()
in4.off()
enb.off()
print("[raw] done", flush=True)
