import json
import unittest

from server.protocol import decode_packet, encode_command, validate_command


# Literal examples from pages 2, 4, and 5 of Joyce's nine-page protocol.
STATE = {
    "type": "state", "version": 1, "session_id": "a42f912b", "seq": 105,
    "timestamp_ms": 4200, "tilt": -0.65, "pressure": 0.72,
    "motion": "LEFT", "squeeze": "STRONG", "light_count": 3, "strong_count": 1,
    "calibrated": True,
}
ACK = {
    "type": "ack", "version": 1, "session_id": "a42f912b",
    "command_id": 2, "status": "OK",
}
COMPLETE = {
    "type": "calibration_status", "version": 1, "session_id": "a42f912b",
    "command_id": 2, "phase": "NEUTRAL", "status": "COMPLETE",
}
ERROR = {
    "type": "calibration_status", "version": 1, "session_id": "a42f912b",
    "command_id": 7, "status": "ERROR", "reason": "INSUFFICIENT_SEPARATION",
}
START = {
    "type": "command", "version": 1, "session_id": "a42f912b",
    "command_id": 1, "command": "START_CALIBRATION",
}
CAPTURE = {
    "type": "command", "version": 1, "session_id": "a42f912b",
    "command_id": 2, "command": "CAPTURE", "phase": "NEUTRAL",
}
FINISH = {
    "type": "command", "version": 1, "session_id": "a42f912b",
    "command_id": 7, "command": "FINISH_CALIBRATION",
}


def wire(packet):
    return json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class PacketTests(unittest.TestCase):
    def test_pdf_examples_preserve_all_defined_fields_and_message_types(self):
        for packet in (STATE, ACK, COMPLETE, ERROR):
            with self.subTest(kind=packet["type"], status=packet.get("status")):
                self.assertEqual(decode_packet(wire(packet)), packet)

    def test_every_required_field_is_required(self):
        for example in (STATE, ACK, COMPLETE, ERROR):
            for field in example.keys() - {"phase", "reason"}:
                packet = {key: value for key, value in example.items() if key != field}
                with self.subTest(kind=example["type"], field=field):
                    self.assertIsNone(decode_packet(wire(packet)))

    def test_version_is_exactly_integer_one(self):
        for packet in (STATE, ACK, COMPLETE, ERROR):
            for version in (0, 2, -1, True, False, 1.0, "1", None, [], {}):
                with self.subTest(kind=packet["type"], version=version):
                    self.assertIsNone(decode_packet(wire(packet | {"version": version})))

    def test_session_id_is_one_to_32_ascii_characters_not_just_hex(self):
        for packet in (STATE, ACK, COMPLETE, ERROR):
            for session in ("x", "x" * 32, "controller-1_demo"):
                with self.subTest(kind=packet["type"], session=session):
                    self.assertEqual(
                        decode_packet(wire(packet | {"session_id": session}))["session_id"], session,
                    )
            for session in ("", "x" * 33, "\u00e9", 123, True, None, [], {}):
                with self.subTest(kind=packet["type"], session=session):
                    self.assertIsNone(decode_packet(wire(packet | {"session_id": session})))

    def test_state_uint32_boundaries(self):
        for field in ("seq", "timestamp_ms", "light_count", "strong_count"):
            for value in (0, 2**32 - 1):
                with self.subTest(field=field, value=value):
                    self.assertEqual(decode_packet(wire(STATE | {field: value}))[field], value)

    def test_invalid_state_uint32_values(self):
        for field in ("seq", "timestamp_ms", "light_count", "strong_count"):
            for value in (-1, 2**32, 1.0, 0.5, True, False, "1", None, [], {}):
                with self.subTest(field=field, value=value):
                    self.assertIsNone(decode_packet(wire(STATE | {field: value})))

    def test_response_command_ids_are_positive_uint32(self):
        for packet in (ACK, COMPLETE, ERROR):
            for value in (1, 2**32 - 1):
                with self.subTest(kind=packet["type"], value=value):
                    self.assertEqual(
                        decode_packet(wire(packet | {"command_id": value}))["command_id"], value,
                    )
            for value in (0, -1, 2**32, 1.0, True, "1", None, [], {}):
                with self.subTest(kind=packet["type"], value=value):
                    self.assertIsNone(decode_packet(wire(packet | {"command_id": value})))

    def test_numeric_range_boundaries(self):
        for field, values in (("tilt", (-1, 0, 1)), ("pressure", (0, 1))):
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertEqual(decode_packet(wire(STATE | {field: value}))[field], value)

    def test_invalid_numeric_ranges_and_types(self):
        for field, outside in (("tilt", (-1.001, 1.001)), ("pressure", (-0.001, 1.001))):
            for value in (*outside, True, False, "0.5", None, [], {}):
                with self.subTest(field=field, value=value):
                    self.assertIsNone(decode_packet(wire(STATE | {field: value})))

    def test_nonfinite_numbers_and_exponent_overflow_are_rejected(self):
        for example in (STATE, ACK, COMPLETE, ERROR):
            for token in ("NaN", "Infinity", "-Infinity", "1e400", "-1e400"):
                # Non-finite numbers are invalid even inside ignored extra data.
                data = wire(example)[:-1] + b',"extra":[' + token.encode() + b"]}"
                with self.subTest(kind=example["type"], token=token):
                    self.assertIsNone(decode_packet(data))
        for field in ("tilt", "pressure", "seq", "timestamp_ms", "light_count", "strong_count"):
            for value in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(field=field, value=value):
                    self.assertIsNone(decode_packet(wire(STATE | {field: value})))

    def test_motion_and_squeeze_are_case_sensitive_enums(self):
        for field, valid, invalid in (
            ("motion", ("LEFT", "NEUTRAL", "RIGHT"), ("left", "neutral", "UP", "", None, [], {}, 1)),
            ("squeeze", ("NONE", "LIGHT", "STRONG"), ("none", "light", "HARD", "", None, [], {}, True)),
        ):
            for value in valid:
                with self.subTest(field=field, value=value):
                    self.assertEqual(decode_packet(wire(STATE | {field: value}))[field], value)
            for value in invalid:
                with self.subTest(field=field, value=value):
                    self.assertIsNone(decode_packet(wire(STATE | {field: value})))

    def test_calibrated_requires_a_json_boolean(self):
        for value in (0, 1, "true", "false", None, [], {}):
            with self.subTest(value=value):
                self.assertIsNone(decode_packet(wire(STATE | {"calibrated": value})))
        packet = STATE | {"calibrated": False, "motion": "NEUTRAL", "squeeze": "NONE"}
        self.assertEqual(decode_packet(wire(packet)), packet)

    def test_uncalibrated_state_cannot_advertise_active_gestures(self):
        neutral = STATE | {"calibrated": False, "motion": "NEUTRAL", "squeeze": "NONE"}
        for change in ({"motion": "LEFT"}, {"motion": "RIGHT"}, {"squeeze": "LIGHT"}, {"squeeze": "STRONG"}):
            with self.subTest(change=change):
                self.assertIsNone(decode_packet(wire(neutral | change)))

    def test_unknown_v1_fields_are_ignored(self):
        for packet in (STATE, ACK, COMPLETE, ERROR):
            with self.subTest(kind=packet["type"]):
                extended = packet | {"future": {"text": "\u00e9", "value": 0.5}}
                self.assertEqual(decode_packet(wire(extended)), packet)

    def test_field_names_must_be_ascii(self):
        for packet in (STATE, ACK, COMPLETE, ERROR):
            with self.subTest(kind=packet["type"]):
                self.assertIsNone(decode_packet(wire(packet | {"\u00e9": "extra"})))

    def test_exact_512_byte_limit_for_all_incoming_types(self):
        for packet in (STATE, ACK, COMPLETE, ERROR):
            data = wire(packet)
            at_limit = data + b" " * (512 - len(data))
            with self.subTest(kind=packet["type"]):
                self.assertEqual(len(at_limit), 512)
                self.assertEqual(decode_packet(at_limit), packet)
                self.assertIsNone(decode_packet(at_limit + b" "))

    def test_size_limit_is_bytes_not_unicode_characters(self):
        data = wire(STATE | {"extra": "\u00e9" * 160})
        self.assertLess(len(data.decode("utf-8")), 512)
        self.assertGreater(len(data), 512)
        self.assertIsNone(decode_packet(data))

    def test_malformed_json_invalid_utf8_and_nonobjects(self):
        invalid = (
            b"", b"{", b"[]", b"null", b"true", b"42", b'"text"', b'{"type":}',
            b'{"type":"state",}', b"{}{}", b"// comment\n{}", b"\xff",
            wire(STATE).replace(b"a42f912b", b"\xff"),
        )
        for data in invalid:
            with self.subTest(data=data[:40]):
                self.assertIsNone(decode_packet(data))

    def test_missing_unsupported_or_invalid_message_type(self):
        for kind in ("STATE", "telemetry", "command", "", None, [], {}, 1, True):
            with self.subTest(kind=kind):
                self.assertIsNone(decode_packet(wire(STATE | {"type": kind})))
        self.assertIsNone(decode_packet(wire(START)))

    def test_busy_ack_and_unenumerated_rejection_text_are_preserved(self):
        # Page 5 does not specify an exhaustive negative-ACK status vocabulary.
        for status in ("OK", "BUSY", "TEAM_DEFINED_REJECTION"):
            with self.subTest(status=status):
                self.assertEqual(decode_packet(wire(ACK | {"status": status}))["status"], status)
        for status in ("", None, True, 1, [], {}):
            with self.subTest(status=status):
                self.assertIsNone(decode_packet(wire(ACK | {"status": status})))

    def test_terminal_status_is_complete_or_error(self):
        for status in ("OK", "BUSY", "complete", "FAILED", "", None, True, 1, [], {}):
            with self.subTest(status=status):
                self.assertIsNone(decode_packet(wire(COMPLETE | {"status": status})))

    def test_terminal_phase_is_optional_but_validated_when_present(self):
        without_phase = {key: value for key, value in COMPLETE.items() if key != "phase"}
        self.assertEqual(decode_packet(wire(without_phase)), without_phase)
        for phase in ("NEUTRAL", "LEFT", "RIGHT", "LIGHT", "STRONG"):
            with self.subTest(phase=phase):
                self.assertEqual(decode_packet(wire(COMPLETE | {"phase": phase}))["phase"], phase)
        for phase in ("TILT_LEFT", "LIGHT_SQUEEZE", "COMPLETE", "left", None, 1, [], {}):
            with self.subTest(phase=phase):
                self.assertIsNone(decode_packet(wire(COMPLETE | {"phase": phase})))

    def test_reason_is_optional_free_text_not_an_invented_enum(self):
        without_reason = {key: value for key, value in ERROR.items() if key != "reason"}
        self.assertEqual(decode_packet(wire(without_reason)), without_reason)
        packet = ERROR | {"reason": "Sensor unavailable: \u00e9chec"}
        self.assertEqual(decode_packet(wire(packet)), packet)
        for reason in (None, True, 1, [], {}):
            with self.subTest(reason=reason):
                self.assertIsNone(decode_packet(wire(ERROR | {"reason": reason})))


class CommandTests(unittest.TestCase):
    def test_pdf_command_examples(self):
        for packet in (START, CAPTURE, FINISH):
            with self.subTest(command=packet["command"]):
                self.assertTrue(validate_command(packet))
                data = encode_command(packet)
                self.assertLessEqual(len(data), 512)
                self.assertEqual(json.loads(data.decode("utf-8")), packet)

    def test_missing_required_command_fields(self):
        for example in (START, CAPTURE, FINISH):
            for field in example:
                packet = {key: value for key, value in example.items() if key != field}
                with self.subTest(command=example["command"], field=field):
                    self.assertFalse(validate_command(packet))
                    self.assertIsNone(encode_command(packet))

    def test_invalid_command_headers_names_and_ids(self):
        invalid_fields = {
            "type": ("COMMAND", "state", None, []),
            "version": (0, 2, True, 1.0, "1"),
            "session_id": ("", "x" * 33, "\u00e9", 1, None),
            "command_id": (0, -1, 2**32, True, 1.0, "1", None),
            "command": ("CALIBRATE", "capture", "", None, [], {}),
        }
        for field, values in invalid_fields.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    packet = START | {field: value}
                    self.assertFalse(validate_command(packet))
                    self.assertIsNone(encode_command(packet))
        for packet in (None, [], "command"):
            with self.subTest(packet=packet):
                self.assertFalse(validate_command(packet))
                self.assertIsNone(encode_command(packet))

    def test_command_id_uint32_boundaries(self):
        for command_id in (1, 2**32 - 1):
            with self.subTest(command_id=command_id):
                self.assertTrue(validate_command(START | {"command_id": command_id}))

    def test_capture_uses_exact_wire_phases(self):
        for phase in ("NEUTRAL", "LEFT", "RIGHT", "LIGHT", "STRONG"):
            with self.subTest(phase=phase):
                self.assertTrue(validate_command(CAPTURE | {"phase": phase}))
        for phase in ("TILT_LEFT", "LIGHT_SQUEEZE", "COMPLETE", "left", None, True, [], {}):
            with self.subTest(phase=phase):
                self.assertFalse(validate_command(CAPTURE | {"phase": phase}))
        self.assertTrue(validate_command(START | {"phase": "NEUTRAL"}))

    def test_extra_command_fields_and_ascii_names(self):
        packet = START | {"future": "allowed"}
        self.assertTrue(validate_command(packet))
        self.assertEqual(json.loads(encode_command(packet)), packet)
        for key in ("\u00e9", 1, None):
            with self.subTest(key=key):
                self.assertFalse(validate_command(START | {key: "invalid name"}))
                self.assertIsNone(encode_command(START | {key: "invalid name"}))

    def test_command_encoding_enforces_exact_byte_limit(self):
        packet = START | {"padding": ""}
        padding_size = 512 - len(encode_command(packet))
        at_limit = packet | {"padding": "x" * padding_size}
        self.assertEqual(len(encode_command(at_limit)), 512)
        self.assertIsNone(encode_command(packet | {"padding": "x" * (padding_size + 1)}))
        multibyte = packet | {"padding": "\u00e9" * padding_size}
        self.assertIsNone(encode_command(multibyte))

    def test_command_encoding_rejects_nonfinite_and_non_json_extra_values(self):
        for value in (float("nan"), float("inf"), -float("inf"), object(), "\ud800"):
            with self.subTest(value=repr(value)):
                self.assertIsNone(encode_command(START | {"extra": value}))
