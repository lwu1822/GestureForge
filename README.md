# GestureForge

**AI-implemented file by OpenAI Codex for GestureForge.**

GestureForge has two parts: the Interface 2 gesture recognition firmware module and Pulse Range, a browser game with a Python bridge.

## Interface 2

Interface 2 turns timestamped IMU and pressure samples into independent motion and squeeze states. It runs as plain C++11 and shares the same implementation between the host tests and the Arduino sketch.

## Run without a board

From the repository root with a C++ compiler installed, run the test executable.

```sh
build_dir=$(mktemp -d)
c++ -std=c++11 -Wall -Wextra -Wpedantic -Werror \
  -Ifirmware/GestureForge firmware/GestureForge/recognition.cpp \
  tests/recognition_test.cpp -o "$build_dir/recognition_test"
"$build_dir/recognition_test"
```

The suite checks all five calibration stages, invalid holds, calibration retries, left and right orientation, simultaneous motion and squeeze, filtering, hysteresis, debounce, invalid readings, sample gaps, and `millis()` rollover.

## Firmware handoff

Keep `recognition.h`, `recognition.cpp`, and `sensor_data.h` next to the future `firmware/GestureForge/GestureForge.ino`. The sensor code should include `sensor_data.h` so both modules use the same definition. Pass acceleration in **g**, gyro readings in **degrees per second**, and pressure in **[0, 1]**, with higher values for a harder squeeze. Set `timestamp` to `millis()` for each fresh sample. Aim for **50 Hz**, or one sample every 20 ms. Mount the controller so its accelerometer X axis changes with left/right tilt. Calibration learns which sign is left.

1. Call `initializeCalibration()` at startup and on a recalibration command. This resets the current profile and gesture state.
2. Feed each fresh sample to `updateCalibration(data)` while calibrating. Read `getCalibrationStatus()` after each update to display the current prompt or a retry message.
3. After `isCalibrationComplete()` returns true, ask the player to release the final squeeze before enabling gameplay. Call `recognizeGesture(data)` for each fresh sample. The four functions use one in-memory profile for the controller.

| Calibration phase | Prompt |
| --- | --- |
| `NEUTRAL` | Hold the controller still in a comfortable starting position with your grip relaxed. |
| `TILT_LEFT` | Tilt left and hold that position. |
| `TILT_RIGHT` | Tilt right and hold that position. |
| `LIGHT_SQUEEZE` | Return to the starting position and hold a light squeeze. |
| `STRONG_SQUEEZE` | Hold a comfortable strong squeeze. |
| `COMPLETE` | Release your squeeze and return to neutral. |
| `FAILED` | Use the failure reason below and offer to restart calibration. |

Each pose has 1.2 seconds to move into position, followed by 1 second to hold. The module uses at least 12 valid readings spanning 750 ms of the hold and excludes moving samples. The first sensor sample starts the neutral phase. The first sample at or after each phase boundary starts the next phase.

| Failure reason | Retry prompt |
| --- | --- |
| `INSUFFICIENT_SAMPLES` | Check the sensor stream and hold still for the full capture. |
| `UNSTABLE_HOLD` | Hold your position and squeeze level steady until the prompt changes. |
| `INVALID_TILT_RANGE` | Tilt at least 8 degrees to either side of neutral during the respective prompts. |
| `INVALID_PRESSURE_RANGE` | Use a relaxed grip for neutral and distinct light and strong pressures. The normalized readings need at least 0.04 between adjacent levels. |

Use the following mappings in the network packet.

| Packet field | Source |
| --- | --- |
| `timestamp` | `SensorData.timestamp` |
| `tilt` | `GestureResult.tilt` scaled to [−1, 1]. Left is negative and right is positive. |
| `pressure` | `GestureResult.pressure` scaled to [0, 1] using the calibrated rest and strong readings. |
| `motion` | `GestureResult.motion` as `NEUTRAL`, `LEFT`, or `RIGHT` |
| `squeeze` | `GestureResult.squeeze` as `NONE`, `LIGHT`, or `STRONG` |
| `calibrated` | `isCalibrationComplete()` |

Results are held states. Use motion each frame and squeeze transitions for attacks. A gradual squeeze can enter `LIGHT` before reaching `STRONG`. To count one attack per physical squeeze, have the firmware confirm release using fresh, valid FSR samples before re-arming. Invalid readings and sample gaps can clear the squeeze state while the player is still holding the squeeze.

Before calibration succeeds, recognition returns zero tilt and pressure with neutral motion and no squeeze. During play an invalid motion or pressure reading resets only the affected gesture. Duplicate or older timestamps return the last result. A gap over 150 ms resets the filters and debounce timers before processing the next sample. The receiver should time out movement if packets stop arriving.

The classifier smooths both channels, sets each activation threshold halfway between adjacent calibrated readings, and uses a lower release threshold to keep a held gesture from flickering. A new state must persist for 60 ms before it is reported.

## Synthetic evaluation

The test executable runs 10 trials of each of the four active gestures for two simulated players at 50 Hz. The fixed condition uses one reference profile for both players. The personalized condition calibrates separately for each player. Both conditions replay the same deterministic noise. Accuracy is the number of trials with both labels correct at the end of a 300 ms gesture. Idle activation counts samples with any active state during settled neutral holds. Latency is measured from the first gesture sample to the first matching classification.

| Simulated player | Thresholds | Correct trials | Idle activations | Mean latency among detections | Detections |
| --- | --- | ---: | ---: | ---: | ---: |
| Light grip | Fixed | 10/40 | 0/600 | 70 ms | 10/40 |
| Light grip | Personalized | 40/40 | 0/600 | 85 ms | 40/40 |
| Firm grip | Fixed | 10/40 | 600/600 | 40 ms | 20/40 |
| Firm grip | Personalized | 40/40 | 0/600 | 85 ms | 40/40 |

The two personalized runs each had a maximum detection latency of 100 ms. These measurements come from generated IMU angles and pressure levels. Real controller accuracy, end-to-end latency, and usability still need hardware and participant testing.

The module also compiled and linked in a temporary test sketch targeting `arduino:samd:nano_33_iot` with Arduino SAMD core 1.8.14. Once the teammate's sketch is in place, compile the integrated firmware with the same board target. [Arduino CLI compile documentation](https://docs.arduino.cc/arduino-cli/commands-reference/arduino-cli_compile)

```sh
arduino-cli compile --fqbn arduino:samd:nano_33_iot firmware/GestureForge
```

## Pulse Range game

Pulse Range is a 45-second, browser-based target game. It includes a playable keyboard and touch simulator, a Python UDP-to-WebSocket bridge, live tilt and pressure meters, and guided calibration.

### Play without an Arduino

With Python 3 installed, run this command from the repository root. Open **http://127.0.0.1:8080** and select **Start round** in Simulator mode.

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory game
```

| Simulator input | Controller input | Action |
| --- | --- | --- |
| A / left arrow | Tilt left | Move left |
| D / right arrow | Tilt right | Move right |
| Release the movement keys | Return to neutral | Stop moving |
| Space | Light squeeze | Fire a single pulse |
| Shift | Strong squeeze | Fire a three-way pulse that can break a shield |

On a touchscreen, hold the buttons beneath the range. The teal targets are worth 100 points. The amber targets have a two-hit shield and are worth 200. A fast transition from light to strong gives the strong pulse. A squeeze fires once until the input returns to neutral for at least 100 ms.

Select **Try calibration** to practice all five prompts. The simulator advances through the prompts on a timer; the firmware evaluates real holds in Controller mode.

### Run the bridge

Use Python 3.11 or newer. Stop the static server before using the same HTTP port for the bridge.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r server/requirements.txt
python -m server.bridge
```

On Windows PowerShell, use `py -m venv .venv` and `.venv\Scripts\Activate.ps1` for the first two commands. The bridge serves the game at **http://127.0.0.1:8080** and listens for controller UDP on port **4210**. Open the game from the bridge address and select **Controller**. Use `python -m server.bridge --help` to see the address and port options.

To exercise the hardware path without an Arduino, start the bridge and run the demo controller in a second terminal from the same folder.

```sh
python3 -m server.demo_controller
```

The demo sends changing telemetry and answers the browser’s **Calibrate controller** command with the five calibration phases. Its motions are scripted. Stop it with Ctrl+C to test the game's connection timeout.

### Firmware integration

Send a UTF-8 JSON datagram to the computer's LAN IP address on UDP port `4210`. The Arduino and computer should be on the same network. Use the six fields from the packet mapping above and send one packet per fresh sensor sample.

```json
{"timestamp":10240,"tilt":-0.65,"pressure":0.72,"motion":"LEFT","squeeze":"STRONG","calibrated":true}
```

- `timestamp` is a 32-bit unsigned millisecond count from `millis()`. The bridge rejects duplicate and out-of-order packets and accepts rollover.
- `tilt` ranges from −1 to 1. `pressure` ranges from 0 to 1. Motion labels are `NEUTRAL`, `LEFT`, and `RIGHT`. Squeeze labels are `NONE`, `LIGHT`, and `STRONG`.
- While calibrating, send `calibrated: false`. To drive exact prompts, add `calibration_phase` using the phase name from Interface 2’s `getCalibrationStatus()`. Supported names are `NEUTRAL`, `TILT_LEFT`, `TILT_RIGHT`, `LIGHT_SQUEEZE`, `STRONG_SQUEEZE`, `COMPLETE`, and `FAILED`.
- On failure, add `calibration_error` with one of `INSUFFICIENT_SAMPLES`, `UNSTABLE_HOLD`, `INVALID_TILT_RANGE`, or `INVALID_PRESSURE_RANGE`. If the board omits phase metadata, the page shows estimates based on the five 2.2-second holds after a browser-initiated calibration. The `calibrated` flag controls whether the round can start.

The calibration command is the UTF-8 JSON datagram `{"command":"CALIBRATE"}`. On receipt, call `initializeCalibration()` and resume streaming telemetry with the updated calibration state. By default, the bridge replies to the IP and source port of the accepted telemetry. If the Arduino listens on a distinct port, pass `--command-port PORT` to the bridge.

The bridge selects the first controller sending valid telemetry. After one second without fresh telemetry, it releases that controller and reports a disconnect. An active Controller-mode round pauses on disconnect and can be resumed after the controller returns calibrated.

### Run the game and bridge tests

```sh
node --test tests/game.test.mjs
python -m unittest discover -s tests -p test_bridge.py
```

The tests cover independent movement and squeeze, attack re-arming, scoring, the round timer, the simulator's calibration stages, packet validation, UDP-to-WebSocket telemetry, the calibration reply, and a controller timeout. The bridge tests open temporary loopback sockets. The actual Arduino firmware and real sensor behavior still need a hardware integration test.
