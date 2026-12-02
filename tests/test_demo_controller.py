import asyncio
import contextlib
import json
from pathlib import Path
import sys
import unittest

from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import BRIDGE, create_app
from server.demo_controller import DemoController, fault_packets
from server.protocol import decode_packet


ROOT = Path(__file__).resolve().parents[1]


class DemoTests(unittest.TestCase):
    def test_valid_25_hz_samples_have_all_required_fields_and_relative_timestamps(self):
        controller = DemoController(100, calibrated=True)
        for tick in range(100):
            packet = controller.sample(100 + tick * 0.04 + 0.000001)
            data = json.dumps(packet).encode()
            with self.subTest(tick=tick):
                self.assertEqual(decode_packet(data), packet)
                self.assertLessEqual(len(data), 512)
                self.assertEqual(packet["seq"], tick)
                self.assertEqual(packet["timestamp_ms"], tick * 40)
                self.assertEqual(packet["session_id"], controller.session_id)

    def test_light_squeeze_counts_once_on_release_not_while_held(self):
        controller = DemoController(0, calibrated=True)
        for now in (0, 0.45, 0.65):
            self.assertEqual(controller.sample(now)["light_count"], 0)
        for now in (0.85, 0.95, 1.1):
            packet = controller.sample(now)
            self.assertEqual(packet["light_count"], 1)
            self.assertEqual(packet["strong_count"], 0)

    def test_strong_ramp_and_downgrade_count_only_one_strong_release(self):
        controller = DemoController(0, calibrated=True)
        for now in (0, 1.65, 2.05, 2.45):
            packet = controller.sample(now)
            self.assertEqual((packet["light_count"], packet["strong_count"]), (0, 0))
        packet = controller.sample(2.85)
        self.assertEqual((packet["light_count"], packet["strong_count"]), (0, 1))
        self.assertEqual(controller.sample(3.25)["strong_count"], 1)

    def test_motion_and_squeeze_are_independent(self):
        packet = DemoController(0, calibrated=True).sample(2.1)
        self.assertEqual(packet["motion"], "RIGHT")
        self.assertEqual(packet["squeeze"], "STRONG")

    def test_default_uncalibrated_mode_keeps_counters_and_gestures_inactive(self):
        controller = DemoController(0)
        controller.light_count, controller.strong_count = 5, 9
        for tick in range(100):
            packet = controller.sample(tick * 0.04)
            self.assertFalse(packet["calibrated"])
            self.assertEqual((packet["motion"], packet["squeeze"]), ("NEUTRAL", "NONE"))
            self.assertEqual((packet["light_count"], packet["strong_count"]), (5, 9))

    def test_losing_calibration_during_a_hold_is_not_a_release_event(self):
        controller = DemoController(0, calibrated=True)
        controller.sample(2.1)
        controller.calibrated = False
        packet = controller.sample(2.2)
        self.assertEqual((packet["light_count"], packet["strong_count"]), (0, 0))
        controller.calibrated = True
        self.assertEqual(controller.sample(2.9)["strong_count"], 0)

    def test_restart_changes_session_and_resets_boot_state(self):
        controller = DemoController(0, calibrated=True)
        previous = controller.session_id
        controller.sample(0.45)
        controller.sample(0.85)
        controller.restart(50)
        packet = controller.sample(50)
        self.assertNotEqual(packet["session_id"], previous)
        self.assertEqual((packet["seq"], packet["timestamp_ms"]), (0, 0))
        self.assertEqual((packet["light_count"], packet["strong_count"]), (0, 0))

    def test_sequence_and_attack_counters_roll_over(self):
        controller = DemoController(0, calibrated=True)
        controller.seq = 2**32 - 1
        self.assertEqual(controller.sample(0)["seq"], 2**32 - 1)
        self.assertEqual(controller.sample(0.04)["seq"], 0)
        controller.strong_count = 2**32 - 1
        controller.sample(2.1)
        self.assertEqual(controller.sample(2.9)["strong_count"], 0)

    def test_loss_and_duplicate_scenarios_do_not_change_packet_contents(self):
        self.assertEqual(fault_packets(b"state", 5, 0.2, "loss"), ([], None))
        self.assertEqual(fault_packets(b"state", 6, 0.24, "loss"), ([b"state"], None))
        self.assertEqual(
            fault_packets(b"state", 9, 0.36, "duplicate"), ([b"state", b"state"], None),
        )

    def test_reorder_delivers_newer_packet_before_delayed_packet(self):
        packets, delayed = fault_packets(b"old", 7, 0.28, "reorder")
        self.assertEqual(packets, [])
        self.assertEqual(fault_packets(b"new", 8, 0.32, "reorder", delayed), ([b"new", b"old"], None))

    def test_pause_drops_transmission_while_sensor_simulation_keeps_counting(self):
        controller = DemoController(0, calibrated=True)
        packets = []
        for tick in range(31):
            now = tick * 0.04 + 0.000001
            data = json.dumps(controller.sample(now)).encode()
            batch, _ = fault_packets(data, tick, now, "pause")
            if 0.6 <= now < 1.2:
                self.assertEqual(batch, [])
            packets.extend(batch)
        self.assertEqual(json.loads(packets[-1])["light_count"], 1)


class DemoLoopbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_subprocess_simulator_udp_backend_websocket_fault_scenario(self):
        app = create_app("127.0.0.1", 0)
        async with TestClient(TestServer(app)) as client:
            async with client.ws_connect("/ws") as ws:
                messages = []

                async def collect():
                    async for message in ws:
                        if message.type == WSMsgType.TEXT:
                            messages.append(json.loads(message.data))

                reader = asyncio.create_task(collect())
                port = app[BRIDGE].transport.get_extra_info("sockname")[1]
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-u", "-m", "server.demo_controller",
                    "--host", "127.0.0.1", "--port", str(port),
                    "--bind-host", "127.0.0.1", "--command-port", "0",
                    "--calibrated", "--scenario", "all", "--duration", "5.2",
                    cwd=ROOT, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                try:
                    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=10)
                    self.assertEqual(process.returncode, 0, stderr.decode())
                    await asyncio.sleep(0.30)
                finally:
                    if process.returncode is None:
                        process.terminate()
                        await process.wait()
                    reader.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await reader

                states = [message for message in messages if message["type"] == "controller"]
                connected = [message["sample"] for message in states if message["connected"]]
                attacks = [message for message in messages if message["type"] == "attack"]
                sessions = list(dict.fromkeys(packet["session_id"] for packet in connected))
                self.assertEqual(len(sessions), 2)
                self.assertGreater(len(connected), 50)
                self.assertEqual(
                    [(event["session_id"], event["attack"], event["counter"]) for event in attacks],
                    [(sessions[0], "STRONG", 1), (sessions[1], "LIGHT", 1)],
                )
                for session in sessions:
                    sequences = [packet["seq"] for packet in connected if packet["session_id"] == session]
                    self.assertEqual(sequences, sorted(set(sequences)))
                second_session_index = next(
                    index for index, packet in enumerate(connected) if packet["session_id"] == sessions[1]
                )
                self.assertTrue(all(
                    packet["session_id"] == sessions[1] for packet in connected[second_session_index:]
                ))
                first_connected = next(index for index, message in enumerate(states) if message["connected"])
                second_connected = next(
                    index for index, message in enumerate(states)
                    if message["connected"] and message["session_id"] == sessions[1]
                )
                self.assertTrue(any(
                    not message["connected"] for message in states[first_connected:second_connected]
                ))
                self.assertFalse(states[-1]["connected"])
                self.assertIn(sessions[0], app[BRIDGE].retired_sessions)
                print(
                    f"\nLoopback PASS: {len(connected)} accepted snapshots, "
                    f"{len(attacks)} attacks, 2 sessions, pause/recovery and retired-session rejection."
                )
                print(stdout.decode().strip())
