# AI-implemented file by OpenAI Codex for GestureForge.
"""Replay test telemetry and answer calibration commands without an Arduino."""

import argparse
import json
import select
import socket
import time


PHASES = ("NEUTRAL", "TILT_LEFT", "TILT_RIGHT", "LIGHT_SQUEEZE", "STRONG_SQUEEZE")
PLAYBACK = (
    (0, 0, "NEUTRAL", "NONE"),
    (-0.65, 0, "LEFT", "NONE"),
    (0, 0.43, "NEUTRAL", "LIGHT"),
    (0.72, 0, "RIGHT", "NONE"),
    (0, 0.87, "NEUTRAL", "STRONG"),
    (0, 0, "NEUTRAL", "NONE"),
)


def controller_sample(now, started, calibration_at):
    elapsed = now - started
    phase = "COMPLETE"
    if calibration_at is not None:
        step = int((now - calibration_at) / 2.2)
        if step < len(PHASES):
            phase = PHASES[step]
    calibrated = phase == "COMPLETE"
    tilt, pressure, motion, squeeze = PLAYBACK[int(elapsed) % len(PLAYBACK) if calibrated else 0]
    return {
        "timestamp": int(elapsed * 1000) & 0xFFFFFFFF,
        "tilt": tilt,
        "pressure": pressure,
        "motion": motion,
        "squeeze": squeeze,
        "calibrated": calibrated,
        "calibration_phase": phase,
    }


def run(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:
        link.connect((host, port))
        started = next_sample = time.monotonic()
        calibration_at = None
        print(f"Sending demo controller telemetry to {host}:{port}", flush=True)
        while True:
            wait = max(0.0, next_sample - time.monotonic())
            readable, _, _ = select.select([link], [], [], wait)
            if readable:
                if link.recv(1024) == b'{"command":"CALIBRATE"}':
                    calibration_at = time.monotonic()
                    print("Received CALIBRATE. Sending the five calibration phases.", flush=True)
            now = time.monotonic()
            if now >= next_sample:
                link.send(json.dumps(controller_sample(now, started, calibration_at)).encode())
                next_sample = now + 0.02


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4210)
    args = parser.parse_args()
    try:
        run(args.host, args.port)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
