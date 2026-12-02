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
LOG = logging.getLogger(__name__)
UDP_PORT = 5005
COMMAND_PORT = 5006
STALE_AFTER = 0.250
MAX_COUNTER_JUMP = 10
EVENT_BUFFER_SIZE = 128
WS_SEND_TIMEOUT = 2.0


class BrowserInbox:
    """One replaceable state snapshot plus a bounded FIFO of discrete messages."""

    def __init__(self, event_limit):
        self.state = None
        self.events = deque()
        self.event_limit = event_limit
        self.overflow = False
        self.wakeup = asyncio.Event()

    def put_state(self, message):
        self.state = message
        self.wakeup.set()

    def put_event(self, message):
        if self.overflow:
            return
        if len(self.events) >= self.event_limit:
            self.overflow = True
        else:
            self.events.append(message)
        self.wakeup.set()

    def discard_attacks(self):
        self.events = deque(message for message in self.events if message["type"] != "attack")

    async def get(self):
        while True:
            if self.overflow:
                raise BufferError("Discrete message buffer overflow")
            if self.state is not None:
                state, self.state = self.state, None
                return state
            if self.events:
                return self.events.popleft()
            self.wakeup.clear()
            await self.wakeup.wait()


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
            if not isinstance(command, dict):
                continue
            if (
                command.get("type") == "input_sync"
                and type(command.get("request_id")) is int
                and 0 < command["request_id"] <= UINT32_MAX
            ):
                # This FIFO barrier separates inactive-round history from new
                # input, even if a newer coalesced state overtakes older attacks.
                inbox.discard_attacks()
                inbox.put_event({
                    "type": "input_sync", "request_id": command["request_id"],
                    "controller": bridge.snapshot(),
                })
            elif command.get("type") == "calibrate":
                inbox.put_event({
                    "type": "calibration", "sent": False,
                    "reason": "CALIBRATION_NOT_IMPLEMENTED",
                })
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
