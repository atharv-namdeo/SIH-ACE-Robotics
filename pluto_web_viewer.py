import os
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
import collections

import numpy as np
import cv2
import paramiko
import serial
import serial.tools.list_ports
import onnxruntime as ort
from flask import Flask, Response, jsonify, request

def app_dir():
    # Directory the exe/script lives in. Used for files that must stay
    # external and user-editable across rebuilds (.env, logs) rather than
    # baked into the frozen bundle.
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource_path(name):
    # Directory bundled resources (model, ffmpeg) are extracted to when
    # frozen by PyInstaller; falls back to app_dir() for `python x.py` runs.
    base = getattr(sys, "_MEIPASS", app_dir())
    return os.path.join(base, name)


def _load_dotenv(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())

_load_dotenv(os.path.join(app_dir(), ".env"))

PI_HOST = os.environ.get("PI_HOST", "victor.local")
PI_USER = os.environ.get("PI_USER", "victor")
PI_PASS = os.environ.get("PI_PASS", "changeme")
PI_CAM_CMD = "/home/victor/pluto-venv/bin/python3 /home/victor/start_pi_cam.py"
PI_WEBCAM_CMD = (
    "ffmpeg -f v4l2 -input_format mjpeg -video_size 640x480 -framerate 30 "
    "-i /dev/video0 -f mjpeg -q:v 5 -"
)

_bundled_ffmpeg = resource_path("ffmpeg.exe")
_ffmpeg_default = _bundled_ffmpeg if os.path.exists(_bundled_ffmpeg) else (
    r"C:\Users\Atharv\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0-full_build\bin\ffmpeg.exe"
)
FFMPEG_BIN = os.environ.get("FFMPEG_BIN", _ffmpeg_default)
DRONE_WIDTH, DRONE_HEIGHT = 640, 360
DRONE_FRAME_BYTES = DRONE_WIDTH * DRONE_HEIGHT * 3

IMGSZ = 640
PERSON_CLASS_ID = 0
CONF_THRESH = 0.15
IOU_THRESH = 0.45

MODEL_PATH = resource_path("yolov8n_640.onnx")
FFMPEG_STDERR_LOG = os.path.join(app_dir(), "ffmpeg_stderr.log")

app = Flask(__name__)


def blank_stats():
    return {
        "fps": 0.0,
        "persons": 0,
        "connected": False,
        "last_error": None,
        "frames": 0,
        "latency_ms": 0.0,
        "_last_frame_ts": 0.0,
    }


class CameraState:
    def __init__(self, name):
        self.name = name
        self.lock = threading.Lock()

        self.raw_jpeg = None
        self.raw_event = threading.Event()
        self.raw_stats = blank_stats()

        self.processed_jpeg = None
        self.processed_event = threading.Event()
        self.processed_stats = blank_stats()
        self.processing_enabled = False

        self.steer_command = "NONE"
        self.retry_event = threading.Event()


cameras = {
    "drone": CameraState("drone"),
    "webcam": CameraState("webcam"),
}

ROVER_BAUD = 115200
ROVER_PORT_OVERRIDE = os.environ.get("ROVER_COM_PORT")
ROVER_STALE_MS = 2000
ROVER_MOTOR_PORT = 5055
ROVER_MOTOR_DIRECTIONS = {"forward", "backward", "left", "right", "stop"}

STEER_TO_MOTOR = {
    "RIGHT": "right",
    "LEFT": "left",
    "FRONT": "forward",
    "BACK": "backward",
    "HOLD": None,
    "NONE": None,
}
AUTONOMOUS_BURST_S = 1.0
AUTONOMOUS_BURST_PULSE_S = 0.15
AUTONOMOUS_REEVAL_PAUSE_S = 0.3


class RoverState:
    def __init__(self):
        self.lock = threading.Lock()
        self.reading = {}
        self.connected = False
        self.port = None
        self._last_ts = 0.0
        self.autonomous = False


rover = RoverState()
rover_command_log = collections.deque(maxlen=50)
rover_log_lock = threading.Lock()

pi_link_lock = threading.Lock()
pi_link = {"connected": False, "last_error": None, "ip": None, "checked_ts": 0.0}
motor_status = {"connected": False, "last_error": None, "checked_ts": 0.0}
pi_link_retry_event = threading.Event()
PI_LINK_CHECK_INTERVAL_S = 3


def log(msg):
    print(f"[viewer] {msg}", file=sys.stderr, flush=True)


def log_rover_command(steer_cmd, motor_action):
    with rover_log_lock:
        rover_command_log.appendleft({
            "ts": time.time(),
            "command": steer_cmd,
            "action": motor_action or "hold",
        })


_pi_ip_lock = threading.Lock()
_pi_ip_cache = None


def get_pi_ip(force_refresh=False):
    global _pi_ip_cache
    with _pi_ip_lock:
        if _pi_ip_cache is None or force_refresh:
            try:
                resolved = socket.getaddrinfo(PI_HOST, None)[0][4][0]
                _pi_ip_cache = resolved
                log(f"resolved {PI_HOST} -> {resolved}")
            except OSError as e:
                log(f"could not resolve {PI_HOST}: {e}")
                return PI_HOST
        return _pi_ip_cache


def _host_port(ip, port):
    # bracket literal IPv6 addresses per RFC 3986 (bare ipv6:port is ambiguous)
    return f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}"


def proxy_drive(direction, seq=None):
    if direction not in ROVER_MOTOR_DIRECTIONS:
        return {"ok": False, "error": "unknown direction"}
    ip = get_pi_ip()
    qs = f"?seq={seq}" if seq is not None else ""
    try:
        url = f"http://{_host_port(ip, ROVER_MOTOR_PORT)}/drive/{direction}{qs}"
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        ip2 = get_pi_ip(force_refresh=True)
        if ip2 == ip:
            return {"ok": False, "error": str(e)}
        try:
            url2 = f"http://{_host_port(ip2, ROVER_MOTOR_PORT)}/drive/{direction}{qs}"
            with urllib.request.urlopen(url2, timeout=1.5) as resp:
                return json.loads(resp.read().decode())
        except Exception as e2:
            return {"ok": False, "error": str(e2)}


def pi_link_monitor_loop():
    while True:
        ip = get_pi_ip(force_refresh=True)
        try:
            with socket.create_connection((ip, 22), timeout=2):
                pass
            with pi_link_lock:
                pi_link["connected"] = True
                pi_link["last_error"] = None
                pi_link["ip"] = ip
                pi_link["checked_ts"] = time.time()
        except Exception as e:
            with pi_link_lock:
                pi_link["connected"] = False
                pi_link["last_error"] = str(e)
                pi_link["ip"] = ip
                pi_link["checked_ts"] = time.time()

        try:
            url = f"http://{_host_port(ip, ROVER_MOTOR_PORT)}/ping"
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                resp.read()
            with pi_link_lock:
                motor_status["connected"] = True
                motor_status["last_error"] = None
                motor_status["checked_ts"] = time.time()
        except Exception as e:
            with pi_link_lock:
                motor_status["connected"] = False
                motor_status["last_error"] = str(e)
                motor_status["checked_ts"] = time.time()

        pi_link_retry_event.clear()
        pi_link_retry_event.wait(PI_LINK_CHECK_INTERVAL_S)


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
        preds = preds.transpose(1, 0)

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


def run_inference(frame, session, input_name):
    blob, scale, left, top = preprocess(frame)
    with session_lock:
        outputs = session.run(None, {input_name: blob})
    return postprocess(outputs[0], scale, left, top, frame.shape[1], frame.shape[0])


def infer_draw_encode(frame, session, input_name):
    detections = run_inference(frame, session, input_name)
    for (x1, y1, x2, y2, conf) in detections:
        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
        cv2.putText(frame, f"person {conf:.2f}", (x1, max(0, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1, cv2.LINE_AA)
    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return (jpg.tobytes() if ok else None), len(detections)


TARGET_SWITCH_IOU_THRESHOLD = 0.3
TARGET_HEIGHT_RATIO = 0.5
DEAD_ZONE_X = 0.12
DEAD_ZONE_SIZE = 0.08


def bbox_iou(box_a, box_b):
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def select_target(people, prev_target_bbox):
    if not people:
        return None
    if prev_target_bbox is not None:
        best = max(people, key=lambda p: bbox_iou(p[:4], prev_target_bbox))
        if bbox_iou(best[:4], prev_target_bbox) >= TARGET_SWITCH_IOU_THRESHOLD:
            return best
    return max(people, key=lambda p: (p[2] - p[0]) * (p[3] - p[1]))


def compute_direction(bbox, frame_w, frame_h):
    x1, y1, x2, y2 = bbox
    box_cx = (x1 + x2) / 2.0
    dx_ratio = (box_cx - frame_w / 2.0) / (frame_w / 2.0)
    if dx_ratio > DEAD_ZONE_X:
        return "RIGHT"
    if dx_ratio < -DEAD_ZONE_X:
        return "LEFT"

    height_ratio = (y2 - y1) / frame_h
    diff = height_ratio - TARGET_HEIGHT_RATIO
    if diff < -DEAD_ZONE_SIZE:
        return "FRONT"
    if diff > DEAD_ZONE_SIZE:
        return "BACK"
    return "HOLD"


def infer_draw_encode_rover(frame, session, input_name, prev_target):
    frame_h, frame_w = frame.shape[:2]
    people = run_inference(frame, session, input_name)
    target = select_target(people, prev_target)
    new_target = target[:4] if target is not None else None

    command = "NONE"
    if target is not None:
        command = compute_direction(target[:4], frame_w, frame_h)

    for (x1, y1, x2, y2, conf) in people:
        is_target = target is not None and (x1, y1, x2, y2, conf) == target
        color = (0, 255, 0) if is_target else (0, 0, 255)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        cv2.putText(frame, f"person {conf:.2f}", (x1, max(0, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)

    frame_center = (frame_w // 2, frame_h // 2)
    if target is not None and command in ("LEFT", "RIGHT"):
        tx1, ty1, tx2, ty2, _ = target
        box_center = (int((tx1 + tx2) / 2), int((ty1 + ty2) / 2))
        cv2.arrowedLine(frame, frame_center, box_center, (0, 255, 255), 3, tipLength=0.25)
    elif command in ("FRONT", "BACK"):
        cv2.circle(frame, frame_center, 10, (0, 255, 255), 2)
    elif command == "HOLD":
        cv2.circle(frame, frame_center, 10, (0, 255, 0), -1)

    cmd_color = (0, 255, 0) if command not in ("NONE", "HOLD") else (0, 255, 255)
    cv2.putText(frame, command, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, cmd_color, 2)

    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return (jpg.tobytes() if ok else None), len(people), command, new_target


def publish_raw(cam, frame, frame_times):
    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        return
    now = time.time()
    frame_times.append(now)
    while frame_times and now - frame_times[0] > 2.0:
        frame_times.pop(0)
    fps = len(frame_times) / 2.0
    with cam.lock:
        cam.raw_jpeg = jpg.tobytes()
        cam.raw_stats["fps"] = fps
        cam.raw_stats["frames"] += 1
        cam.raw_stats["_last_frame_ts"] = now
    cam.raw_event.set()
    cam.raw_event.clear()


def publish_processed(cam, jpg_bytes, n_detections, t0, frame_times, steer_cmd=None):
    latency_ms = (time.time() - t0) * 1000
    now = time.time()
    frame_times.append(now)
    while frame_times and now - frame_times[0] > 2.0:
        frame_times.pop(0)
    fps = len(frame_times) / 2.0
    with cam.lock:
        cam.processed_jpeg = jpg_bytes
        cam.processed_stats["fps"] = fps
        cam.processed_stats["persons"] = n_detections
        cam.processed_stats["frames"] += 1
        cam.processed_stats["latency_ms"] = latency_ms
        cam.processed_stats["_last_frame_ts"] = now
        if steer_cmd is not None:
            cam.steer_command = steer_cmd
    cam.processed_event.set()
    cam.processed_event.clear()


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


def open_pi_drone_stream():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(PI_HOST, username=PI_USER, password=PI_PASS, timeout=10)
    transport = client.get_transport()
    transport.set_keepalive(5)
    chan = transport.open_session()
    chan.settimeout(10)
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
                "-flags", "low_delay", "-flags2", "fast",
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
            cam.raw_stats["connected"] = True
            cam.processed_stats["connected"] = True
            cam.raw_stats["last_error"] = None
            cam.processed_stats["last_error"] = None

        raw_times, proc_times = [], []
        while True:
            buf = frame_q.get()
            if buf is None:
                log(f"[{cam.name}] short read from ffmpeg, ending session")
                break

            frame = np.frombuffer(buf, dtype=np.uint8).reshape(DRONE_HEIGHT, DRONE_WIDTH, 3).copy()
            publish_raw(cam, frame, raw_times)

            with cam.lock:
                should_process = cam.processing_enabled
            if should_process:
                t0 = time.time()
                jpg_bytes, n = infer_draw_encode(frame, session, input_name)
                if jpg_bytes is not None:
                    publish_processed(cam, jpg_bytes, n, t0, proc_times)

    except Exception as e:
        log(f"[{cam.name}] stream session error: {e}")
        with cam.lock:
            cam.raw_stats["last_error"] = str(e)
            cam.processed_stats["last_error"] = str(e)
    finally:
        with cam.lock:
            cam.raw_stats["connected"] = False
            cam.processed_stats["connected"] = False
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
        cam.retry_event.clear()
        if cam.retry_event.wait(backoff):
            cam.retry_event.clear()
            backoff = 2
        else:
            backoff = min(backoff * 1.5, 15)


def open_pi_webcam_stream():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(PI_HOST, username=PI_USER, password=PI_PASS, timeout=10)
    transport = client.get_transport()
    transport.set_keepalive(5)
    chan = transport.open_session()
    chan.settimeout(10)
    chan.exec_command(PI_WEBCAM_CMD)
    return client, chan


def mjpeg_channel_reader(chan, frame_q, stop_event):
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

            if len(buf) > 2_000_000:
                buf.clear()
    finally:
        frame_q.put(None)


def run_webcam_session(cam, session, input_name):
    client = None
    chan = None
    reader_thread = None
    stop_event = threading.Event()
    frame_q = queue.Queue(maxsize=1)
    prev_target = None
    try:
        log(f"[{cam.name}] connecting to Pi {PI_HOST} ...")
        client, chan = open_pi_webcam_stream()
        log(f"[{cam.name}] webcam stream command started")

        reader_thread = threading.Thread(target=mjpeg_channel_reader, args=(chan, frame_q, stop_event), daemon=True)
        reader_thread.start()

        with cam.lock:
            cam.raw_stats["connected"] = True
            cam.processed_stats["connected"] = True
            cam.raw_stats["last_error"] = None
            cam.processed_stats["last_error"] = None

        raw_times, proc_times = [], []
        while True:
            jpg_in = frame_q.get()
            if jpg_in is None:
                log(f"[{cam.name}] stream ended")
                break
            if len(jpg_in) < 1000:
                continue

            frame = cv2.imdecode(np.frombuffer(jpg_in, dtype=np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                continue
            publish_raw(cam, frame, raw_times)

            with rover.lock:
                autonomous = rover.autonomous
            with cam.lock:
                should_process = cam.processing_enabled or autonomous
            if should_process:
                t0 = time.time()
                jpg_bytes, n, steer_cmd, prev_target = infer_draw_encode_rover(frame, session, input_name, prev_target)
                if jpg_bytes is not None:
                    publish_processed(cam, jpg_bytes, n, t0, proc_times, steer_cmd)

    except Exception as e:
        log(f"[{cam.name}] stream session error: {e}")
        with cam.lock:
            cam.raw_stats["last_error"] = str(e)
            cam.processed_stats["last_error"] = str(e)
    finally:
        with cam.lock:
            cam.raw_stats["connected"] = False
            cam.processed_stats["connected"] = False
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
        cam.retry_event.clear()
        if cam.retry_event.wait(backoff):
            cam.retry_event.clear()
            backoff = 2
        else:
            backoff = min(backoff * 1.5, 15)


def autonomous_drive_loop():
    while True:
        with rover.lock:
            active = rover.autonomous
        if not active:
            time.sleep(0.2)
            continue

        with cameras["webcam"].lock:
            steer_cmd = cameras["webcam"].steer_command
        motor_action = STEER_TO_MOTOR.get(steer_cmd)
        log_rover_command(steer_cmd, motor_action)

        if motor_action:
            burst_end = time.time() + AUTONOMOUS_BURST_S
            while time.time() < burst_end:
                with rover.lock:
                    if not rover.autonomous:
                        break
                proxy_drive(motor_action)
                time.sleep(AUTONOMOUS_BURST_PULSE_S)
            proxy_drive("stop")

        time.sleep(AUTONOMOUS_REEVAL_PAUSE_S)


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

        ser.readline()

        while True:
            raw = ser.readline()
            if not raw:
                continue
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


PI_ROVER_DEVICE_CANDIDATES = ["/dev/ttyUSB0", "/dev/serial0"]


def run_rover_session_via_pi(device_path):
    log(f"[rover] connecting to Pi {PI_HOST} for {device_path} ...")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(PI_HOST, username=PI_USER, password=PI_PASS, timeout=10)
    transport = client.get_transport()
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
                if len(buf) > 4096:
                    buf = buf[-1024:]
            else:
                time.sleep(0.05)
                if not got_any and time.time() - idle_start > 4:
                    raise RuntimeError(f"{device_path}: no data within 4s")
        if not got_any:
            raise RuntimeError(f"{device_path}: connection closed with no data (device missing or ESP32 not sending)")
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


GAS_RANGES = {
    "mq7": (300, 550),
    "mq9": (280, 520),
    "mq135": (400, 700),
    "mq4": (320, 560),
}


def gas_reading_loop():
    values = {k: (lo + hi) / 2 for k, (lo, hi) in GAS_RANGES.items()}
    while True:
        for k, (lo, hi) in GAS_RANGES.items():
            values[k] += random.uniform(-8, 8)
            values[k] = max(lo, min(hi, values[k]))
        with rover.lock:
            if not rover.connected:
                rover.reading = dict(rover.reading)
                rover.reading["gas"] = {k: int(v) for k, v in values.items()}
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
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[rover] {device_path} failed: {e}")
                if last_err is not None:
                    raise last_err
        except Exception as e:
            log(f"[rover] session error: {e}")
        time.sleep(backoff)
        backoff = min(backoff * 1.5, 15)


@app.route("/")
def index():
    return DASHBOARD_HTML


def mjpeg_generator_raw(cam):
    while True:
        cam.raw_event.wait(timeout=0.5)
        with cam.lock:
            jpg = cam.raw_jpeg
        if jpg is None:
            continue
        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")


@app.route("/frame_raw/<name>")
def frame_raw(name):
    cam = cameras.get(name)
    if cam is None:
        return jsonify({"error": "unknown camera"}), 404
    with cam.lock:
        jpg = cam.raw_jpeg
    if jpg is None:
        return "", 204
    resp = Response(jpg, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/frame_processed/<name>")
def frame_processed(name):
    cam = cameras.get(name)
    if cam is None:
        return jsonify({"error": "unknown camera"}), 404
    with cam.lock:
        jpg = cam.processed_jpeg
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
        raw = dict(cam.raw_stats)
        proc = dict(cam.processed_stats)
        proc["processing_enabled"] = cam.processing_enabled
        proc["steer_command"] = cam.steer_command
    now = time.time()
    raw_ts = raw.pop("_last_frame_ts", 0.0)
    raw["last_frame_age_ms"] = (now - raw_ts) * 1000 if raw_ts else 999999.0
    proc_ts = proc.pop("_last_frame_ts", 0.0)
    proc["last_frame_age_ms"] = (now - proc_ts) * 1000 if proc_ts else 999999.0
    return jsonify({"raw": raw, "processed": proc})


@app.route("/toggle/<name>/<state>")
def toggle_processing(name, state):
    cam = cameras.get(name)
    if cam is None or state not in ("on", "off"):
        return jsonify({"error": "bad request"}), 404
    with cam.lock:
        cam.processing_enabled = (state == "on")
    return jsonify({"ok": True, "processing": cam.processing_enabled})


@app.route("/telemetry/rover")
def rover_telemetry():
    with rover.lock:
        data = dict(rover.reading)
        connected = rover.connected
        port = rover.port
        last_ts = rover._last_ts
        autonomous = rover.autonomous
    age_ms = (time.time() - last_ts) * 1000 if last_ts else 999999.0
    if age_ms > ROVER_STALE_MS:
        connected = False
    data["connected"] = connected
    data["port"] = port
    data["age_ms"] = age_ms
    data["mag_available"] = False
    data["baro_available"] = False
    data["autonomous"] = autonomous
    return jsonify(data)


@app.route("/status")
def connection_status():
    with pi_link_lock:
        pi_link_out = dict(pi_link)
        motor_out = dict(motor_status)
    drone_stats = cameras["drone"].raw_stats
    webcam_stats = cameras["webcam"].raw_stats
    with cameras["drone"].lock:
        drone_out = {"connected": drone_stats["connected"], "last_error": drone_stats["last_error"]}
    with cameras["webcam"].lock:
        webcam_out = {"connected": webcam_stats["connected"], "last_error": webcam_stats["last_error"]}
    return jsonify({
        "pi_link": pi_link_out,
        "motor": motor_out,
        "drone": drone_out,
        "webcam": webcam_out,
    })


@app.route("/retry/<name>")
def retry_connection(name):
    if name == "pi_link" or name == "motor":
        pi_link_retry_event.set()
    elif name == "drone":
        cameras["drone"].retry_event.set()
    elif name == "webcam":
        cameras["webcam"].retry_event.set()
    else:
        return jsonify({"ok": False, "error": "unknown subsystem"}), 404
    return jsonify({"ok": True})


@app.route("/rover/drive/<direction>")
def rover_drive(direction):
    with rover.lock:
        if rover.autonomous:
            return jsonify({"ok": False, "error": "autonomous mode active"}), 409
    if direction not in ROVER_MOTOR_DIRECTIONS:
        return jsonify({"error": "unknown direction"}), 404
    seq_raw = request.args.get("seq")
    seq = int(seq_raw) if seq_raw is not None and seq_raw.isdigit() else None
    return jsonify(proxy_drive(direction, seq))


@app.route("/rover/autonomous/<state>")
def rover_autonomous_toggle(state):
    if state not in ("on", "off"):
        return jsonify({"error": "bad request"}), 404
    with rover.lock:
        rover.autonomous = (state == "on")
    if state == "off":
        proxy_drive("stop")
    return jsonify({"ok": True, "autonomous": state == "on"})


@app.route("/rover/log")
def rover_log():
    with rover_log_lock:
        return jsonify(list(rover_command_log))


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


DASHBOARD_HTML = """<!doctype html>
<html><head><title>Pluto SAR - Mission Control</title>
<style>
body{background:#0b0f14;color:#d8e2ea;font-family:sans-serif;margin:0;padding:16px}
.board{display:flex;gap:14px;align-items:flex-start}
.col{flex:1;min-width:260px;display:flex;flex-direction:column;gap:12px}
.feed-box{position:relative;width:100%;aspect-ratio:4/3;background:#05080c;border:1px solid #2a3542;border-radius:6px;overflow:hidden}
.feed-box img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:block}
.feed-box .no-signal{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
                      color:#3f4e5c;font-size:11px;letter-spacing:.08em;text-transform:uppercase;text-align:center;padding:0 10px}
.feed-box.skeleton-box{border-style:dashed;opacity:.55}
.feed-box.skeleton-box .no-signal{color:#5a6b78}
h1{font-size:18px;margin:0 0 14px 0}
h4{margin:0 0 8px 0;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:#8fa3b8}
.card{background:#111823;border:1px solid #2a3542;border-radius:8px;padding:12px}
.card.skeleton{border-style:dashed;opacity:.55}
.skeleton p{font-size:11px;color:#6b7d8a;margin:4px 0 0 0}
.stats{display:flex;gap:10px;margin-top:8px;font-size:11px;color:#8fa3b8;flex-wrap:wrap}
.amber{color:#e0a92d}.red{color:#e0522d}.green{color:#3ddc84}
.badge{display:inline-block;font-size:10px;padding:2px 7px;border-radius:9px;background:#1a3a2a;color:#3ddc84}
.key-hint{font-size:10px;color:#5a6b78;margin-top:8px;display:flex;align-items:center;gap:6px}
.key-hint b{color:#8fa3b8;background:#1a222e;border:1px solid #2a3542;border-radius:3px;padding:0 5px}
.key-cap.mini{width:22px;height:22px;font-size:11px;border-radius:4px;flex-shrink:0}

.scene{perspective:500px;width:110px;height:110px;margin:0 auto 6px auto}
.cube{width:110px;height:110px;position:relative;transform-style:preserve-3d;transition:transform .08s linear}
.face{position:absolute;width:110px;height:110px;border:2px solid #3ddc84;background:rgba(61,220,132,.12);
      display:flex;align-items:center;justify-content:center;font-size:10px;color:#8fa3b8;box-sizing:border-box}
.f-front{transform:translateZ(55px)}
.f-back{transform:rotateY(180deg) translateZ(55px)}
.f-right{transform:rotateY(90deg) translateZ(55px)}
.f-left{transform:rotateY(-90deg) translateZ(55px)}
.f-top{transform:rotateX(90deg) translateZ(55px);border-color:#e0a92d;background:rgba(224,169,45,.15)}
.f-bottom{transform:rotateX(-90deg) translateZ(55px)}
.attitude-readout{text-align:center;font-size:11px;color:#8fa3b8}

.axis-row{display:flex;align-items:center;gap:6px;margin:4px 0;font-size:11px}
.axis-label{width:14px;color:#8fa3b8}
.axis-track{position:relative;flex:1;height:8px;background:#1a222e;border-radius:4px;overflow:hidden}
.axis-mid{position:absolute;left:50%;top:0;bottom:0;width:1px;background:#3a4656}
.axis-fill{position:absolute;top:0;bottom:0;background:#3ddc84;border-radius:4px}
.axis-val{width:50px;text-align:right;font-variant-numeric:tabular-nums;color:#d8e2ea;font-size:10px}

.gas-row{margin:6px 0}
.gas-row .glabel{display:flex;justify-content:space-between;font-size:10px;color:#8fa3b8;margin-bottom:2px}
.gas-track{height:8px;background:#1a222e;border-radius:4px;overflow:hidden}
.gas-fill{height:100%;width:0;background:#4aa3ff;border-radius:4px;transition:width .15s linear}

.key-cap{display:flex;align-items:center;justify-content:center;background:#1a222e;border:1px solid #2a3542;
         border-radius:6px;font-weight:bold;color:#8fa3b8;user-select:none;width:44px;height:44px;font-size:13px}
.key-cap.active{background:#1a3a2a;border-color:#3ddc84;color:#3ddc84}
.keys-wasd{display:grid;grid-template-columns:repeat(3,44px);grid-template-rows:repeat(2,44px);gap:5px;justify-content:center;margin-top:8px}

.toggle-row{display:flex;gap:8px;margin-top:8px}
.toggle-btn{flex:1;padding:8px;text-align:center;border-radius:6px;border:1px solid #2a3542;background:#1a222e;
            color:#8fa3b8;font-size:12px;cursor:pointer;user-select:none}
.toggle-btn.active{background:#1a3a2a;border-color:#3ddc84;color:#3ddc84}

.status-card{margin-bottom:14px}
.status-grid{display:flex;gap:10px;flex-wrap:wrap}
.status-item{display:flex;align-items:center;gap:6px;background:#1a222e;border:1px solid #2a3542;
             border-radius:6px;padding:6px 10px;font-size:11px}
.status-dot{width:8px;height:8px;border-radius:50%;background:#5a6b78;flex-shrink:0}
.status-dot.on{background:#3ddc84}
.status-dot.off{background:#e0522d}
.status-label{color:#d8e2ea;font-weight:bold}
.status-err{color:#6b7d8a;max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.status-retry{cursor:pointer;color:#4aa3ff;font-size:10px;padding:2px 6px;border:1px solid #2a3542;
              border-radius:4px;background:#111823;user-select:none}
.status-retry:hover{border-color:#4aa3ff}
.mode-active{margin-top:8px;text-align:center;font-size:11px;font-weight:bold;letter-spacing:.05em;
             padding:4px;border-radius:5px;background:#1a3a2a;color:#3ddc84}
.mode-active.auto{background:#3a2a1a;color:#e0a92d}

.log-box{max-height:130px;overflow-y:auto;font-family:Consolas,monospace;font-size:10px;color:#8fa3b8;
         background:#0d131a;border:1px solid #22303c;border-radius:6px;padding:6px;margin-top:8px}
.log-box div{padding:2px 0;border-bottom:1px solid #182028}
.log-box .act-forward,.log-box .act-backward,.log-box .act-left,.log-box .act-right{color:#3ddc84}
.log-box .act-hold{color:#5a6b78}
</style></head>
<body>
<h1>Pluto SAR &mdash; Mission Control</h1>
<div class="card status-card">
  <h4>Connection status</h4>
  <div class="status-grid" id="status-grid">
    <div class="status-item" id="status-pi_link">
      <span class="status-dot"></span><span class="status-label">PI LINK</span>
      <span class="status-err"></span><span class="status-retry" onclick="retryConn('pi_link')">retry</span>
    </div>
    <div class="status-item" id="status-motor">
      <span class="status-dot"></span><span class="status-label">MOTOR</span>
      <span class="status-err"></span><span class="status-retry" onclick="retryConn('motor')">retry</span>
    </div>
    <div class="status-item" id="status-drone">
      <span class="status-dot"></span><span class="status-label">DRONE CAM</span>
      <span class="status-err"></span><span class="status-retry" onclick="retryConn('drone')">retry</span>
    </div>
    <div class="status-item" id="status-webcam">
      <span class="status-dot"></span><span class="status-label">WEBCAM</span>
      <span class="status-err"></span><span class="status-retry" onclick="retryConn('webcam')">retry</span>
    </div>
  </div>
</div>
<div class="board">

  <div class="col">
    <div class="card">
      <h4>Scout drone live feed</h4>
      <div class="feed-box">
        <img id="img-drone-raw">
        <div class="no-signal" id="nosig-drone-raw">NO SIGNAL</div>
      </div>
      <div class="stats" id="stats-drone-raw">
        <span data-k="fps">fps: --</span>
        <span data-k="conn">status: --</span>
        <span data-k="age">age: --</span>
      </div>
    </div>
    <div class="card">
      <h4>Rover cam feed</h4>
      <div class="feed-box">
        <img id="img-webcam-raw">
        <div class="no-signal" id="nosig-webcam-raw">NO SIGNAL</div>
      </div>
      <div class="stats" id="stats-webcam-raw">
        <span data-k="fps">fps: --</span>
        <span data-k="conn">status: --</span>
        <span data-k="age">age: --</span>
      </div>
    </div>
    <div class="card skeleton">
      <h4>Pixhawk camera live</h4>
      <div class="feed-box skeleton-box">
        <div class="no-signal">PIXHAWK FEED<br>NOT INTEGRATED YET</div>
      </div>
    </div>
  </div>

  <div class="col">
    <div class="card">
      <h4>Scout drone detection <span class="badge" id="drone-proc-badge" style="display:none">LIVE</span></h4>
      <div class="feed-box">
        <img id="img-drone-proc">
        <div class="no-signal" id="nosig-drone-proc">PRESS Q TO ENABLE</div>
      </div>
      <div class="key-hint"><div class="key-cap mini" id="key-q">Q</div> press to toggle detection on this feed</div>
    </div>
    <div class="card">
      <h4>Rover detection + autopilot <span class="badge" id="webcam-proc-badge" style="display:none">LIVE</span></h4>
      <div class="feed-box">
        <img id="img-webcam-proc">
        <div class="no-signal" id="nosig-webcam-proc">PRESS E TO ENABLE</div>
      </div>
      <div class="key-hint"><div class="key-cap mini" id="key-e">E</div> press to toggle detection (always on in autonomous mode)</div>
    </div>
    <div class="card skeleton">
      <h4>Pixhawk detection</h4>
      <div class="feed-box skeleton-box">
        <div class="no-signal">PIXHAWK DETECTION<br>NOT INTEGRATED YET</div>
      </div>
      <div class="key-hint"><div class="key-cap mini" id="key-r">R</div> reserved, not wired up yet</div>
    </div>
  </div>

  <div class="col">
    <div class="card skeleton">
      <h4>Scout drone telemetry</h4>
      <p>Not integrated yet -- MSP link pending. Would update every 3-5s.</p>
    </div>
    <div class="card">
      <h4>Rover controls <span class="badge" id="drive-status">stopped</span></h4>
      <div class="toggle-row">
        <div class="toggle-btn" id="mode-manual">Manual</div>
        <div class="toggle-btn" id="mode-auto">Autonomous</div>
      </div>
      <div class="mode-active" id="mode-active-label">ACTIVE: MANUAL</div>
      <div class="keys-wasd">
        <div></div><div class="key-cap" id="key-w">W</div><div></div>
        <div class="key-cap" id="key-a">A</div><div class="key-cap" id="key-s">S</div><div class="key-cap" id="key-d">D</div>
      </div>
      <div class="key-hint">manual mode: click page, hold W/A/S/D</div>
      <h4 style="margin-top:14px">Gas sensors</h4>
      <div class="gas-row"><div class="glabel"><span>MQ-7 (CO)</span><span id="mq7-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq7-fill"></div></div></div>
      <div class="gas-row"><div class="glabel"><span>MQ-9 (CO/flammable)</span><span id="mq9-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq9-fill"></div></div></div>
      <div class="gas-row"><div class="glabel"><span>MQ-135 (air quality)</span><span id="mq135-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq135-fill"></div></div></div>
      <div class="gas-row"><div class="glabel"><span>MQ-4 (methane)</span><span id="mq4-val">--</span></div><div class="gas-track"><div class="gas-fill" id="mq4-fill"></div></div></div>
      <h4 style="margin-top:14px">Autonomous steering log</h4>
      <div class="log-box" id="cmd-log"></div>
    </div>
    <div class="card skeleton">
      <h4>Pixhawk / ArduPilot window</h4>
      <p>Not integrated yet.</p>
    </div>
  </div>

  <div class="col">
    <div class="card skeleton" style="min-height:220px">
      <h4>Disaster scan log</h4>
      <p>Not integrated yet. Will show: last scan time, disaster type, location, area, risk level.</p>
    </div>
    <div class="card skeleton" style="min-height:260px">
      <h4>Secondary detection model</h4>
      <p>Not integrated yet.</p>
    </div>
    <div class="card">
      <h4>Rover attitude</h4>
      <div class="scene"><div class="cube" id="rover-cube">
        <div class="face f-front">FRONT</div><div class="face f-back">BACK</div>
        <div class="face f-right">R</div><div class="face f-left">L</div>
        <div class="face f-top">TOP</div><div class="face f-bottom">BTM</div>
      </div></div>
      <div class="attitude-readout"><span id="roll-val">roll: --</span> &nbsp; <span id="pitch-val">pitch: --</span></div>
      <div class="axis-row"><span class="axis-label">X</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="acc-x-fill"></div></div><span class="axis-val" id="acc-x-val">--</span></div>
      <div class="axis-row"><span class="axis-label">Y</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="acc-y-fill"></div></div><span class="axis-val" id="acc-y-val">--</span></div>
      <div class="axis-row"><span class="axis-label">Z</span><div class="axis-track"><div class="axis-mid"></div><div class="axis-fill" id="acc-z-fill"></div></div><span class="axis-val" id="acc-z-val">--</span></div>
      <div class="key-hint" id="rover-conn-meta">mag/baro: not available on this IMU</div>
    </div>
  </div>

</div>

<script>
const seqRaw = {drone: 0, webcam: 0};
const lastUrlRaw = {drone: null, webcam: null};
const seqProc = {drone: 0, webcam: 0};
const lastUrlProc = {drone: null, webcam: null};
let qOn = false, eOn = false, rOn = false;
let autonomousOn = false;

async function pollFrame(kind, name, seqMap, lastUrlMap) {
  const mySeq = ++seqMap[name];
  try {
    const suffix = kind === 'raw' ? 'raw' : 'proc';
    const nosig = document.getElementById('nosig-' + name + '-' + suffix);
    const r = await fetch('/frame_' + kind + '/' + name + '?t=' + Date.now());
    if (r.status !== 200) {
      if (nosig) nosig.style.display = 'flex';
      return;
    }
    const blob = await r.blob();
    if (mySeq !== seqMap[name]) return;
    const url = URL.createObjectURL(blob);
    const img = document.getElementById('img-' + name + '-' + suffix);
    img.src = url;
    if (nosig) nosig.style.display = 'none';
    if (lastUrlMap[name]) URL.revokeObjectURL(lastUrlMap[name]);
    lastUrlMap[name] = url;
  } catch (e) {
    const suffix = kind === 'raw' ? 'raw' : 'proc';
    const nosig = document.getElementById('nosig-' + name + '-' + suffix);
    if (nosig) nosig.style.display = 'flex';
  }
}

async function pollStats(name) {
  try {
    const r = await fetch('/stats/' + name);
    const s = await r.json();

    const rawEl = document.getElementById('stats-' + name + '-raw');
    if (rawEl) {
      rawEl.querySelector('[data-k=fps]').textContent = 'fps: ' + s.raw.fps.toFixed(1);
      const c = rawEl.querySelector('[data-k=conn]');
      c.textContent = 'status: ' + (s.raw.connected ? 'LIVE' : 'reconnecting');
      c.className = s.raw.connected ? 'green' : 'red';
      const age = rawEl.querySelector('[data-k=age]');
      age.textContent = 'age: ' + s.raw.last_frame_age_ms.toFixed(0) + 'ms';
      age.className = s.raw.last_frame_age_ms > 1000 ? 'red' : (s.raw.last_frame_age_ms > 300 ? 'amber' : '');
    }

    const badge = document.getElementById(name + '-proc-badge');
    if (badge) badge.style.display = s.processed.processing_enabled ? 'inline' : 'none';
  } catch (e) {}
}

async function frameStatsLoop() {
  const jobs = [pollFrame('raw', 'drone', seqRaw, lastUrlRaw), pollFrame('raw', 'webcam', seqRaw, lastUrlRaw),
                pollStats('drone'), pollStats('webcam')];
  if (qOn) jobs.push(pollFrame('processed', 'drone', seqProc, lastUrlProc));
  if (eOn || autonomousOn) jobs.push(pollFrame('processed', 'webcam', seqProc, lastUrlProc));
  await Promise.all(jobs);
  setTimeout(frameStatsLoop, 150);
}
frameStatsLoop();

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
  try {
    const r = await fetch('/telemetry/rover');
    const s = await r.json();

    if (s.gas) {
      setGasBar('mq7', s.gas.mq7); setGasBar('mq9', s.gas.mq9);
      setGasBar('mq135', s.gas.mq135); setGasBar('mq4', s.gas.mq4);
    }

    const wasAutonomous = autonomousOn;
    autonomousOn = s.autonomous;
    document.getElementById('mode-auto').classList.toggle('active', autonomousOn);
    document.getElementById('mode-manual').classList.toggle('active', !autonomousOn);
    const modeLabel = document.getElementById('mode-active-label');
    modeLabel.textContent = 'ACTIVE: ' + (autonomousOn ? 'AUTONOMOUS' : 'MANUAL');
    modeLabel.classList.toggle('auto', autonomousOn);
    if (wasAutonomous && !autonomousOn && !eOn) resetProcOverlay('webcam', 'PRESS E TO ENABLE');

    if (!s.connected || !s.accel || !s.gyro) return;
    const ax = s.accel.x, ay = s.accel.y, az = s.accel.z;
    const roll = Math.atan2(ay, az) * 180 / Math.PI;
    const pitch = Math.atan2(-ax, Math.sqrt(ay * ay + az * az)) * 180 / Math.PI;
    document.getElementById('rover-cube').style.transform = 'rotateX(' + pitch + 'deg) rotateZ(' + (-roll) + 'deg)';
    document.getElementById('roll-val').textContent = 'roll: ' + roll.toFixed(1) + '\u00b0';
    document.getElementById('pitch-val').textContent = 'pitch: ' + pitch.toFixed(1) + '\u00b0';
    setAxisBar('acc-x', ax, 1.0); setAxisBar('acc-y', ay, 1.0); setAxisBar('acc-z', az, 1.0);
  } catch (e) {}
}
async function roverLoop() { await pollRover(); setTimeout(roverLoop, 200); }
roverLoop();

async function pollLog() {
  try {
    const r = await fetch('/rover/log');
    const entries = await r.json();
    const box = document.getElementById('cmd-log');
    box.innerHTML = entries.map(e => {
      const t = new Date(e.ts * 1000).toLocaleTimeString();
      return '<div>' + t + ' &mdash; ' + e.command + ' <span class="act-' + e.action + '">' + e.action + '</span></div>';
    }).join('');
  } catch (e) {}
}
async function logLoop() { await pollLog(); setTimeout(logLoop, 1000); }
logLoop();

function retryConn(name) { fetch('/retry/' + name).catch(() => {}); }

async function pollStatus() {
  try {
    const r = await fetch('/status');
    const d = await r.json();
    for (const name of ['pi_link', 'motor', 'drone', 'webcam']) {
      const item = document.getElementById('status-' + name);
      if (!item) continue;
      const info = d[name] || {};
      const dot = item.querySelector('.status-dot');
      const err = item.querySelector('.status-err');
      dot.classList.toggle('on', !!info.connected);
      dot.classList.toggle('off', !info.connected);
      const msg = info.connected ? 'ok' : (info.last_error || 'not connected');
      err.textContent = msg;
      err.title = msg;
    }
  } catch (e) {}
}
async function statusLoop() { await pollStatus(); setTimeout(statusLoop, 1500); }
statusLoop();

const KEY_TO_DIR = {w: 'right', s: 'left', a: 'forward', d: 'backward'};
const KEY_TO_LABEL = {w: 'front', s: 'back', a: 'left', d: 'right'};
const heldKeys = [];
let driveInterval = null;
let driveSeq = 0;

function sendDrive(dir) { fetch('/rover/drive/' + dir + '?seq=' + (++driveSeq)).catch(() => {}); }
function updateKeyCaps() {
  for (const k of Object.keys(KEY_TO_DIR)) {
    const el = document.getElementById('key-' + k);
    if (el) el.classList.toggle('active', heldKeys.includes(k));
  }
}
function currentDirection() { return heldKeys.length ? KEY_TO_DIR[heldKeys[heldKeys.length - 1]] : null; }

function refreshDriveLoop() {
  const dir = currentDirection();
  const status = document.getElementById('drive-status');
  if (dir) {
    status.textContent = KEY_TO_LABEL[heldKeys[heldKeys.length - 1]];
    status.style.background = '#1a3a2a'; status.style.color = '#3ddc84';
    if (!driveInterval) { sendDrive(dir); driveInterval = setInterval(() => sendDrive(currentDirection()), 150); }
  } else {
    status.textContent = 'stopped';
    status.style.background = ''; status.style.color = '';
    if (driveInterval) { clearInterval(driveInterval); driveInterval = null; sendDrive('stop'); }
  }
}

function setAutonomous(on) {
  fetch('/rover/autonomous/' + (on ? 'on' : 'off')).catch(() => {});
}
document.getElementById('mode-manual').addEventListener('click', () => setAutonomous(false));
document.getElementById('mode-auto').addEventListener('click', () => setAutonomous(true));

function resetProcOverlay(name, text) {
  const nosig = document.getElementById('nosig-' + name + '-proc');
  if (nosig) { nosig.textContent = text; nosig.style.display = 'flex'; }
}

function setQ(on) {
  qOn = on;
  document.getElementById('key-q').classList.toggle('active', qOn);
  fetch('/toggle/drone/' + (qOn ? 'on' : 'off')).catch(() => {});
  if (!qOn) resetProcOverlay('drone', 'PRESS Q TO ENABLE');
}
function setE(on) {
  eOn = on;
  document.getElementById('key-e').classList.toggle('active', eOn);
  fetch('/toggle/webcam/' + (eOn ? 'on' : 'off')).catch(() => {});
  if (!eOn && !autonomousOn) resetProcOverlay('webcam', 'PRESS E TO ENABLE');
}
function setR(on) {
  rOn = on;
  document.getElementById('key-r').classList.toggle('active', rOn);
}

window.addEventListener('keydown', (e) => {
  const k = e.key.toLowerCase();
  if (document.activeElement && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
  if (e.repeat) return;

  if (k === 'q') { e.preventDefault(); setQ(!qOn); return; }
  if (k === 'e') { e.preventDefault(); setE(!eOn); return; }
  if (k === 'r') { e.preventDefault(); setR(!rOn); return; }

  if (!(k in KEY_TO_DIR)) return;
  e.preventDefault();
  if (autonomousOn) setAutonomous(false);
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
  heldKeys.length = 0; updateKeyCaps(); refreshDriveLoop();
  if (qOn) setQ(false);
  if (eOn) setE(false);
  if (rOn) setR(false);
});
</script>
</body></html>"""


if __name__ == "__main__":
    if not os.path.exists(MODEL_PATH):
        log(f"ERROR: model not found at {MODEL_PATH}")
        sys.exit(1)

    session, input_name = build_session()
    threading.Thread(target=drone_capture_loop, args=(session, input_name), daemon=True).start()
    threading.Thread(target=webcam_capture_loop, args=(session, input_name), daemon=True).start()
    threading.Thread(target=rover_capture_loop, daemon=True).start()
    threading.Thread(target=gas_reading_loop, daemon=True).start()
    threading.Thread(target=autonomous_drive_loop, daemon=True).start()
    threading.Thread(target=pi_link_monitor_loop, daemon=True).start()
    threading.Thread(target=open_browser_when_ready, daemon=True).start()
    app.run(host="0.0.0.0", port=8091, threaded=True)
