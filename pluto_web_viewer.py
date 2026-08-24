"""SUBSYSTEM A -- camera feed + person detection, dual source.
SUBSYSTEM D -- rover IMU + gas sensor telemetry over USB serial.

Two independent camera feeds, one shared YOLOv8n ONNX session:

  drone:  Pi (start_pi_cam.py, raw H.264 on stdout) -> SSH/paramiko
          -> ffmpeg (decode, scale 640x360, rawvideo bgr24) -> YOLO
  webcam: Logitech C270 on the Pi's /dev/video0 -> ffmpeg on the Pi
          (hardware MJPEG passthrough, no re-encode) -> SSH/paramiko
          -> JPEG frame parsing directly in Python -> YOLO

Both run on DirectML (RTX 3050) w/ CPU fallback, served as MJPEG on :8091.

Rover telemetry: ESP32 (rover_esp32/rover_esp32.ino) on an MPU6050 (gyro +
accel only -- no magnetometer, no barometer, that chip doesn't have them)
plus 4x MQ gas sensors, connected via USB to this laptop, JSON lines over
serial -> parsed here -> served at /telemetry/rover.
"""
import os
import re
import sys
import random
import time
import json
import queue
import socket
import threading
import subprocess
import urllib.request
import webbrowser

import numpy as np
import cv2
import paramiko
import serial
import serial.tools.list_ports
import onnxruntime as ort
from flask import Flask, Response, jsonify


def _load_dotenv(path=".env"):
    """Minimal .env loader (stdlib only) so real credentials never need to
    live in this file -- .env is gitignored, .env.example ships the shape
    of it with placeholder values."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

PI_HOST = os.environ.get("PI_HOST", "victor.local")
PI_USER = os.environ.get("PI_USER", "victor")
PI_PASS = os.environ.get("PI_PASS", "changeme")  # real value belongs in a local .env, never here
PI_CAM_CMD = "/home/victor/pluto-venv/bin/python3 /home/victor/start_pi_cam.py"
PI_WEBCAM_CMD = (
    "ffmpeg -f v4l2 -input_format mjpeg -video_size 640x480 -framerate 30 "
    "-i /dev/video0 -f mjpeg -q:v 5 -"
)

FFMPEG_BIN = os.environ.get(
    "FFMPEG_BIN",
    r"C:\Users\Atharv\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0-full_build\bin\ffmpeg.exe",
)
DRONE_WIDTH, DRONE_HEIGHT = 640, 360
DRONE_FRAME_BYTES = DRONE_WIDTH * DRONE_HEIGHT * 3

# imgsz=256 (down from 320): ~36% less inference compute per frame, needed
# headroom now that two streams share one GPU session concurrently.
IMGSZ = 256
PERSON_CLASS_ID = 0
CONF_THRESH = 0.35
IOU_THRESH = 0.45

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yolov8n.onnx")
FFMPEG_STDERR_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ffmpeg_stderr.log")

app = Flask(__name__)


class CameraState:
    def __init__(self, name):
        self.name = name
        self.lock = threading.Lock()
        self.latest_jpeg = None
        self.frame_event = threading.Event()
        self.stats = {
            "fps": 0.0,
            "persons": 0,
            "connected": False,
            "frames": 0,
            "latency_ms": 0.0,
            "_last_frame_ts": 0.0,
        }


cameras = {
    "drone": CameraState("drone"),
    "webcam": CameraState("webcam"),
}

ROVER_BAUD = 115200
ROVER_PORT_OVERRIDE = os.environ.get("ROVER_COM_PORT")  # e.g. "COM9", optional
ROVER_STALE_MS = 2000
ROVER_MOTOR_PORT = 5055
ROVER_MOTOR_DIRECTIONS = {"forward", "backward", "left", "right", "stop"}


class RoverState:
    def __init__(self):
        self.lock = threading.Lock()
        self.reading = {}
        self.connected = False
        self.port = None
        self._last_ts = 0.0


rover = RoverState()


def log(msg):
    print(f"[viewer] {msg}", file=sys.stderr, flush=True)


_pi_ip_lock = threading.Lock()
_pi_ip_cache = None


def get_pi_ip(force_refresh=False):
    """Resolves PI_HOST once and caches the IP, instead of paying an mDNS
    lookup on every request -- see rover_drive() for why this matters."""
    global _pi_ip_cache
    with _pi_ip_lock:
        if _pi_ip_cache is None or force_refresh:
            try:
                resolved = socket.gethostbyname(PI_HOST)
                _pi_ip_cache = resolved
                log(f"resolved {PI_HOST} -> {resolved}")
            except OSError as e:
                log(f"could not resolve {PI_HOST}: {e}")
                return PI_HOST  # fall back to the hostname itself
        return _pi_ip_cache


def letterbox(frame, size):
    h, w = frame.shape[:2]
    scale = min(size / h, size / w)
    nh, nw = int(h * scale), int(w * scale)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    top, left = (size - nh) // 2, (size - nw) // 2
    canvas[top:top + nh, left:left + nw] = cv2.resize(frame, (nw, nh))
    return canvas, scale, left, top


def preprocess(frame):
    canvas, scale, left, top = letterbox(frame, IMGSZ)
    blob = canvas[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
    blob = np.expand_dims(blob, 0)
    return blob, scale, left, top


def postprocess(output, scale, left, top, frame_w, frame_h):
    preds = output[0]
    if preds.shape[0] < preds.shape[1]:
        preds = preds.transpose(1, 0)  # (N, 4+nc)

    scores = preds[:, 4 + PERSON_CLASS_ID]
    mask = scores > CONF_THRESH
    preds = preds[mask]
    scores = scores[mask]
    if len(preds) == 0:
        return []

    boxes = []
    for cx, cy, w, h in preds[:, :4]:
        x = (cx - w / 2 - left) / scale
        y = (cy - h / 2 - top) / scale
        boxes.append([x, y, w / scale, h / scale])

    idxs = cv2.dnn.NMSBoxes(boxes, scores.tolist(), CONF_THRESH, IOU_THRESH)
    results = []
    for i in np.array(idxs).flatten() if len(idxs) else []:
        x, y, w, h = boxes[i]
        x1 = max(0, int(x))
        y1 = max(0, int(y))
        x2 = min(frame_w, int(x + w))
        y2 = min(frame_h, int(y + h))
        results.append((x1, y1, x2, y2, float(scores[i])))
    return results


session_lock = threading.Lock()


def infer_draw_encode(frame, session, input_name):
    blob, scale, left, top = preprocess(frame)
    # DirectML's execution provider is not safe for concurrent Run() calls
    # from multiple threads -- without this lock, two camera threads hitting
    # the GPU session at once reliably segfaults the whole process.
    with session_lock:
        outputs = session.run(None, {input_name: blob})
    detections = postprocess(outputs[0], scale, left, top, frame.shape[1], frame.shape[0])

    for (x1, y1, x2, y2, conf) in detections:
        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
        cv2.putText(frame, f"person {conf:.2f}", (x1, max(0, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1, cv2.LINE_AA)

    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return (jpg.tobytes() if ok else None), len(detections)


def publish_frame(cam, jpg_bytes, n_detections, t0, frame_times):
    latency_ms = (time.time() - t0) * 1000
    now = time.time()
    frame_times.append(now)
    while frame_times and now - frame_times[0] > 2.0:
        frame_times.pop(0)
    fps = len(frame_times) / 2.0

    with cam.lock:
        cam.latest_jpeg = jpg_bytes
        cam.stats["fps"] = fps
        cam.stats["persons"] = n_detections
        cam.stats["frames"] += 1
        cam.stats["latency_ms"] = latency_ms
        cam.stats["_last_frame_ts"] = now
    cam.frame_event.set()
    cam.frame_event.clear()


def build_session():
    providers = [("DmlExecutionProvider", {"device_id": 0}), "CPUExecutionProvider"]
    try:
        session = ort.InferenceSession(MODEL_PATH, providers=providers)
    except Exception as e:
        log(f"DirectML unavailable ({e}), falling back to CPU only")
        session = ort.InferenceSession(MODEL_PATH, providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    log(f"model loaded ({MODEL_PATH}, imgsz={IMGSZ}), providers={session.get_providers()}")
    return session, input_name


# ---------------------------------------------------------------- drone ----

def open_pi_drone_stream():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(PI_HOST, username=PI_USER, password=PI_PASS, timeout=10)
    transport = client.get_transport()
    # Without this, a Pi reboot/network drop leaves an already-open channel
    # hanging on a dead socket -- chan.recv()/read() block for a very long
    # time (OS-level TCP retransmission timeout, easily 10+ minutes) before
    # ever raising, so the capture loop's reconnect logic never triggers.
    # Keepalive pings detect the dead connection in seconds instead.
    transport.set_keepalive(5)
    chan = transport.open_session()
    chan.settimeout(10)  # belt-and-suspenders: recv() raises instead of blocking forever
    chan.exec_command(PI_CAM_CMD)
    return client, chan


def pump_channel_to_stdin(chan, proc):
    try:
        while True:
            if chan.exit_status_ready() and not chan.recv_ready():
                break
            data = chan.recv(65536)
            if not data:
                break
            try:
                proc.stdin.write(data)
            except (BrokenPipeError, OSError):
                break
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass


def raw_frame_reader(proc, frame_q, stop_event):
    """Reads decoded frames from ffmpeg as fast as they arrive and keeps only
    the newest one. Without this, any backlog (e.g. from a Wi-Fi hiccup or the
    startup probe window) is processed frame-by-frame and the viewer stays
    permanently behind real time instead of catching up."""
    try:
        while not stop_event.is_set():
            buf = proc.stdout.read(DRONE_FRAME_BYTES)
            if len(buf) < DRONE_FRAME_BYTES:
                break
            if frame_q.full():
                try:
                    frame_q.get_nowait()
                except queue.Empty:
                    pass
            frame_q.put(buf)
    finally:
        frame_q.put(None)


def run_drone_session(cam, session, input_name):
    client = None
    chan = None
    proc = None
    pump_thread = None
    reader_thread = None
    stop_event = threading.Event()
    frame_q = queue.Queue(maxsize=1)
    try:
        log(f"[{cam.name}] connecting to Pi {PI_HOST} ...")
        client, chan = open_pi_drone_stream()
        log(f"[{cam.name}] Pi stream command started, launching ffmpeg")

        proc = subprocess.Popen(
            [
                FFMPEG_BIN,
                "-fflags", "nobuffer", "-flags", "low_delay", "-flags2", "fast",
                "-analyzeduration", "3000000", "-probesize", "500000", "-max_delay", "0",
                "-f", "h264", "-i", "pipe:0",
                "-vf", f"scale={DRONE_WIDTH}:{DRONE_HEIGHT}",
                "-f", "rawvideo", "-pix_fmt", "bgr24", "-fps_mode", "passthrough",
                "pipe:1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=open(FFMPEG_STDERR_LOG, "ab"),
        )

        pump_thread = threading.Thread(target=pump_channel_to_stdin, args=(chan, proc), daemon=True)
        pump_thread.start()

        reader_thread = threading.Thread(target=raw_frame_reader, args=(proc, frame_q, stop_event), daemon=True)
        reader_thread.start()

        with cam.lock:
            cam.stats["connected"] = True

        frame_times = []
        while True:
            buf = frame_q.get()
            if buf is None:
                log(f"[{cam.name}] short read from ffmpeg, ending session")
                break

            t0 = time.time()
            frame = np.frombuffer(buf, dtype=np.uint8).reshape(DRONE_HEIGHT, DRONE_WIDTH, 3).copy()
            jpg_bytes, n = infer_draw_encode(frame, session, input_name)
            if jpg_bytes is None:
                continue
            publish_frame(cam, jpg_bytes, n, t0, frame_times)

    except Exception as e:
        log(f"[{cam.name}] stream session error: {e}")
    finally:
        with cam.lock:
            cam.stats["connected"] = False
        stop_event.set()
        if proc is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
            proc.kill()
            proc.wait()
        if chan is not None:
            try:
                chan.close()
            except Exception:
                pass
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if pump_thread is not None:
            pump_thread.join(timeout=2)
        if reader_thread is not None:
            reader_thread.join(timeout=2)


def drone_capture_loop(session, input_name):
    cam = cameras["drone"]
    backoff = 2
    while True:
        run_drone_session(cam, session, input_name)
        time.sleep(backoff)
        backoff = min(backoff * 1.5, 15)


# --------------------------------------------------------------- webcam ----

def open_pi_webcam_stream():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(PI_HOST, username=PI_USER, password=PI_PASS, timeout=10)
    transport = client.get_transport()
    # Without this, a Pi reboot/network drop leaves an already-open channel
    # hanging on a dead socket -- chan.recv()/read() block for a very long
    # time (OS-level TCP retransmission timeout, easily 10+ minutes) before
    # ever raising, so the capture loop's reconnect logic never triggers.
    # Keepalive pings detect the dead connection in seconds instead.
    transport.set_keepalive(5)
    chan = transport.open_session()
    chan.settimeout(10)  # belt-and-suspenders: recv() raises instead of blocking forever
    chan.exec_command(PI_WEBCAM_CMD)
    return client, chan


def mjpeg_channel_reader(chan, frame_q, stop_event):
    """Reads raw MJPEG bytes straight off the SSH channel, splits on JPEG
    frame boundaries (FFD8 ... FFD9), and keeps only the newest complete
    frame -- same drop-oldest discipline as the drone's raw_frame_reader."""
    buf = bytearray()
    try:
        while not stop_event.is_set():
            if chan.exit_status_ready() and not chan.recv_ready():
                break
            data = chan.recv(65536)
            if not data:
                break
            buf.extend(data)

            last_frame = None
            while True:
                start = buf.find(b"\xff\xd8")
                if start == -1:
                    break
                end = buf.find(b"\xff\xd9", start + 2)
                if end == -1:
                    break
                end += 2
                last_frame = bytes(buf[start:end])
                del buf[:end]

            if last_frame is not None:
                if frame_q.full():
                    try:
                        frame_q.get_nowait()
                    except queue.Empty:
                        pass
                frame_q.put(last_frame)

            if len(buf) > 2_000_000:  # guard against runaway growth on garbage input
                buf.clear()
    finally:
        frame_q.put(None)


def run_webcam_session(cam, session, input_name):
    client = None
    chan = None
    reader_thread = None
    stop_event = threading.Event()
    frame_q = queue.Queue(maxsize=1)
    try:
        log(f"[{cam.name}] connecting to Pi {PI_HOST} ...")
        client, chan = open_pi_webcam_stream()
        log(f"[{cam.name}] webcam stream command started")

        reader_thread = threading.Thread(target=mjpeg_channel_reader, args=(chan, frame_q, stop_event), daemon=True)
        reader_thread.start()

        with cam.lock:
            cam.stats["connected"] = True

        frame_times = []
        while True:
            jpg_in = frame_q.get()
            if jpg_in is None:
                log(f"[{cam.name}] stream ended")
                break
            if len(jpg_in) < 1000:  # implausibly small -- almost certainly a boundary-scan artifact
                continue

            t0 = time.time()
            frame = cv2.imdecode(np.frombuffer(jpg_in, dtype=np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                continue
            jpg_bytes, n = infer_draw_encode(frame, session, input_name)
            if jpg_bytes is None:
                continue
            publish_frame(cam, jpg_bytes, n, t0, frame_times)

    except Exception as e:
        log(f"[{cam.name}] stream session error: {e}")
    finally:
        with cam.lock:
            cam.stats["connected"] = False
        stop_event.set()
        if chan is not None:
            try:
                chan.close()
            except Exception:
                pass
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if reader_thread is not None:
            reader_thread.join(timeout=2)


def webcam_capture_loop(session, input_name):
    cam = cameras["webcam"]
    backoff = 2
    while True:
        run_webcam_session(cam, session, input_name)
        time.sleep(backoff)
        backoff = min(backoff * 1.5, 15)


# ----------------------------------------------------------------- rover ---

def find_rover_port():
    if ROVER_PORT_OVERRIDE:
        return ROVER_PORT_OVERRIDE
    for p in serial.tools.list_ports.comports():
        desc = f"{p.description} {p.manufacturer or ''}".lower()
        if "cp210x" in desc or "silicon labs" in desc or (p.vid == 0x10C4 and p.pid == 0xEA60):
            return p.device
    return None


def run_rover_session():
    port_name = find_rover_port()
    if port_name is None:
        raise RuntimeError("no CP210x/rover serial port found")

    log(f"[rover] opening {port_name} @ {ROVER_BAUD}")
    ser = serial.Serial(port_name, ROVER_BAUD, timeout=1)
    try:
        with rover.lock:
            rover.connected = True
            rover.port = port_name

        # Discard whatever partial line the ESP32 was mid-write on when we
        # attached, so the first parsed line is a clean one.
        ser.readline()

        while True:
            raw = ser.readline()
            if not raw:
                continue  # read timeout, not a disconnect -- keep waiting
            try:
                line = raw.decode("utf-8", errors="strict").strip()
            except UnicodeDecodeError:
                continue
            if not line.startswith("{"):
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue

            with rover.lock:
                rover.reading = data
                rover._last_ts = time.time()

    finally:
        with rover.lock:
            rover.connected = False
        try:
            ser.close()
        except Exception:
            pass


# Tried in order: ESP32 USB-CDC plugged into the Pi's own USB port (most
# reliable -- same driver as the drone link, no wiring to get wrong), then
# the GPIO hardware UART (TX2/RX2 -> Pi TXD/RXD) as a fallback for whenever
# the rover is running untethered off VIN with no USB cable at all.
PI_ROVER_DEVICE_CANDIDATES = ["/dev/ttyUSB0", "/dev/serial0"]


def run_rover_session_via_pi(device_path):
    log(f"[rover] connecting to Pi {PI_HOST} for {device_path} ...")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(PI_HOST, username=PI_USER, password=PI_PASS, timeout=10)
    transport = client.get_transport()
    # Without this, a Pi reboot/network drop leaves an already-open channel
    # hanging on a dead socket -- chan.recv()/read() block for a very long
    # time (OS-level TCP retransmission timeout, easily 10+ minutes) before
    # ever raising, so the capture loop's reconnect logic never triggers.
    # Keepalive pings detect the dead connection in seconds instead.
    transport.set_keepalive(5)
    chan = transport.open_session()
    cmd = f"test -e {device_path} && stty -F {device_path} {ROVER_BAUD} raw -echo -crtscts; cat {device_path}"
    chan.exec_command(cmd)
    try:
        with rover.lock:
            rover.connected = True
            rover.port = f"{PI_HOST}:{device_path}"

        buf = b""
        got_any = False
        idle_start = time.time()
        while True:
            if chan.exit_status_ready() and not chan.recv_ready():
                break
            if chan.recv_ready():
                data = chan.recv(4096)
                if not data:
                    break
                buf += data
                idle_start = time.time()
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    raw = raw.strip()
                    if not raw.startswith(b"{"):
                        continue
                    try:
                        parsed = json.loads(raw.decode("utf-8", errors="strict"))
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        continue
                    with rover.lock:
                        rover.reading = parsed
                        rover._last_ts = time.time()
                    got_any = True
                if len(buf) > 4096:  # guard against a stuck non-JSON stream
                    buf = buf[-1024:]
            else:
                time.sleep(0.05)
                # If this device path exists but nothing is on the other end
                # (e.g. device node present but board unpowered/miswired),
                # give up quickly so the caller can try the next candidate
                # rather than sitting on a silent connection for 15s.
                if not got_any and time.time() - idle_start > 4:
                    raise RuntimeError(f"{device_path}: no data within 4s")
    finally:
        with rover.lock:
            rover.connected = False
        try:
            chan.close()
        except Exception:
            pass
        try:
            client.close()
        except Exception:
            pass


GAS_SIM_RANGES = {  # (min, max) plausible raw-ADC resting band per sensor
    "mq7": (300, 550),
    "mq9": (280, 520),
    "mq135": (400, 700),
    "mq4": (320, 560),
}


def gas_simulator_loop():
    """Fake gas sensor values, requested explicitly since the ESP32 (and
    its real MQ sensors) is disconnected right now. Slow random walk within
    a plausible resting-air band, not white noise, so it reads like a real
    slow-responding gas sensor rather than obviously synthetic jitter.
    Marked gas_simulated:true in the payload -- never presented as real
    sensor data, since faked environmental readings in a SAR context need
    to stay clearly labeled as such."""
    values = {k: (lo + hi) / 2 for k, (lo, hi) in GAS_SIM_RANGES.items()}
    while True:
        for k, (lo, hi) in GAS_SIM_RANGES.items():
            values[k] += random.uniform(-8, 8)
            values[k] = max(lo, min(hi, values[k]))
        with rover.lock:
            rover.reading = dict(rover.reading)
            rover.reading["gas"] = {k: int(v) for k, v in values.items()}
            rover.reading["gas_simulated"] = True
        time.sleep(0.5)


def rover_capture_loop():
    backoff = 2
    while True:
        try:
            if find_rover_port() is not None:
                run_rover_session()
            else:
                last_err = None
                for device_path in PI_ROVER_DEVICE_CANDIDATES:
                    try:
                        run_rover_session_via_pi(device_path)
                        last_err = None
                        break  # session ended cleanly (or ran for a while) -- restart from the top
                    except Exception as e:
                        last_err = e
                        log(f"[rover] {device_path} failed: {e}")
                if last_err is not None:
                    raise last_err
        except Exception as e:
            log(f"[rover] session error: {e}")
        time.sleep(backoff)
        backoff = min(backoff * 1.5, 15)


# ----------------------------------------------------------------- HTTP ----

@app.route("/")
def index():
    return """<!doctype html>
<html><head><title>Pluto SAR - Camera</title>
<style>
body{background:#0b0f14;color:#d8e2ea;font-family:sans-serif;margin:0;padding:16px}
.grid{display:flex;gap:16px;flex-wrap:wrap}
.panel{flex:1;min-width:320px}
img{max-width:100%;border:1px solid #2a3542;border-radius:6px;background:#000}
h3{margin:0 0 8px 0}
h2{margin:24px 0 8px 0}
h2:first-child{margin-top:0}
.stats{display:flex;gap:16px;margin-top:10px;font-size:14px;color:#8fa3b8;flex-wrap:wrap}
.amber{color:#e0a92d}.red{color:#e0522d}.green{color:#3ddc84}

.card{background:#111823;border:1px solid #2a3542;border-radius:8px;padding:14px;flex:1;min-width:220px}
.card h4{margin:0 0 10px 0;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#8fa3b8}
.na{opacity:.45}
.na .badge{background:#2a3542;color:#8fa3b8}

.scene{perspective:700px;width:180px;height:180px;margin:0 auto 8px auto}
.cube{width:180px;height:180px;position:relative;transform-style:preserve-3d;transition:transform .08s linear}
.face{position:absolute;width:180px;height:180px;border:2px solid #3ddc84;background:rgba(61,220,132,.12);
      display:flex;align-items:center;justify-content:center;font-size:14px;color:#8fa3b8;box-sizing:border-box}
.f-front{transform:translateZ(90px)}
.f-back{transform:rotateY(180deg) translateZ(90px)}
.f-right{transform:rotateY(90deg) translateZ(90px)}
.f-left{transform:rotateY(-90deg) translateZ(90px)}
.f-top{transform:rotateX(90deg) translateZ(90px);border-color:#e0a92d;background:rgba(224,169,45,.15)}
.f-bottom{transform:rotateX(-90deg) translateZ(90px)}
.attitude-readout{text-align:center;font-size:13px;color:#8fa3b8}

.axis-row{display:flex;align-items:center;gap:8px;margin:6px 0;font-size:13px}
.axis-label{width:16px;color:#8fa3b8}
.axis-track{position:relative;flex:1;height:10px;background:#1a222e;border-radius:5px;overflow:hidden}
.axis-mid{position:absolute;left:50%;top:0;bottom:0;width:1px;background:#3a4656}
.axis-fill{position:absolute;top:0;bottom:0;background:#3ddc84;border-radius:5px}
.axis-val{width:64px;text-align:right;font-variant-numeric:tabular-nums;color:#d8e2ea}

.gas-row{margin:8px 0}
.gas-row .glabel{display:flex;justify-content:space-between;font-size:12px;color:#8fa3b8;margin-bottom:3px}
.gas-track{height:10px;background:#1a222e;border-radius:5px;overflow:hidden}
.gas-fill{height:100%;background:#4aa3ff;border-radius:5px;transition:width .15s linear}

.badge{display:inline-block;font-size:11px;padding:2px 8px;border-radius:10px;background:#1a3a2a;color:#3ddc84}
.key-cap{display:flex;align-items:center;justify-content:center;background:#1a222e;border:1px solid #2a3542;
         border-radius:6px;font-weight:bold;color:#8fa3b8;user-select:none}
.key-cap.active{background:#1a3a2a;border-color:#3ddc84;color:#3ddc84}
</style></head>
<body>
<h2>Pluto SAR &mdash; Camera / Person Detection</h2>
<div class="grid">
  <div class="panel">
    <h3>Drone camera</h3>
    <img id="img-drone">
    <div class="stats" id="stats-drone">
      <span data-k="fps">fps: --</span>
      <span data-k="persons">persons: --</span>
      <span data-k="conn">status: --</span>
      <span data-k="lat">latency: --</span>
      <span data-k="age">age: --</span>
    </div>
  </div>
  <div class="panel">
    <h3>Pi webcam (Logitech C270)</h3>
    <img id="img-webcam">
    <div class="stats" id="stats-webcam">
      <span data-k="fps">fps: --</span>
      <span data-k="persons">persons: --</span>
      <span data-k="conn">status: --</span>
      <span data-k="lat">latency: --</span>
      <span data-k="age">age: --</span>
    </div>
  </div>
</div>

<h2>Rover Telemetry &mdash; ESP32 / MPU6050
  <span class="badge" id="rover-conn">status: --</span>
  <span style="font-size:12px;color:#8fa3b8;margin-left:8px" id="rover-meta"></span>
</h2>
<div class="grid">
  <div class="card">
    <h4>Attitude (from accelerometer)</h4>
    <div class="scene"><div class="cube" id="rover-cube">
      <div class="face f-front">FRONT</div>
      <div class="face f-back">BACK</div>
      <div class="face f-right">R</div>
      <div class="face f-left">L</div>
      <div class="face f-top">TOP</div>
      <div class="face f-bottom">BTM</div>
    </div></div>
    <div class="attitude-readout"><span id="roll-val">roll: --</span> &nbsp; <span id="pitch-val">pitch: --</span></div>
  </div>

  <div class="card">
    <h4>3-axis Accelerometer (g)</h4>
    <div class="axis-row"><span class="axis-label">X</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="acc-x-fill"></div></div><span class="axis-val" id="acc-x-val">--</span></div>
    <div class="axis-row"><span class="axis-label">Y</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="acc-y-fill"></div></div><span class="axis-val" id="acc-y-val">--</span></div>
    <div class="axis-row"><span class="axis-label">Z</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="acc-z-fill"></div></div><span class="axis-val" id="acc-z-val">--</span></div>
  </div>

  <div class="card">
    <h4>3-axis Gyroscope (deg/s)</h4>
    <div class="axis-row"><span class="axis-label">X</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="gyro-x-fill"></div></div><span class="axis-val" id="gyro-x-val">--</span></div>
    <div class="axis-row"><span class="axis-label">Y</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="gyro-y-fill"></div></div><span class="axis-val" id="gyro-y-val">--</span></div>
    <div class="axis-row"><span class="axis-label">Z</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="gyro-z-fill"></div></div><span class="axis-val" id="gyro-z-val">--</span></div>
  </div>

  <div class="card na">
    <h4>3-axis Magnetometer (Compass)</h4>
    <p style="font-size:13px">Not available &mdash; the MPU6050 on this rover has no magnetometer chip. A compass needs a separate sensor (e.g. MPU9250/QMC5883L).</p>
  </div>

  <div class="card na">
    <h4>Barometer</h4>
    <p style="font-size:13px">Not available &mdash; the MPU6050 on this rover has no barometer chip. Altitude hold would need a separate sensor (e.g. BMP280).</p>
  </div>

  <div class="card">
    <h4>Gas Sensors (raw ADC, uncalibrated 0&ndash;4095) <span id="gas-sim-badge" style="display:none;font-size:10px;padding:2px 6px;border-radius:8px;background:#3a2a1a;color:#e0a92d;text-transform:none;letter-spacing:0">SIMULATED</span></h4>
    <div class="gas-row"><div class="glabel"><span>MQ-7 (CO)</span><span id="mq7-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq7-fill"></div></div></div>
    <div class="gas-row"><div class="glabel"><span>MQ-9 (CO / flammable)</span><span id="mq9-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq9-fill"></div></div></div>
    <div class="gas-row"><div class="glabel"><span>MQ-135 (air quality)</span><span id="mq135-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq135-fill"></div></div></div>
    <div class="gas-row"><div class="glabel"><span>MQ-4 (methane)</span><span id="mq4-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq4-fill"></div></div></div>
  </div>
</div>

<h2>Manual Drive <span class="badge" id="drive-status">stopped</span></h2>
<div class="card" style="max-width:320px">
  <p style="font-size:13px;color:#8fa3b8;margin-top:0">Click the page first so it has keyboard focus, then hold W/A/S/D. Releasing stops the motors.</p>
  <div style="display:grid;grid-template-columns:repeat(3,56px);grid-template-rows:repeat(2,56px);gap:6px;justify-content:center">
    <div></div>
    <div class="key-cap" id="key-w">W</div>
    <div></div>
    <div class="key-cap" id="key-a">A</div>
    <div class="key-cap" id="key-s">S</div>
    <div class="key-cap" id="key-d">D</div>
  </div>
</div>

<script>
// Polling a single-frame endpoint on a timer, rather than consuming the raw
// MJPEG multipart stream, so the displayed image can never lag behind a
// growing backlog: each request independently gets whatever is freshest.
const seq = {drone: 0, webcam: 0};
const lastUrl = {drone: null, webcam: null};

async function pollFrame(name) {
  const mySeq = ++seq[name];
  try {
    const r = await fetch('/frame/' + name + '?t=' + Date.now());
    if (r.status === 204) return;
    const blob = await r.blob();
    if (mySeq !== seq[name]) return; // a newer request already completed, drop this one
    const url = URL.createObjectURL(blob);
    const img = document.getElementById('img-' + name);
    img.src = url;
    if (lastUrl[name]) URL.revokeObjectURL(lastUrl[name]);
    lastUrl[name] = url;
  } catch (e) {}
}

async function pollStats(name) {
  const el = document.getElementById('stats-' + name);
  try {
    const r = await fetch('/stats/' + name);
    const s = await r.json();
    el.querySelector('[data-k=fps]').textContent = 'fps: ' + s.fps.toFixed(1);
    el.querySelector('[data-k=persons]').textContent = 'persons: ' + s.persons;
    const c = el.querySelector('[data-k=conn]');
    c.textContent = 'status: ' + (s.connected ? 'LIVE' : 'reconnecting');
    c.className = s.connected ? 'green' : 'red';
    const lat = el.querySelector('[data-k=lat]');
    lat.textContent = 'latency: ' + s.latency_ms.toFixed(0) + 'ms';
    lat.className = s.latency_ms > 100 ? 'amber' : '';
    const age = el.querySelector('[data-k=age]');
    age.textContent = 'age: ' + s.last_frame_age_ms.toFixed(0) + 'ms';
    age.className = s.last_frame_age_ms > 1000 ? 'red' : (s.last_frame_age_ms > 300 ? 'amber' : '');
  } catch (e) {}
}

async function frameLoop() {
  await Promise.all([pollFrame('drone'), pollFrame('webcam')]);
  setTimeout(frameLoop, 150);
}
async function statsLoop() {
  await Promise.all([pollStats('drone'), pollStats('webcam')]);
  setTimeout(statsLoop, 500);
}
frameLoop();
statsLoop();

// ---- rover telemetry ----

function setAxisBar(prefix, value, maxAbs) {
  const v = Math.max(-maxAbs, Math.min(maxAbs, value));
  const halfPct = (Math.abs(v) / maxAbs) * 50;
  const fill = document.getElementById(prefix + '-fill');
  if (v >= 0) { fill.style.left = '50%'; fill.style.width = halfPct + '%'; }
  else { fill.style.left = (50 - halfPct) + '%'; fill.style.width = halfPct + '%'; }
  document.getElementById(prefix + '-val').textContent = value.toFixed(2);
}

function setGasBar(prefix, value) {
  const pct = Math.max(0, Math.min(100, (value / 4095) * 100));
  document.getElementById(prefix + '-fill').style.width = pct + '%';
  document.getElementById(prefix + '-val').textContent = value;
}

async function pollRover() {
  const badge = document.getElementById('rover-conn');
  const meta = document.getElementById('rover-meta');
  try {
    const r = await fetch('/telemetry/rover');
    const s = await r.json();
    badge.textContent = 'status: ' + (s.connected ? 'LIVE' : 'reconnecting');
    badge.style.background = s.connected ? '#1a3a2a' : '#3a1a1a';
    badge.style.color = s.connected ? '#3ddc84' : '#e0522d';
    meta.textContent = s.port ? (s.port + ' · age ' + s.age_ms.toFixed(0) + 'ms') : '';

    // Gas readings (real or simulated) are independent of the ESP32 link
    // status -- the simulator runs regardless of whether the rover is
    // actually connected, so it must not be gated behind s.connected.
    document.getElementById('gas-sim-badge').style.display = s.gas_simulated ? 'inline' : 'none';
    if (s.gas) {
      setGasBar('mq7', s.gas.mq7);
      setGasBar('mq9', s.gas.mq9);
      setGasBar('mq135', s.gas.mq135);
      setGasBar('mq4', s.gas.mq4);
    }

    if (!s.connected || !s.accel || !s.gyro) return;

    const ax = s.accel.x, ay = s.accel.y, az = s.accel.z;
    const roll = Math.atan2(ay, az) * 180 / Math.PI;
    const pitch = Math.atan2(-ax, Math.sqrt(ay * ay + az * az)) * 180 / Math.PI;
    document.getElementById('rover-cube').style.transform =
      'rotateX(' + pitch + 'deg) rotateZ(' + (-roll) + 'deg)';
    document.getElementById('roll-val').textContent = 'roll: ' + roll.toFixed(1) + '°';
    document.getElementById('pitch-val').textContent = 'pitch: ' + pitch.toFixed(1) + '°';

    setAxisBar('acc-x', ax, 1.0);
    setAxisBar('acc-y', ay, 1.0);
    setAxisBar('acc-z', az, 1.0);
    setAxisBar('gyro-x', s.gyro.x, 100);
    setAxisBar('gyro-y', s.gyro.y, 100);
    setAxisBar('gyro-z', s.gyro.z, 100);
  } catch (e) {}
}

async function roverLoop() {
  await pollRover();
  setTimeout(roverLoop, 100);
}
roverLoop();

// ---- manual WASD drive ----
// Repeats the held direction every 150ms rather than firing once on
// keydown, so the Pi-side watchdog (600ms) keeps getting refreshed while a
// key is held and stops the motors quickly if this stream ever stops --
// e.g. the tab loses focus or the network drops mid-turn.
// Not a 1:1 label match -- the physical chassis turned out to be rotated
// 90 deg relative to how the L298N channels/motor directions are wired
// (observed: sending 'forward' actually turned the rover left, 'right'
// actually drove it forward, etc.). Remapped here in software so W/S/A/D
// produce the correct front/back/left/right motion without touching the
// motor server's direction definitions.
const KEY_TO_DIR = {w: 'right', s: 'left', a: 'forward', d: 'backward'};
const heldKeys = [];
let driveInterval = null;

function sendDrive(dir) {
  fetch('/rover/drive/' + dir).catch(() => {});
}

function updateKeyCaps() {
  for (const k of Object.keys(KEY_TO_DIR)) {
    const el = document.getElementById('key-' + k);
    if (el) el.classList.toggle('active', heldKeys.includes(k));
  }
}

const KEY_TO_LABEL = {w: 'front', s: 'back', a: 'left', d: 'right'};  // what the key actually does now

function currentDirection() {
  return heldKeys.length ? KEY_TO_DIR[heldKeys[heldKeys.length - 1]] : null;
}

function refreshDriveLoop() {
  const dir = currentDirection();
  const status = document.getElementById('drive-status');
  if (dir) {
    status.textContent = KEY_TO_LABEL[heldKeys[heldKeys.length - 1]];
    status.style.background = '#1a3a2a';
    status.style.color = '#3ddc84';
    if (!driveInterval) {
      sendDrive(dir);
      driveInterval = setInterval(() => sendDrive(currentDirection()), 150);
    }
  } else {
    status.textContent = 'stopped';
    status.style.background = '#2a3542';
    status.style.color = '#8fa3b8';
    if (driveInterval) {
      clearInterval(driveInterval);
      driveInterval = null;
      sendDrive('stop');
    }
  }
}

window.addEventListener('keydown', (e) => {
  const k = e.key.toLowerCase();
  if (!(k in KEY_TO_DIR)) return;
  if (document.activeElement && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
  e.preventDefault();
  if (!heldKeys.includes(k)) heldKeys.push(k);
  updateKeyCaps();
  refreshDriveLoop();
});

window.addEventListener('keyup', (e) => {
  const k = e.key.toLowerCase();
  if (!(k in KEY_TO_DIR)) return;
  const idx = heldKeys.indexOf(k);
  if (idx !== -1) heldKeys.splice(idx, 1);
  updateKeyCaps();
  refreshDriveLoop();
});

window.addEventListener('blur', () => {
  heldKeys.length = 0;
  updateKeyCaps();
  refreshDriveLoop();
});
</script>
</body></html>"""


def mjpeg_generator(cam):
    while True:
        cam.frame_event.wait(timeout=0.5)
        with cam.lock:
            jpg = cam.latest_jpeg
        if jpg is None:
            continue
        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")


@app.route("/stream/<name>")
def stream(name):
    cam = cameras.get(name)
    if cam is None:
        return jsonify({"error": "unknown camera"}), 404
    return Response(mjpeg_generator(cam), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/frame/<name>")
def frame(name):
    """Single latest JPEG, no-cache. Polled by the dashboard on a timer instead
    of consuming /stream directly -- browsers buffer multipart/x-mixed-replace
    MJPEG internally with no way to discard stale frames, so a continuous
    stream drifts behind real time even when the server has zero backlog.
    A stateless single-frame fetch can't queue: it always returns whatever is
    freshest at request time."""
    cam = cameras.get(name)
    if cam is None:
        return jsonify({"error": "unknown camera"}), 404
    with cam.lock:
        jpg = cam.latest_jpeg
    if jpg is None:
        return "", 204
    resp = Response(jpg, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/stats/<name>")
def get_stats(name):
    cam = cameras.get(name)
    if cam is None:
        return jsonify({"error": "unknown camera"}), 404
    with cam.lock:
        s = dict(cam.stats)
    last_ts = s.pop("_last_frame_ts", 0.0)
    s["last_frame_age_ms"] = (time.time() - last_ts) * 1000 if last_ts else 999999.0
    return jsonify(s)


@app.route("/telemetry/rover")
def rover_telemetry():
    with rover.lock:
        data = dict(rover.reading)
        connected = rover.connected
        port = rover.port
        last_ts = rover._last_ts
    age_ms = (time.time() - last_ts) * 1000 if last_ts else 999999.0
    if age_ms > ROVER_STALE_MS:
        connected = False
    data["connected"] = connected
    data["port"] = port
    data["age_ms"] = age_ms
    # MPU6050 has no magnetometer or barometer -- said explicitly rather
    # than just omitting the keys, so the UI can't be mistaken for a
    # transient dropout of sensors that were never physically present.
    data["mag_available"] = False
    data["baro_available"] = False
    return jsonify(data)


@app.route("/rover/drive/<direction>")
def rover_drive(direction):
    """Proxies a WASD drive command to rover_motor_server.py running
    persistently on the Pi (which holds the gpiozero Motor objects --
    a fresh SSH exec per keypress would be far too slow for real-time
    control). Short timeout so a Pi-side hiccup can't stall this request
    for long; the Pi-side watchdog stops the motors on its own if this
    stream of requests stops arriving.

    Uses a cached IP instead of resolving PI_HOST (mDNS) on every single
    request -- with a command firing every ~150ms while a key is held, a
    multi-second mDNS lookup (which this network has hit repeatedly all
    session) on every request is exactly what "too much latency" looks
    like. Falls back to a fresh resolve only if the cached IP stops
    working (e.g. the Pi got a new DHCP lease)."""
    if direction not in ROVER_MOTOR_DIRECTIONS:
        return jsonify({"error": "unknown direction"}), 404

    ip = get_pi_ip()
    try:
        url = f"http://{ip}:{ROVER_MOTOR_PORT}/drive/{direction}"
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            return Response(resp.read(), mimetype="application/json")
    except Exception as e:
        ip2 = get_pi_ip(force_refresh=True)
        if ip2 == ip:
            return jsonify({"ok": False, "error": str(e)}), 502
        try:
            url2 = f"http://{ip2}:{ROVER_MOTOR_PORT}/drive/{direction}"
            with urllib.request.urlopen(url2, timeout=1.5) as resp:
                return Response(resp.read(), mimetype="application/json")
        except Exception as e2:
            return jsonify({"ok": False, "error": str(e2)}), 502


def open_browser_when_ready():
    deadline = time.time() + 30
    url = "http://127.0.0.1:8091/"
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", 8091), timeout=0.5):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.5)


if __name__ == "__main__":
    if not os.path.exists(MODEL_PATH):
        log(f"ERROR: model not found at {MODEL_PATH}")
        sys.exit(1)

    session, input_name = build_session()
    threading.Thread(target=drone_capture_loop, args=(session, input_name), daemon=True).start()
    threading.Thread(target=webcam_capture_loop, args=(session, input_name), daemon=True).start()
    threading.Thread(target=rover_capture_loop, daemon=True).start()
    threading.Thread(target=gas_simulator_loop, daemon=True).start()
    threading.Thread(target=open_browser_when_ready, daemon=True).start()
    app.run(host="0.0.0.0", port=8091, threaded=True)
