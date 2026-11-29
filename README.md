# GestureForge Interface 2

**AI-implemented file by OpenAI Codex for GestureForge.**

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
