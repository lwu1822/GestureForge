# AI-implemented file by OpenAI Codex for GestureForge.
import asyncio
import json
import socket
import time
import unittest

from aiohttp import WSMsgType, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import BRIDGE, ControllerBridge, create_app


PEER = ("127.0.0.1", 31000)


def wire(seq=0, **extra):
    payload = {
        "type": "state", "version": 1, "session_id": "boot-a", "seq": seq,
        "timestamp_ms": (seq * 40) & 0xFFFFFFFF, "tilt": 0, "pressure": 0,
        "motion": "NEUTRAL", "squeeze": "NONE", "calibrated": True,
        "light_count": 0, "strong_count": 0,
    }
    return json.dumps(payload | extra).encode()


def response(kind="ack", **extra):
    payload = {
        "type": kind, "version": 1, "session_id": "boot-a", "command_id": 2,
        "status": "OK" if kind == "ack" else "COMPLETE",
    }
    return json.dumps(payload | extra).encode()


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 100.0
        self.bridge = ControllerBridge(clock=lambda: self.now)
        self.addCleanup(self.bridge.expire_sample)
        self.inbox = self.bridge.subscribe()
        await self.inbox.get()

    def send(self, seq=0, **extra):
        self.bridge.datagram_received(wire(seq, **extra), PEER)

    async def updates(self):
        messages = []
        while self.inbox.state is not None or self.inbox.events:
            messages.append(await self.inbox.get())
        return messages

    async def attacks(self):
        return [message for message in await self.updates() if message["type"] == "attack"]

    async def test_valid_state_first_contact_baselines_and_endpoint(self):
        self.send(105, light_count=3, strong_count=1, motion="LEFT", tilt=-0.65)
        messages = await self.updates()
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["sample"], json.loads(wire(
            105, light_count=3, strong_count=1, motion="LEFT", tilt=-0.65,
        )))
        self.assertTrue(messages[0]["connected"])
        self.assertTrue(messages[0]["ready"])
        self.assertEqual(self.bridge.command_address, ("127.0.0.1", 5006))
        self.assertEqual(self.bridge.peer, PEER)

    async def test_normal_light_and_strong_attacks(self):
        self.send()
        self.send(1, light_count=1)
        self.send(2, light_count=1, strong_count=1)
        events = await self.attacks()
        self.assertEqual(
            [(event["attack"], event["counter"], event["seq"]) for event in events],
            [("LIGHT", 1, 1), ("STRONG", 1, 2)],
        )

    async def test_skipped_states_preserve_multiple_counter_increments(self):
        self.send(light_count=5, strong_count=3)
        self.send(8, light_count=8, strong_count=5)
        events = await self.attacks()
        self.assertEqual(
            [(event["attack"], event["counter"]) for event in events],
            [("LIGHT", 6), ("LIGHT", 7), ("LIGHT", 8), ("STRONG", 4), ("STRONG", 5)],
        )

    async def test_unchanged_counters_and_held_squeeze_never_fire(self):
        self.send()
        for seq, squeeze in enumerate(("LIGHT", "STRONG", "LIGHT", "NONE"), 1):
            self.send(seq, squeeze=squeeze)
        self.assertEqual(await self.attacks(), [])

    async def test_duplicate_old_and_half_range_sequences_are_rejected(self):
        self.send(10)
        for seq in (10, 9, (10 + 2**31) & 0xFFFFFFFF):
            self.now += 0.01
            self.send(seq, light_count=8)
        self.assertEqual(self.bridge.last_seq, 10)
        self.assertEqual(self.bridge.last_state_at, 100.0)
        self.assertEqual(self.bridge.baselines, (0, 0))
        self.assertEqual(await self.attacks(), [])

    async def test_sequence_rollover(self):
        self.send(2**32 - 1)
        self.send(0, light_count=1)
        self.send(2**32 - 1, light_count=8)
        self.assertEqual(self.bridge.last_seq, 0)
        self.assertEqual([event["counter"] for event in await self.attacks()], [1])

    async def test_counter_rollover(self):
        self.send(light_count=2**32 - 1, strong_count=2**32 - 2)
        self.send(1, light_count=0, strong_count=0)
        self.assertEqual(
            [(event["attack"], event["counter"]) for event in await self.attacks()],
            [("LIGHT", 0), ("STRONG", 2**32 - 1), ("STRONG", 0)],
        )

    async def test_ten_increments_allowed_but_larger_jump_rebaselines_both(self):
        self.send()
        self.send(1, light_count=10)
        self.assertEqual(len(await self.attacks()), 10)
        with self.assertLogs("server.bridge", level="WARNING"):
            self.send(2, light_count=21, strong_count=1)
        self.assertEqual(await self.attacks(), [])
        self.send(3, light_count=22, strong_count=2)
        self.assertEqual(len(await self.attacks()), 2)

    async def test_counter_reset_is_implausible_not_a_huge_attack_burst(self):
        self.send(light_count=100)
        with self.assertLogs("server.bridge", level="WARNING"):
            self.send(1)
        self.assertEqual(await self.attacks(), [])
        self.send(2, light_count=1)
        self.assertEqual(len(await self.attacks()), 1)

    async def test_session_restart_rebaselines_and_retires_old_session(self):
        self.send(100, light_count=5)
        self.send(0, session_id="boot-b", light_count=7)
        self.assertEqual(await self.attacks(), [])
        self.send(101, light_count=6)
        self.assertEqual(self.bridge.session_id, "boot-b")
        self.assertEqual(self.bridge.last_seq, 0)
        self.assertIn("boot-a", self.bridge.retired_sessions)
        self.send(1, session_id="boot-b", light_count=8)
        self.assertEqual(len(await self.attacks()), 1)
        self.send(0, session_id="boot-c")
        self.send(2, session_id="boot-b")
        self.send(102)
        self.assertEqual(self.bridge.session_id, "boot-c")

    async def test_new_session_learns_new_endpoint_only_from_valid_state(self):
        self.send()
        self.bridge.datagram_received(b"{}", ("127.0.0.2", 32000))
        self.assertEqual(self.bridge.peer, PEER)
        self.bridge.datagram_received(wire(session_id="boot-b"), ("127.0.0.2", 32000))
        self.assertEqual(self.bridge.peer, ("127.0.0.2", 32000))
        self.assertEqual(self.bridge.command_address, ("127.0.0.2", 5006))

    async def test_exact_timeout_neutralizes_output_and_preserves_sequence_history(self):
        self.send(7, motion="LEFT", tilt=-1)
        self.now += 0.249
        self.assertTrue(self.bridge.snapshot()["ready"])
        self.now = 100.250
        status = self.bridge.snapshot()
        self.assertFalse(status["connected"])
        self.assertFalse(status["ready"])
        self.assertEqual(status["status"], "disconnected")
        self.assertIsNone(status["sample"])
        self.assertIsNone(self.bridge.command_address)
        self.send(7)
        self.send(6)
        self.assertFalse(self.bridge.snapshot()["connected"])
        self.assertEqual(self.bridge.last_seq, 7)

    async def test_recovery_rebaselines_even_before_timer_callback_runs(self):
        self.send(light_count=2)
        self.now += 0.251
        self.send(1, light_count=6, strong_count=2)
        self.assertTrue(self.bridge.snapshot()["ready"])
        self.assertEqual(await self.attacks(), [])
        self.send(2, light_count=7, strong_count=2)
        self.assertEqual(len(await self.attacks()), 1)

    async def test_retired_session_cannot_reconnect_after_timeout(self):
        self.send()
        self.send(session_id="boot-b")
        self.now += 0.251
        self.send(1)
        self.assertFalse(self.bridge.snapshot()["connected"])
        self.send(1, session_id="boot-b", light_count=5)
        self.assertTrue(self.bridge.snapshot()["connected"])
        self.assertEqual(await self.attacks(), [])

    async def test_uncalibrated_state_and_transition_suppress_attacks(self):
        self.send()
        self.send(1, calibrated=False)
        self.send(2, calibrated=False, light_count=2)
        self.assertFalse(self.bridge.snapshot()["ready"])
        self.assertEqual(self.bridge.snapshot()["status"], "uncalibrated")
        self.send(3, light_count=3, strong_count=1)
        self.assertTrue(self.bridge.snapshot()["ready"])
        self.assertEqual(await self.attacks(), [])
        self.send(4, light_count=4, strong_count=1)
        self.assertEqual(len(await self.attacks()), 1)

    async def test_invalid_and_duplicate_traffic_cannot_refresh_freshness(self):
        self.send(10)
        for data in (b"{}", wire(11, version=2), b"x" * 513, wire(10), wire(9)):
            self.now += 0.04
            self.bridge.datagram_received(data, PEER)
            self.assertEqual(self.bridge.last_state_at, 100.0)
        self.now = 100.251
        self.bridge.datagram_received(b"{}", PEER)
        self.assertFalse(self.bridge.snapshot()["connected"])

    async def test_responses_route_separately_without_refreshing_or_enabling_gameplay(self):
        self.bridge.datagram_received(response(), PEER)
        self.assertIsNone(self.bridge.session_id)
        self.send(calibrated=False)
        await self.updates()
        self.now += 0.2
        self.bridge.datagram_received(response(), ("127.0.0.1", 5006))
        self.bridge.datagram_received(response("calibration_status"), ("127.0.0.1", 5006))
        messages = await self.updates()
        self.assertEqual([message["message"]["type"] for message in messages], [
            "ack", "calibration_status",
        ])
        self.assertTrue(all(message["type"] == "calibration_response" for message in messages))
        self.assertFalse(self.bridge.snapshot()["ready"])
        self.assertEqual(self.bridge.last_state_at, 100.0)
        self.now += 0.06
        self.bridge.datagram_received(response(), PEER)
        self.assertFalse(self.bridge.snapshot()["connected"])

    async def test_wrong_session_or_ip_responses_are_ignored(self):
        self.send()
        await self.updates()
        self.bridge.datagram_received(response(session_id="unknown"), PEER)
        self.bridge.datagram_received(response(), ("127.0.0.2", 5006))
        self.assertEqual(await self.updates(), [])

    async def test_state_coalescing_keeps_all_discrete_events(self):
        self.send()
        self.send(1, light_count=3, strong_count=2)
        self.send(2, light_count=4, strong_count=2)
        messages = await self.updates()
        states = [message for message in messages if message["type"] == "controller"]
        self.assertEqual(len(states), 1)
        self.assertEqual(states[0]["sample"]["seq"], 2)
        self.assertEqual(len([message for message in messages if message["type"] == "attack"]), 6)

    async def test_input_epochs_expose_readiness_transitions_hidden_by_coalescing(self):
        self.send()
        self.send(1, light_count=1)
        self.send(2, calibrated=False, light_count=1)
        epoch = self.bridge.input_epoch
        self.send(3, calibrated=False, light_count=1)
        self.assertEqual(self.bridge.input_epoch, epoch)
        self.send(4, light_count=1)
        messages = await self.updates()
        self.assertEqual(messages[0]["input_epoch"], 3)
        self.assertEqual(messages[1]["input_epoch"], 1)
        self.assertEqual(messages[1]["type"], "attack")

    async def test_timeout_counter_resync_and_session_change_advance_input_epoch(self):
        self.send()
        self.assertEqual(self.bridge.input_epoch, 1)
        with self.assertLogs("server.bridge", level="WARNING"):
            self.send(1, light_count=11)
        self.assertEqual(self.bridge.input_epoch, 2)
        self.now += 0.251
        self.assertFalse(self.bridge.snapshot()["ready"])
        self.assertEqual(self.bridge.input_epoch, 3)
        self.send(2, light_count=11)
        self.assertEqual(self.bridge.input_epoch, 4)
        self.send(session_id="boot-b")
        self.assertEqual(self.bridge.input_epoch, 5)

    async def test_new_subscriber_gets_no_historical_events(self):
        self.send()
        self.send(1, light_count=3)
        other = self.bridge.subscribe()
        self.assertEqual((await other.get())["sample"]["light_count"], 3)
        self.assertEqual(len(other.events), 0)
        self.send(2, light_count=4)
        self.assertEqual((await other.get())["type"], "controller")
        self.assertEqual((await other.get())["counter"], 4)
        self.assertEqual(len(await self.attacks()), 4)

    async def test_overflow_is_bounded_and_isolated_per_subscriber(self):
        self.bridge.event_buffer_size = 2
        slow = self.bridge.subscribe()
        self.send()
        for seq in range(1, 4):
            self.send(seq, light_count=seq)
            await self.updates()
        self.assertTrue(slow.overflow)
        self.assertEqual(len(slow.events), 2)
        self.assertFalse(self.inbox.overflow)
        with self.assertRaises(BufferError):
            await slow.get()

    async def test_transport_loss_disables_gameplay(self):
        self.send()
        self.bridge.connection_lost(None)
        self.assertFalse(self.bridge.snapshot()["ready"])
        self.assertIsNone(self.bridge.expiry)


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_app("127.0.0.1", 0)
        self.client = TestClient(TestServer(self.app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.board = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.board.close)
        self.board.bind(("127.0.0.1", 0))
        self.board.setblocking(False)
        self.destination = self.app[BRIDGE].transport.get_extra_info("sockname")
        self.ws = await self.client.ws_connect("/ws")
        self.assertFalse((await self.message())["connected"])

    async def message(self):
        return await self.ws.receive_json(timeout=2)

    async def test_udp_to_websocket_state_and_attack(self):
        self.board.sendto(wire(), self.destination)
        self.assertEqual((await self.message())["sample"]["seq"], 0)
        self.board.sendto(wire(1, light_count=1), self.destination)
        self.assertEqual((await self.message())["sample"]["seq"], 1)
        attack = await self.message()
        self.assertEqual(attack, {
            "type": "attack", "session_id": "boot-a", "seq": 1,
            "attack": "LIGHT", "counter": 1, "input_epoch": 1,
        })

    async def test_input_sync_barrier_discards_inactive_history_for_only_this_client(self):
        bridge = self.app[BRIDGE]
        other = bridge.subscribe()
        bridge.datagram_received(wire(), self.board.getsockname())
        bridge.datagram_received(wire(1, light_count=3), self.board.getsockname())
        await self.ws.send_json({"type": "input_sync", "request_id": 7})
        messages = []
        while True:
            message = await self.message()
            messages.append(message)
            if message["type"] == "input_sync":
                break
        barrier = messages[-1]
        self.assertEqual(barrier["request_id"], 7)
        self.assertEqual(barrier["controller"]["sample"]["light_count"], 3)
        self.assertEqual(len(other.events), 3)
        bridge.datagram_received(wire(2, light_count=4), self.board.getsockname())
        self.assertEqual((await self.message())["type"], "controller")
        self.assertEqual((await self.message())["counter"], 4)

    async def test_calibration_request_does_not_send_the_obsolete_wire_command(self):
        await self.ws.send_json({"type": "calibrate"})
        self.assertEqual(await self.message(), {
            "type": "calibration", "sent": False, "reason": "CALIBRATION_NOT_IMPLEMENTED",
        })
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(
                asyncio.get_running_loop().sock_recvfrom(self.board, 1024), timeout=0.02,
            )

    async def test_real_udp_oversize_is_not_truncated_into_a_valid_packet(self):
        self.board.sendto(wire(), self.destination)
        await self.message()
        self.board.sendto(wire(1) + b" " * 600, self.destination)
        self.board.sendto(response(), self.destination)
        self.assertEqual((await self.message())["type"], "calibration_response")
        self.assertEqual(self.app[BRIDGE].last_seq, 0)

    async def test_real_timeout_despite_invalid_duplicate_and_response_traffic(self):
        self.board.sendto(wire(), self.destination)
        await self.message()
        started = time.monotonic()

        async def noise():
            while time.monotonic() - started < 0.35:
                for data in (b"{}", wire(), wire(1, version=2), response(), response("calibration_status")):
                    self.board.sendto(data, self.destination)
                await asyncio.sleep(0.02)

        noisy = asyncio.create_task(noise())
        self.addAsyncCleanup(self.finish_task, noisy)
        while True:
            message = await self.message()
            if message["type"] == "controller" and not message["connected"]:
                break
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.24)
        self.assertLess(elapsed, 0.6)
        self.assertIsNone(message["sample"])
        await noisy

    async def finish_task(self, task):
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def test_websocket_coalesces_state_not_multiple_attacks(self):
        bridge = self.app[BRIDGE]
        for data in (wire(), wire(1, light_count=3, strong_count=2), wire(2, light_count=4, strong_count=2)):
            bridge.datagram_received(data, self.board.getsockname())
        messages = [await self.message() for _ in range(7)]
        self.assertEqual(messages[0]["sample"]["seq"], 2)
        self.assertEqual([message["counter"] for message in messages[1:]], [1, 2, 3, 1, 2, 4])

    async def test_new_websocket_gets_no_historical_attacks(self):
        bridge = self.app[BRIDGE]
        bridge.datagram_received(wire(), self.board.getsockname())
        bridge.datagram_received(wire(1, light_count=3), self.board.getsockname())
        for _ in range(4):
            await self.message()
        other = await self.client.ws_connect("/ws")
        self.addAsyncCleanup(other.close)
        self.assertEqual((await other.receive_json())["sample"]["light_count"], 3)
        with self.assertRaises(TimeoutError):
            await other.receive_json(timeout=0.02)

    async def test_websocket_overflow_closes_explicitly_with_1013(self):
        bridge = self.app[BRIDGE]
        bridge.datagram_received(wire(), self.board.getsockname())
        for seq in range(1, 15):
            bridge.datagram_received(wire(seq, light_count=seq * 10), self.board.getsockname())
        message = await self.ws.receive(timeout=2)
        self.assertEqual(message.type, WSMsgType.CLOSE)
        self.assertEqual(message.data, 1013)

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
