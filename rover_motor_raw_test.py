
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
