# AI-implemented file by OpenAI Codex for GestureForge.
"""Send Interface 3 state at 25 Hz; optionally simulate deterministic UDP faults."""

import argparse
import json
import math
import socket
import time
import uuid

from server.protocol import UINT32_MAX


SAMPLE_PERIOD = 0.04
POSE_SECONDS = 0.4
SCENARIOS = ("normal", "loss", "duplicate", "reorder", "pause", "restart", "all")
PLAYBACK = (
    (0, 0, "NEUTRAL", "NONE"),
    (-0.65, 0.43, "LEFT", "LIGHT"),
    (-0.65, 0, "LEFT", "NONE"),
    (0, 0, "NEUTRAL", "NONE"),
    (0.72, 0.43, "RIGHT", "LIGHT"),
    (0.72, 0.87, "RIGHT", "STRONG"),
    (0.72, 0.43, "RIGHT", "LIGHT"),
    (0.72, 0, "RIGHT", "NONE"),
    (0, 0, "NEUTRAL", "NONE"),
    (0, 0, "NEUTRAL", "NONE"),
)


class DemoController:
    def __init__(self, now, *, calibrated=False):
        self.calibrated = calibrated
        self.restart(now)

    def restart(self, now):
        self.session_id = uuid.uuid4().hex
        self.started_at = now
        self.seq = 0
        self.light_count = 0
        self.strong_count = 0
        self.peak = "NONE"

    def sample(self, now):
        elapsed = max(0, now - self.started_at)
        pose = int(elapsed / POSE_SECONDS) % len(PLAYBACK) if self.calibrated else 0
        tilt, pressure, motion, squeeze = PLAYBACK[pose]
        if not self.calibrated:
            self.peak = "NONE"
        elif squeeze == "STRONG":
            self.peak = "STRONG"
        elif squeeze == "LIGHT" and self.peak == "NONE":
            self.peak = "LIGHT"
        elif squeeze == "NONE":
            if self.peak == "STRONG":
                self.strong_count = (self.strong_count + 1) & UINT32_MAX
            elif self.peak == "LIGHT":
                self.light_count = (self.light_count + 1) & UINT32_MAX
            self.peak = "NONE"

        packet = {
            "type": "state", "version": 1, "session_id": self.session_id,
            "seq": self.seq, "timestamp_ms": int(elapsed * 1000) & UINT32_MAX,
            "tilt": tilt, "pressure": pressure, "motion": motion, "squeeze": squeeze,
            "light_count": self.light_count, "strong_count": self.strong_count,
            "calibrated": self.calibrated,
        }
        self.seq = (self.seq + 1) & UINT32_MAX
        return packet


def fault_packets(data, tick, elapsed, scenario, delayed=None):
    """Alter delivery only: acquisition, sequence numbers, and counters keep running."""
    if scenario in ("pause", "all") and 0.6 <= elapsed < 1.2:
        return [], None
    if scenario in ("loss", "all") and tick % 5 == 0:
        return [], delayed
    if scenario in ("reorder", "all") and tick % 7 == 0:
        return [], data
    packets = [data]
    if scenario in ("duplicate", "all") and tick % 9 == 0:
        packets.append(data)
    if delayed is not None:
        packets.append(delayed)
    return packets, None


def run(
    host, port, *, bind_host="0.0.0.0", command_port=5006,
    calibrated=False, scenario="normal", duration=None,
):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:
        link.bind((bind_host, command_port))
        started = next_sample = time.monotonic()
        controller = DemoController(started, calibrated=calibrated)
        delayed = previous = None
        tick = sent = 0
        restarted = False
        print(
            f"Demo session {controller.session_id}: {link.getsockname()} -> {host}:{port}; "
            f"calibrated={calibrated}, scenario={scenario}", flush=True,
        )
        print("Calibration commands are not implemented in this fixture yet.", flush=True)
        while True:
            time.sleep(max(0, next_sample - time.monotonic()))
            now = time.monotonic()
            elapsed = now - started
            if duration is not None and elapsed >= duration:
                break
            restart = scenario in ("restart", "all") and not restarted and elapsed >= 4.0
            if restart:
                controller.restart(now)
                restarted = True
                delayed = None
                print(f"Restarted as session {controller.session_id}", flush=True)
            data = json.dumps(controller.sample(now), separators=(",", ":")).encode("utf-8")
            if restart:
                # Deliver a retired-session packet after the first new-session state.
                packets = [data] + ([previous] if previous is not None else [])
            else:
                packets, delayed = fault_packets(data, tick, elapsed, scenario, delayed)
            for packet in packets:
                link.sendto(packet, (host, port))
                sent += 1
            previous = data
            tick += 1
            next_sample += SAMPLE_PERIOD
            if next_sample <= now:
                next_sample = now + SAMPLE_PERIOD
        print(f"Generated {tick} states; sent {sent} datagrams in {elapsed:.2f}s.", flush=True)


def port_number(value):
    port = int(value)
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return port


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("duration must be finite and positive")
    return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=port_number, default=5005)
    parser.add_argument("--bind-host", default="0.0.0.0")
    parser.add_argument("--command-port", type=port_number, default=5006,
                        help="local controller port; 0 selects an ephemeral test port")
    parser.add_argument("--calibrated", action="store_true",
                        help="start ready for communication testing, without calibration")
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal")
    parser.add_argument("--duration", type=positive_seconds, help="stop after this many seconds")
    args = parser.parse_args()
    try:
        run(
            args.host, args.port, bind_host=args.bind_host, command_port=args.command_port,
            calibrated=args.calibrated, scenario=args.scenario, duration=args.duration,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
