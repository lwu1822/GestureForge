# AI-implemented file by OpenAI Codex for GestureForge.
import asyncio
import json
import socket
import unittest

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import BRIDGE, create_app, decode_telemetry


def wire(timestamp=10240, **extra):
    payload = {
        "timestamp": timestamp, "tilt": -0.65, "pressure": 0.72,
        "motion": "LEFT", "squeeze": "STRONG", "calibrated": True,
    }
    return json.dumps(payload | extra).encode()


class TelemetryTests(unittest.TestCase):
    def test_examples_and_optional_calibration_fields(self):
        self.assertEqual(decode_telemetry(wire())["squeeze"], "STRONG")
        sample = decode_telemetry(wire(
            calibrated=False, calibration_phase="FAILED",
            calibration_error="UNSTABLE_HOLD", extra="ignored",
        ))
        self.assertEqual(sample["calibration_error"], "UNSTABLE_HOLD")
        self.assertNotIn("extra", sample)

    def test_malformed_input_is_rejected(self):
        invalid = [
            b"{}", b"[]", b"\xff", b"x" * 1025, wire(-1), wire(2**32),
            wire(True), wire(tilt=2), wire(pressure=True), wire(pressure=float("nan")),
            wire(calibrated=1), wire(motion=[]), wire(squeeze="BOGUS"),
        ]
        for datagram in invalid:
            with self.subTest(datagram=datagram[:40]):
                self.assertIsNone(decode_telemetry(datagram))


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_app("127.0.0.1", 0, stale_after=0.35)
        self.client = TestClient(TestServer(self.app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.board = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.board.close)
        self.board.bind(("127.0.0.1", 0))
        self.board.setblocking(False)
        self.destination = self.app[BRIDGE].transport.get_extra_info("sockname")
        self.ws = await self.client.ws_connect("/ws")

    async def message(self):
        return await self.ws.receive_json(timeout=2)

    async def test_controller_round_trip_rollover_and_disconnect(self):
        self.assertFalse((await self.message())["connected"])
        await self.ws.send_json({"type": "calibrate"})
        self.assertFalse((await self.message())["sent"])
        self.board.sendto(wire(2**32 - 1), self.destination)
        self.assertEqual((await self.message())["sample"]["timestamp"], 2**32 - 1)
        self.board.sendto(wire(0), self.destination)
        self.assertEqual((await self.message())["sample"]["timestamp"], 0)
        self.board.sendto(wire(0), self.destination)
        self.board.sendto(wire(2**32 - 1), self.destination)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            other.sendto(wire(20), self.destination)
        await self.ws.send_json({"type": "calibrate"})
        self.assertTrue((await self.message())["sent"])
        data, _ = await asyncio.wait_for(
            asyncio.get_running_loop().sock_recvfrom(self.board, 1024), timeout=1
        )
        self.assertEqual(json.loads(data), {"command": "CALIBRATE"})
        self.board.sendto(wire(20, calibrated=False, calibration_phase="NEUTRAL"), self.destination)
        self.assertEqual((await self.message())["sample"]["calibration_phase"], "NEUTRAL")
        self.assertFalse((await self.message())["connected"])
        self.board.sendto(wire(5), self.destination)
        self.assertEqual((await self.message())["sample"]["timestamp"], 5)

    async def test_index_and_websocket_origin(self):
        response = await self.client.get("/")
        self.assertEqual(response.status, 200)
        self.assertIn("Pulse Range", await response.text())
        response = await self.client.get("/assets/arena.mjs")
        self.assertEqual(response.status, 200)
        await response.read()
        with self.assertRaises(WSServerHandshakeError) as error:
            await self.client.ws_connect("/ws", origin="https://example.invalid")
        self.assertEqual(error.exception.status, 403)
