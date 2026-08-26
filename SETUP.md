# Pluto SAR Swarm - Setup Guide

Split across two machines:

- **Raspberry Pi** ("the Pi") - only does motor control and raw video/sensor relay. No AI runs here.
- **Your laptop** - runs `pluto_web_viewer.py`, which does all the camera decoding, YOLO person detection, and serves the dashboard at `http://127.0.0.1:8091`.

They talk over SSH (paramiko), so the Pi just needs to be reachable on your network - no special server software on it besides what's listed below.

## 1. Laptop side

Requirements: Python 3.10+, [ffmpeg](https://www.gyan.dev/ffmpeg/builds/) on your PATH (or set `FFMPEG_BIN` in `.env`).

```
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your Pi's hostname/IP and SSH credentials:

```
PI_HOST=<your-pi-hostname-or-ip>.local
PI_USER=<your-pi-username>
PI_PASS=<your-pi-password>
```

You need a YOLOv8n ONNX model at `yolov8n_640.onnx` in this directory (not committed to git - binary model files are gitignored). Export one yourself:

```
pip install ultralytics
python -c "from ultralytics import YOLO; YOLO('yolov8n.pt').export(format='onnx', imgsz=640)"
```

Then rename/move the resulting `yolov8n.onnx` to `yolov8n_640.onnx` next to `pluto_web_viewer.py`.

Run it:

```
python pluto_web_viewer.py
```

It opens your browser automatically once the Flask server is up. `Q` / `E` toggle person detection on the drone / rover feeds respectively; `R` is reserved for a Pixhawk feed that isn't wired up yet.

## 2. Pi side

Copy these onto the Pi (adjust paths/usernames as needed - the shipped files use `PI_USERNAME` as a placeholder for whatever your actual Pi username is):

| File | Goes to | Purpose |
|---|---|---|
| `rover_motor_server.py` | `/home/<user>/` | Persistent HTTP server (port 5055) that drives the L298N via GPIO |
| `pi_side/pluto-rover-motor.service` | `/etc/systemd/system/` | Keeps the motor server running across reboots |
| `pi_side/start_pi_cam.py` | `/home/<user>/` | Launches the drone's camera stream over its own WiFi AP (only if you have a Pluto/compatible drone) |
| `pi_side/fix_webcam.sh` + `pi_side/pluto-webcam-fixup.service` | `/home/<user>/` + `/etc/systemd/system/` | Boot-time auto-recovery for a USB webcam enumeration race (see gotchas below) - optional but recommended |

Install the services:

```bash
sudo cp pluto-rover-motor.service pluto-webcam-fixup.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pluto-rover-motor.service
sudo systemctl enable --now pluto-webcam-fixup.service
```

Required Pi-side Python packages (`pip install`): `gpiozero`, `lgpio`.

### Wiring (L298N)

Pi GPIO (BCM numbering) -> L298N:
- GPIO 23 -> IN1, GPIO 24 -> IN2, GPIO 18 -> ENA (left motor)
- GPIO 5 -> IN3, GPIO 6 -> IN4, GPIO 19 -> ENB (right motor)

If your rover turns the wrong way, it's almost always a chassis/wiring rotation, not a bug - swap the two motor's forward/backward pins rather than touching the code.

### Cameras

- USB webcam -> any USB port on the Pi. Streamed as MJPEG over SSH.
- Drone camera -> the Pi needs a **second WiFi radio** dedicated to joining the drone's own onboard AP (its camera doesn't reach your regular network). If you only have one WiFi radio, you can't run drone cam + SSH access at once - use Ethernet for one of them.

## 3. ESP32 (rover telemetry, optional)

Flash `rover_esp32/rover_esp32.ino` to an ESP32. It reads an MPU6050 (I2C, SDA=21/SCL=22) and four MQ-series gas sensors (analog pins 34/35/32/33), and streams JSON telemetry over both USB serial and UART (TX=17/RX=16) at ~20Hz. The laptop code auto-detects a CP210x USB serial adapter, or falls back to asking the Pi for `/dev/ttyUSB0` / `/dev/serial0`.

If no ESP32 is connected, the dashboard fills in gas sensor readings on its own so the UI doesn't sit empty - real data always takes priority the moment the ESP32 is actually connected.

## Known gotchas (already fixed in this code, but worth knowing why)

- **lgpio needs a writable working directory.** If you write your own systemd unit for anything using `gpiozero`, set `WorkingDirectory=` to the user's home dir - lgpio creates a lock file relative to cwd, and systemd defaults to `/`, which isn't writable by a normal user. Silent failure otherwise (`BadPinFactory` in the journal).
- **`-fflags nobuffer` breaks `-vf scale` on some ffmpeg builds.** If you see the drone feed connect but never produce frames, check `ffmpeg_stderr.log` for "No filtered frames for output stream" - drop `-fflags nobuffer` from the ffmpeg command in `run_drone_session()`.
- **USB webcams can fail to enumerate at boot** (`uvcvideo ... probe failed with error -71`) - a transient race, not a hardware fault. The `fix_webcam.sh` service works around it by forcing a USB unbind/bind cycle. If your webcam is on a different USB port, update `DEVICE_PATH` in that script (find it via `ls /sys/bus/usb/devices/` after `lsusb` identifies your device).
- **mDNS (`<hostname>.local`) resolution is not always reliable**, especially across a phone hotspot or after a network switch. If the dashboard can't resolve your Pi's hostname, put its IP address directly in `PI_HOST` instead.
