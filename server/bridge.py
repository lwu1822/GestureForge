# AI-implemented file by OpenAI Codex for GestureForge.
import argparse
import asyncio
import contextlib
import json
import logging
import socket
import time
from collections import deque
from pathlib import Path

from aiohttp import WSMsgType, web

from server.protocol import UINT32_MAX, decode_packet


GAME = Path(__file__).resolve().parents[1] / "game"
MAX_DATAGRAM = 1024
TIMESTAMP_MASK = (1 << 32) - 1
MOTIONS = ("NEUTRAL", "LEFT", "RIGHT")
SQUEEZES = ("NONE", "LIGHT", "STRONG")
PHASES = ("NEUTRAL", "TILT_LEFT", "TILT_RIGHT", "LIGHT_SQUEEZE",
          "STRONG_SQUEEZE", "COMPLETE", "FAILED")
ERRORS = ("NONE", "INSUFFICIENT_SAMPLES", "UNSTABLE_HOLD",
          "INVALID_TILT_RANGE", "INVALID_PRESSURE_RANGE")


def in_range(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum


def decode_telemetry(data: bytes) -> dict | None:
    if len(data) > MAX_DATAGRAM:
        return None
    try:
        packet = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(packet, dict):
        return None
    timestamp = packet.get("timestamp")
    if type(timestamp) is not int or not 0 <= timestamp <= TIMESTAMP_MASK:
        return None
    if not in_range(packet.get("tilt"), -1, 1) or not in_range(packet.get("pressure"), 0, 1):
        return None
    if packet.get("motion") not in MOTIONS or packet.get("squeeze") not in SQUEEZES:
        return None
    if type(packet.get("calibrated")) is not bool:
        return None

    fields = ("timestamp", "tilt", "pressure", "motion", "squeeze", "calibrated")
    sample = {field: packet[field] for field in fields}
    for field, values in (("calibration_phase", PHASES), ("calibration_error", ERRORS)):
        if packet.get(field) in values:
            sample[field] = packet[field]
    # Optional extension; old firmware/simulator remains valid.
    if packet.get("feedback_output") in ("HAPTIC", "AUDIO"):
        sample["feedback_output"] = packet["feedback_output"]
        if packet.get("haptic_status") in ("OK", "OFF", "FAULT", "DISABLED"):
            sample["haptic_status"] = packet["haptic_status"]
        event_id = packet.get("feedback_event_id")
        if type(event_id) is int and 0 <= event_id <= TIMESTAMP_MASK:
            sample["feedback_event_id"] = event_id
            event_ms = packet.get("feedback_event_ms")
            if (packet.get("feedback_event") in ("MOVEMENT", "LIGHT", "STRONG", "COMBINED")
                    and type(event_ms) is int and 0 <= event_ms <= TIMESTAMP_MASK):
                sample["feedback_event"] = packet["feedback_event"]
                sample["feedback_event_ms"] = event_ms
    return sample


class ControllerBridge(asyncio.DatagramProtocol):
    def __init__(
        self, stale_after=STALE_AFTER, command_port=COMMAND_PORT, *,
        event_buffer_size=EVENT_BUFFER_SIZE, clock=time.monotonic,
    ):
        if stale_after <= 0 or event_buffer_size < 1:
            raise ValueError("Timeout and event buffer size must be positive")
        self.stale_after = stale_after
        self.command_port = command_port
        self.event_buffer_size = event_buffer_size
        self.clock = clock
        self.transport = None
        self.peer = None
        self.session_id = None
        self.retired_sessions = set()
        self.last_seq = None
        self.last_state_at = None
        self.baselines = None
        self.input_epoch = 0
        self.sample = None
        self.expiry = None
        self.subscribers = set()

    def connection_made(self, transport):
        self.transport = transport

    def connection_lost(self, _error):
        self.transport = None
        self.expire_sample()

    def datagram_received(self, data, address):
        now = self.clock()
        self.check_freshness(now)
        packet = decode_packet(data)
        if packet is None:
            LOG.debug("Discarded invalid UDP packet from %s (%d bytes)", address, len(data))
            return
        if packet["type"] == "state":
            self.accept_state(packet, address, now)
        elif (
            packet["session_id"] == self.session_id
            and self.peer is not None and address[0] == self.peer[0]
        ):
            # Responses are not state and cannot establish a session or freshness.
            self.publish_event({"type": "calibration_response", "message": packet})

    def accept_state(self, sample, address, now):
        session = sample["session_id"]
        if session in self.retired_sessions:
            return
        changed_session = session != self.session_id
        if not changed_session and self.last_seq is not None:
            delta = (sample["seq"] - self.last_seq) & UINT32_MAX
            if not 0 < delta < 1 << 31:
                return

        rebaseline = (
            changed_session or self.sample is None or self.baselines is None
            or not self.sample["calibrated"] or not sample["calibrated"]
        )
        counters = (sample["light_count"], sample["strong_count"])
        boundary = (
            changed_session or self.sample is None
            or self.sample["calibrated"] != sample["calibrated"]
        )
        attacks = []
        if not rebaseline:
            deltas = tuple((new - old) & UINT32_MAX for new, old in zip(counters, self.baselines))
            if any(delta > MAX_COUNTER_JUMP for delta in deltas):
                boundary = True
                LOG.warning("Resynchronizing implausible attack counters in session %s", session)
            else:
                for kind, baseline, delta in zip(("LIGHT", "STRONG"), self.baselines, deltas):
                    for increment in range(1, delta + 1):
                        attacks.append({
                            "type": "attack", "session_id": session, "seq": sample["seq"],
                            "attack": kind, "counter": (baseline + increment) & UINT32_MAX,
                        })

        if boundary:
            self.input_epoch += 1
        if changed_session:
            if self.session_id is not None:
                self.retired_sessions.add(self.session_id)
            self.session_id = session
        self.peer = address
        self.last_seq = sample["seq"]
        self.last_state_at = now
        self.baselines = counters
        self.sample = sample
        if self.expiry is not None:
            self.expiry.cancel()
        self.expiry = asyncio.get_running_loop().call_later(self.stale_after, self.on_expiry)
        self.publish()
        for attack in attacks:
            self.publish_event(attack | {"input_epoch": self.input_epoch})

    def check_freshness(self, now):
        if self.sample is not None and now - self.last_state_at >= self.stale_after:
            self.expire_sample()

    def on_expiry(self):
        self.expiry = None
        self.check_freshness(self.clock())
        if self.sample is not None:
            remaining = self.stale_after - (self.clock() - self.last_state_at)
            self.expiry = asyncio.get_running_loop().call_later(max(0, remaining), self.on_expiry)

    def expire_sample(self):
        if self.expiry is not None:
            self.expiry.cancel()
            self.expiry = None
        was_connected = self.sample is not None
        self.sample = None
        self.baselines = None
        # Keep session/sequence history so a duplicate cannot reconnect the board.
        if was_connected:
            self.input_epoch += 1
            self.publish()

    @property
    def command_address(self):
        self.check_freshness(self.clock())
        return (self.peer[0], self.command_port) if self.sample is not None else None

    def snapshot(self):
        self.check_freshness(self.clock())
        connected = self.sample is not None
        ready = connected and self.sample["calibrated"]
        return {
            "type": "controller", "connected": connected, "ready": ready,
            "status": "ready" if ready else "uncalibrated" if connected else "disconnected",
            "session_id": self.session_id, "sample": self.sample,
            "input_epoch": self.input_epoch,
        }

    def publish(self):
        update = self.snapshot()
        for inbox in self.subscribers:
            inbox.put_state(update)

    def publish_event(self, message):
        for inbox in self.subscribers:
            inbox.put_event(message)

    def subscribe(self):
        inbox = BrowserInbox(self.event_buffer_size)
        inbox.put_state(self.snapshot())
        self.subscribers.add(inbox)
        return inbox

    def request_feedback_output(self, mode):
        if mode not in ("HAPTIC", "AUDIO") or self.peer is None or self.transport is None:
            return False
        if not self.sample or self.sample.get("feedback_output") not in ("HAPTIC", "AUDIO"):
            return False
        if mode == "HAPTIC" and self.sample.get("haptic_status") != "OK":
            return False
        address = self.peer
        if self.command_port is not None:
            address = (address[0], self.command_port, *address[2:])
        self.transport.sendto(json.dumps({"command": "SET_FEEDBACK_OUTPUT", "mode": mode}).encode(), address)
        return True

    def request_calibration(self):
        if self.peer is None or self.transport is None:
            return False
        address = self.peer
        if self.command_port is not None:
            address = (address[0], self.command_port, *address[2:])
        self.transport.sendto(b'{"command":"CALIBRATE"}', address)
        return True


BRIDGE = web.AppKey("controller_bridge", ControllerBridge)
CLIENTS = web.AppKey("websocket_clients", set)


async def index(_request):
    return web.FileResponse(GAME / "index.html")


async def forward_updates(socket, inbox):
    try:
        while True:
            message = await inbox.get()
            await asyncio.wait_for(socket.send_json(message), timeout=WS_SEND_TIMEOUT)
    except (BufferError, TimeoutError):
        await socket.close(code=1013, message=b"Event buffer overflow or slow client; reconnect")
    except ConnectionError:
        await socket.close()


async def websocket(request):
    origin = request.headers.get("Origin")
    if origin is not None and origin != f"{request.scheme}://{request.host}":
        raise web.HTTPForbidden(text="Open the game from the bridge address.")
    socket = web.WebSocketResponse(heartbeat=10, max_msg_size=1024, compress=False)
    await socket.prepare(request)
    bridge = request.app[BRIDGE]
    clients = request.app[CLIENTS]
    clients.add(socket)
    inbox = bridge.subscribe()
    sender = asyncio.create_task(forward_updates(socket, inbox))
    try:
        async for message in socket:
            if message.type != WSMsgType.TEXT:
                continue
            try:
                command = json.loads(message.data)
            except (ValueError, RecursionError):
                continue
            if isinstance(command, dict) and command.get("type") == "calibrate":
                sent = bridge.request_calibration()
                await socket.send_json({"type": "calibration", "sent": sent})
            elif isinstance(command, dict) and command.get("type") == "feedback_output":
                sent = bridge.request_feedback_output(command.get("mode"))
                await socket.send_json({"type": "feedback_output", "sent": sent})
    finally:
        clients.discard(socket)
        bridge.subscribers.discard(inbox)
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sender
    return socket


async def close_clients(app):
    for socket in tuple(app[CLIENTS]):
        await socket.close(code=1001, message=b"Bridge stopped")


def create_app(
    udp_host="0.0.0.0", udp_port=UDP_PORT, *, command_port=COMMAND_PORT,
    stale_after=STALE_AFTER, event_buffer_size=EVENT_BUFFER_SIZE,
):
    bridge = ControllerBridge(stale_after, command_port, event_buffer_size=event_buffer_size)

    async def udp_endpoint(_app):
        # asyncio reads whole UDP datagrams into a buffer larger than the UDP
        # maximum, so protocol.py can reject >512 bytes instead of seeing truncation.
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: bridge, local_addr=(udp_host, udp_port), family=socket.AF_INET,
        )
        try:
            host, port = transport.get_extra_info("sockname")
            print(f"Controller UDP listening on {host}:{port}", flush=True)
            yield
        finally:
            bridge.expire_sample()
            transport.close()

    app = web.Application()
    app[BRIDGE] = bridge
    app[CLIENTS] = set()
    app.cleanup_ctx.append(udp_endpoint)
    app.on_shutdown.append(close_clients)
    app.router.add_get("/", index)
    app.router.add_get("/ws", websocket)
    app.router.add_static("/assets/", GAME / "assets")
    return app


def port_number(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def main():
    parser = argparse.ArgumentParser(description="Serve Pulse Range and bridge GestureForge UDP.")
    parser.add_argument("--http-host", default="127.0.0.1")
    parser.add_argument("--http-port", type=port_number, default=8080)
    parser.add_argument("--udp-host", default="0.0.0.0")
    parser.add_argument("--udp-port", type=port_number, default=UDP_PORT)
    parser.add_argument("--command-port", type=port_number, default=COMMAND_PORT,
                        help="Arduino UDP port for commands (default: 5006)")
    args = parser.parse_args()
    app = create_app(args.udp_host, args.udp_port, command_port=args.command_port)
    web.run_app(app, host=args.http_host, port=args.http_port)


if __name__ == "__main__":
    main()
