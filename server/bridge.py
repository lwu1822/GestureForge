# AI-implemented file by OpenAI Codex for GestureForge.
import argparse
import asyncio
import contextlib
import json
from pathlib import Path

from aiohttp import WSMsgType, web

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
    def __init__(self, stale_after: float, command_port: int | None):
        self.stale_after = stale_after
        self.command_port = command_port
        self.transport = None
        self.peer = None
        self.sample = None
        self.expiry = None
        self.subscribers = set()

    def connection_made(self, transport):
        self.transport = transport

    def connection_lost(self, _error):
        self.transport = None
        self.expire_sample()

    def datagram_received(self, data, address):
        if self.peer is not None and address != self.peer:
            return
        sample = decode_telemetry(data)
        if sample is None:
            return
        if self.sample is not None:
            delta = (sample["timestamp"] - self.sample["timestamp"]) & TIMESTAMP_MASK
            if not 0 < delta < 1 << 31:
                return
        self.peer = address
        self.sample = sample
        if self.expiry is not None:
            self.expiry.cancel()
        self.expiry = asyncio.get_running_loop().call_later(self.stale_after, self.expire_sample)
        self.publish()

    def expire_sample(self):
        if self.expiry is not None:
            self.expiry.cancel()
            self.expiry = None
        self.peer = None
        self.sample = None
        self.publish()

    def snapshot(self):
        return {"type": "controller", "connected": self.sample is not None, "sample": self.sample}

    def publish(self):
        update = self.snapshot()
        for inbox in self.subscribers:
            # A stalled browser can catch up with the newest state.
            if inbox.full():
                inbox.get_nowait()
            inbox.put_nowait(update)

    def subscribe(self):
        inbox = asyncio.Queue(maxsize=1)
        inbox.put_nowait(self.snapshot())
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
            await socket.send_json(await inbox.get())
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


def create_app(udp_host="0.0.0.0", udp_port=4210, *, command_port=None, stale_after=1.0):
    bridge = ControllerBridge(stale_after, command_port)

    async def udp_endpoint(_app):
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: bridge, local_addr=(udp_host, udp_port)
        )
        try:
            host, port = transport.get_extra_info("sockname")
            print(f"Controller UDP listening on {host}:{port}", flush=True)
            yield
        finally:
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
    parser.add_argument("--udp-port", type=port_number, default=4210)
    parser.add_argument("--command-port", type=port_number, help="Arduino UDP port for commands")
    args = parser.parse_args()
    app = create_app(args.udp_host, args.udp_port, command_port=args.command_port)
    web.run_app(app, host=args.http_host, port=args.http_port)


if __name__ == "__main__":
    main()
