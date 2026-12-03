# GestureForge

**An adaptive tactile gaming controller** · Fall 2026

GestureForge combines grip pressure and motion to let players control a game through their own natural gestures. Instead of requiring every player to use the same force and tilt thresholds, the controller calibrates to each individual's comfortable range. The project integrates embedded sensing and personalized recognition with **Pulse Range**, a browser-based target game, plus visual, haptic, and optional audio feedback.

**Team:** Jiarui (Joyce) Liao · Lily Wu · David Sun

## Physical prototype

![GestureForge breadboard prototype with an Arduino Nano 33 IoT, force-sensitive resistor, RGB LED, haptic driver and coin vibration motor](docs/images/hardware-setup.jpg)

*Actual breadboard prototype, December 2026. Left: haptic driver and coin motor, plus the illuminated RGB LED; center: USB-powered Nano 33 IoT; right: FSR and voltage-divider circuit. The onboard IMU measures motion. The photograph documents physical assembly, not proof of electrical safety or successful end-to-end gameplay.*

## What you can do

| Gesture | Pulse Range action | Intended feedback |
| --- | --- | --- |
| Tilt left / right | Move horizontally | Brief movement cue |
| Return to neutral | Stop moving | Ready indicator |
| Light squeeze | Single pulse | Short click / high tone |
| Strong squeeze | Three-way pulse; can break shields | Buzz / longer low tone |
| Tilt and strong squeeze | Move and attack together | Combined cue (audio double tone) |
| Calibration | Personalize grip and tilt ranges | Flashing yellow LED |

Pulse Range is a 45-second target game. Teal targets award 100 points; amber targets have a shield and award 200 points. A distinct directional dodge-attack is not implemented. The simulator attacks on release using peak squeeze strength; the physical firmware also tracks completed squeezes for feedback, but integration of those events into gameplay requires the compatible backend contract described below.

## Architecture

```mermaid
flowchart LR
    FSR[Force-sensitive resistor] --> ACQ[Arduino sensor acquisition]
    IMU[Onboard IMU] --> ACQ
    ACQ --> REC[Filtering and personalized recognition]
    REC --> CTRL[Controller and release gate]
    CTRL --> LED[RGB status LED]
    CTRL --> HAP[DRV2605L / coin motor]
    CTRL --> UDP[Wi-Fi / UDP]
    UDP <--> BR[Python aiohttp bridge]
    BR <-->|WebSocket| UI[Pulse Range browser game]
    UI --> AUDIO[Web Audio / computer speakers]
```

The Nano samples accelerometer, gyroscope and pressure data at a nominal 50 Hz (20 ms interval), recognizes motion and squeeze independently, and schedules local feedback without waiting for a game hit. The bridge is intended to deliver controller state to the browser and relay calibration and feedback-mode requests. Audio is rendered by the browser, not by an Arduino speaker.

## Hardware and wiring

| Component | Connection / role |
| --- | --- |
| Arduino Nano 33 IoT | USB power and data; 3.3 V logic; onboard LSM6DS3 IMU and Wi-Fi |
| Force-sensitive resistor (FSR) | 3.3 V → FSR → A0 junction → fixed resistor → GND |
| Fixed resistor | 10 kΩ is a starting value; verify against actual sensor range |
| Common-cathode RGB LED | Red D5, green D9, blue D10; individual current-limiting resistors; common cathode to GND |
| DRV2605L haptic driver | I²C SDA/A4, SCL/A5; address `0x5A`; shared ground; compatible supply and pull-ups |
| Coin ERM vibration motor | Driver motor outputs; never connect directly to a GPIO |
| Breadboards, jumper wires, USB data cable | Physical assembly and computer connection |

The pin assignments above are from [`config.h`](firmware/GestureForge/config.h), the firmware's I²C implementation, and the planned FSR divider; the exact resistor values, driver supply wiring and motor ratings cannot be established from the photograph alone.

```text
3.3 V ── FSR ──┬── A0
               │
              Rfixed
               │
              GND
```

**Safety:** Disconnect USB before rewiring. Never apply 5 V to Nano GPIO/ADC pins. Verify the exact driver breakout, motor voltage/current, supply capacity and I²C logic levels before powering haptics. Set `motorEnabled = false` in `config.h` and disconnect the motor for an unverified setup; audio and LED feedback are the alternatives. The checked-in configuration enables both external LED and motor, and uses provisional ERM library B and clamp value 115 (~2.48 V full-scale average); these are not a substitute for checking motor specifications. Do not treat this photo as a verified pin-by-pin schematic.

### Status and feedback

| State | RGB LED |
| --- | --- |
| Network offline | Red |
| Waiting / unarmed | Yellow |
| Calibrating | Flashing yellow |
| Ready | Green |
| Sensor/calibration fault | Red double flash |

The haptic driver uses finite ROM effects (movement tick, light click, strong/combined buzz), checks configuration and faults, and switches the selected output to audio if initialization or playback fails. In the browser's **Feedback output** panel, click **Audio** to unlock Web Audio and select speaker output. Click **Haptic** only when the driver status is `OK`. The browser uses firmware-generated event IDs and timestamps to avoid replaying stale or duplicate cues. Audio requires an active compatible controller connection and browser sound permission; it is not a standalone hardware speaker or an offline replacement for Wi-Fi.

## Run the project

### 1. Play without hardware

Clone the repository (currently the default branch is `codex/interface-2`):

```sh
git clone https://github.com/lwu1822/GestureForge.git
cd GestureForge
python3 -m http.server 8080 --bind 127.0.0.1 --directory game
```

On Windows, `py -m http.server 8080 --bind 127.0.0.1 --directory game` is an alternative. Open <http://127.0.0.1:8080>, select **Simulator**, and click **Start round**.

| Keyboard | Action |
| --- | --- |
| A / left arrow | Move left |
| D / right arrow | Move right |
| Space (press and release) | Light pulse |
| Shift (press and release) | Strong pulse |

Touch controls are also available. **Try calibration** in Simulator mode is timed practice, not physical calibration. Stop the static server before starting the bridge on the same HTTP port.

### 2. Prepare the Arduino firmware

Install the Arduino IDE or CLI, Arduino SAMD board support, and libraries `Arduino_LSM6DS3`, `WiFiNINA`, and `ArduinoJson` (v7 API). Select **Arduino Nano 33 IoT** and the USB serial port. Open [`firmware/GestureForge/GestureForge.ino`](firmware/GestureForge/GestureForge.ino).

Copy `firmware/GestureForge/secrets.example.h` to `firmware/GestureForge/secrets.h` in the same directory. Set the 2.4 GHz Wi-Fi SSID, password, and computer's reachable LAN IPv4 address (not the router or `127.0.0.1`). The firmware requires the macros and a nonempty SSID. Example with placeholders only:

```cpp
#define GF_WIFI_SSID "YOUR_2_4_GHZ_SSID"
#define GF_WIFI_PASSWORD "YOUR_PASSWORD"
#define GF_SERVER_IP 192, 168, 1, 100
```

Use a trusted network that allows device-to-device communication. `secrets.h` is ignored by Git; never commit credentials. Check feedback configuration and wiring before uploading.

```sh
arduino-cli compile --fqbn arduino:samd:nano_33_iot firmware/GestureForge
arduino-cli board list
arduino-cli upload -p <SERIAL_PORT> --fqbn arduino:samd:nano_33_iot firmware/GestureForge
```

Replace `<SERIAL_PORT>` with the actual port (e.g., `COM5` or `/dev/cu.usbmodem...`). Open Serial Monitor at **115200 baud** and look for IMU, ADC/FSR, Wi-Fi, sample and sent-packet diagnostics. At rest and during squeezes, verify pressure changes monotonically without rail saturation; do not assume the LED alone confirms successful calibration or Wi-Fi delivery.

### 3. Start the Python bridge

Python 3.11+ is recommended. From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r server/requirements.txt
python -m server.bridge --udp-port 4210 --command-port 5006
```

Windows PowerShell activation: `py -m venv .venv` then `.venv\Scripts\Activate.ps1`. If using WSL, ensure the board can actually reach the UDP socket on the host; loopback alone does not establish LAN connectivity. Permit inbound UDP 4210 on the private network firewall; do not expose the bridge to the internet.

**Integration prerequisite:** The reviewed commit has a protocol mismatch and apparent missing bridge constants (see Current integration status). The command above is the intended hardware configuration, not a verified working startup command on this revision. Use the team's known-good compatible revision or reconcile the bridge/browser contract first. Once the compatible bridge is running, open <http://127.0.0.1:8080>, choose **Controller**, confirm fresh telemetry, calibrate, release the final squeeze, select feedback, and start a round.

### 4. Calibrate the physical controller

The embedded recognition module learns five poses in order. Start via a compatible browser calibration control or send `C` in Serial Monitor. The firmware currently allocates 3 seconds to settle and 1.5 seconds to capture per pose (nominally 22.5 seconds total).

| Phase | Pose |
| --- | --- |
| `NEUTRAL` | Comfortable neutral tilt, relaxed grip |
| `TILT_LEFT` | Tilt left and hold still |
| `TILT_RIGHT` | Tilt right and hold still |
| `LIGHT_SQUEEZE` | Return to neutral; apply light pressure |
| `STRONG_SQUEEZE` | Apply comfortable stronger pressure |
| `COMPLETE` | Release grip fully to arm gameplay |

Each capture requires at least 12 valid samples spanning 750 ms; the left/right calibration poses must be at least 8° from neutral in opposite directions, and adjacent raw normalized pressure levels must differ by at least 0.04. On `FAILED`, inspect the reason (`INSUFFICIENT_SAMPLES`, `UNSTABLE_HOLD`, `INVALID_TILT_RANGE`, `INVALID_PRESSURE_RANGE`) and restart.

### 5. Serial diagnostics

Pause gameplay before running diagnostics. Use Serial Monitor at 115200 baud.

| Command | Purpose |
| --- | --- |
| `C` | Start/restart calibration |
| `X` | Cancel calibration and return to waiting |
| `D` | Toggle labeled CSV sensor logging (gameplay inhibited; release to rearm) |
| `T` | Test RGB LED: red, yellow, green, blue, off |
| `H` | Test haptic patterns; only with verified motor/driver and Haptic selected |
| `A` | Select audio feedback on controller |
| `V` | Select haptic feedback if driver is ready |

## Recognition and personalization

The firmware uses a lightweight deterministic classifier rather than a neural network. It learns the player's rest, light and strong pressures and neutral/left/right tilt references, then normalizes sensor readings relative to that profile. Time-dependent smoothing, separate enter/exit thresholds (hysteresis), and 60 ms debounce reduce noise and flickering. Motion and squeeze are independent so the player can move while attacking. Fresh sensor timestamps and a release gate help inhibit input during calibration, stale samples and invalid grip states. The profile is in memory; recalibration is required after a reboot.

## Wireless interface and current integration status

The firmware sends JSON to the computer's LAN address at UDP **4210**, listens on UDP **5006**, and limits outgoing datagrams to 512 bytes. Example actual firmware-format state (illustrative values):

```json
{"timestamp":4200,"tilt":-0.65,"pressure":0.72,"motion":"LEFT","squeeze":"STRONG","calibrated":true,"feedback_output":"AUDIO","haptic_status":"DISABLED","feedback_event_id":4}
```

Optional keys include `calibration_phase`, `calibration_error`, `feedback_event`, and `feedback_event_ms`. The firmware accepts `{"command":"CALIBRATE"}` and `{"command":"SET_FEEDBACK_OUTPUT","mode":"AUDIO"}` (or `HAPTIC`) from the configured bridge endpoint. Browser communication uses `/ws`.

**Important:** In reviewed commit `04e6d38`, `server/bridge.py` defines `decode_telemetry` for the new state shape, but `datagram_received` still calls the older `decode_packet` and expects `session_id`, `seq`, `light_count` and `strong_count`. The browser's `ControllerInput` also expects the versioned event-counter protocol and its calibration control is disabled. The bridge references constants such as `STALE_AFTER` and `UDP_PORT` without visible definitions in this revision. These are source-review findings, not runtime test results. Fix and verify these integration points before claiming hardware-to-browser operation. The physical firmware's current format does **not** implement the entire versioned specification.

The original [Interface 3 wireless specification](docs/GestureForge_Interface_3_Wireless_Protocol.pdf) documents the planned UDP 5005 / 5006 protocol, session IDs, sequence numbers, cumulative attack counters and 250 ms freshness. The existing `server/protocol.py`, fixture and versioned tests retain that design. The scripted controller (`python -m server.demo_controller --calibrated`) defaults to port 5005 and bypasses calibration for communication tests; it does not reproduce physical sensor input. Use a compatible bridge revision, or explicitly align ports and protocol before running it. Stop the fixture before testing hardware.

## Repository layout

```text
GestureForge/
├── README.md
├── docs/
│   ├── GestureForge_Interface_3_Wireless_Protocol.pdf
│   └── images/hardware-setup.jpg
├── firmware/GestureForge/
│   ├── GestureForge.ino           # Arduino entry point
│   ├── config.h                   # Pins, timing, networking, feedback
│   ├── controller.cpp             # Acquisition loop, calibration, diagnostics
│   ├── controller_logic.h         # Release gate
│   ├── sensors.cpp/.h             # IMU and FSR acquisition
│   ├── sensor_data.h               # Shared sensor contract
│   ├── recognition.cpp/.h         # Personalized recognition
│   ├── network.cpp/.h             # Wi-Fi/UDP telemetry and commands
│   ├── feedback.cpp/.h            # RGB, haptics and audio event generation
│   └── secrets.example.h          # Local configuration template
├── server/
│   ├── bridge.py                  # UDP / WebSocket / HTTP bridge
│   ├── protocol.py                # Versioned protocol validation
│   ├── demo_controller.py         # Scripted controller fixture
│   └── requirements.txt
├── game/
│   ├── index.html
│   └── assets/                    # Game logic, controls, feedback, rendering, CSS
└── tests/                         # C++, Python, JavaScript and browser tests
```

## Testing and evaluation

From the repository root, with a C++ compiler, Node.js and the Python environment installed:

```sh
mkdir -p build
c++ -std=c++11 -Wall -Wextra -Wpedantic -Werror -Ifirmware/GestureForge firmware/GestureForge/recognition.cpp tests/recognition_test.cpp -o build/recognition_test
./build/recognition_test
c++ -std=c++11 -Wall -Wextra -Ifirmware/GestureForge tests/release_gate_test.cpp -o build/release_gate_test
./build/release_gate_test
node --test tests/game.test.mjs
python -m unittest discover -s tests -p 'test_*.py' -v
```

`tests/browser_e2e.mjs` is an optional browser smoke test requiring Node 22, a compatible running bridge and a Chrome/Chromium DevTools endpoint. It targets the versioned protocol fixture; align the branch and ports before use. The test suites may need updating after integration changes. No tests were executed as part of this README update.

### Previously reported synthetic recognition results

The original README reports the following deterministic simulation at 50 Hz (40 trials per condition). These are historical results, not measured prototype performance or a rerun of the current revision.

| Simulated player | Thresholds | Correct trials | Idle activations | Mean detection latency |
| --- | --- | ---: | ---: | ---: |
| Light grip | Fixed | 10/40 | 0/600 | 70 ms |
| Light grip | Personalized | 40/40 | 0/600 | 85 ms |
| Firm grip | Fixed | 10/40 | 600/600 | 40 ms |
| Firm grip | Personalized | 40/40 | 0/600 | 85 ms |

The next hardware evaluation should measure per-gesture recognition accuracy, false triggers, end-to-end latency, calibration repeatability across players, feedback correctness, usability, and Wi-Fi disconnect/recovery. Compare fixed thresholds with personalized thresholds under the same test conditions. Do not interpret synthetic latency as measured wireless/game latency.

## Project status and limitations

- **Physical assembly:** breadboard prototype photographed; electrical and functional verification is separate.
- **Firmware:** acquisition, calibration, recognition, Wi-Fi telemetry, RGB, DRV2605L haptic logic and audio event output are present in source.
- **Software:** Pulse Range simulator, bridge, protocol fixture, feedback UI and tests are present.
- **Integration:** current checked-in protocol/bridge/browser inconsistencies require reconciliation; real gameplay, motor operation, audio playback and physical accuracy have not been independently verified for this commit.
- **Scope:** no finished enclosure, battery integration, distinct directional dodge attack or neural-network classifier is claimed.

GestureForge is a course research prototype designed to explore individualized interaction, not a validated accessibility device.

---

Developed for UCLA ECE/CS M119 by Jiarui (Joyce) Liao, Lily Wu and David Sun.
