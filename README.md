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
| `timestamp_ms` | `SensorData.timestamp` |
| `tilt` | `GestureResult.tilt` scaled to [−1, 1]. Left is negative and right is positive. |
| `pressure` | `GestureResult.pressure` scaled to [0, 1] using the calibrated rest and strong readings. |
| `motion` | `GestureResult.motion` as `NEUTRAL`, `LEFT`, or `RIGHT` |
| `squeeze` | `GestureResult.squeeze` as `NONE`, `LIGHT`, or `STRONG` |
| `calibrated` | `isCalibrationComplete()` |

Results are held states, not attack events. Use motion continuously. For Interface 3, firmware must track the peak squeeze over a complete press/release cycle and increment exactly one of `light_count` or `strong_count` after confirmed release. A gradual squeeze can enter `LIGHT` before reaching `STRONG`. Confirm release using fresh, valid FSR samples: invalid readings and sample gaps can clear the recognition state while the player is still holding the squeeze. Session IDs, sequence numbers, and cumulative counters belong in the wireless integration layer; the recognition library does not generate them.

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

Pulse Range is a 45-second, browser-based target game. It includes a playable keyboard/touch simulator, Interface 3 controller input, live tilt/pressure meters, and calibration practice UI. Real controller calibration transactions are not implemented yet.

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

On a touchscreen, hold movement buttons and press/release attack buttons beneath the range. Attacks occur only on release. The strongest squeeze reached during a cycle determines the attack, so even a slow light-to-strong-to-light cycle fires exactly one strong attack on full release. Holding or keyboard auto-repeat never fires. Interrupted gestures (focus loss, touch cancellation, pause) are cancelled, not released. The teal targets are worth 100 points; amber targets have a two-hit shield and are worth 200.

Select **Try calibration** to practice the five prompts on a timer. This is explicitly labeled practice, not physical calibration. The real-controller calibration button is disabled until the transaction workflow is implemented.

### Run the bridge

Use Python 3.11 or newer. Stop the static server before using the same HTTP port for the bridge.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r server/requirements.txt
python -m server.bridge
```

On Windows PowerShell, use `py -m venv .venv` and `.venv\Scripts\Activate.ps1` for the first two commands. The bridge serves the game at **http://127.0.0.1:8080**, listens for controller UDP on **5005**, and learns the command destination as the accepted controller's IP plus port **5006**. Use `python -m server.bridge --help` for HTTP/UDP address and port overrides.

**Playable controller path:** open the bridge address, select **Controller**, wait for **Controller ready**, and select **Start round**. LEFT/RIGHT move continuously; NEUTRAL stops. Explicit LIGHT/STRONG events fire the existing one-/three-projectile effects. Pressure and squeeze displays are feedback only and never trigger hardware attacks. Starting/resuming briefly synchronizes with the backend to discard inactive-round history. Neither backend nor simulator implements calibration transactions yet.

If the controller disconnects, becomes unready, or changes sessions, the round pauses. It never resumes automatically: wait for ready, then select **Resume round**. Pause, source changes, focus loss, calibration, and round completion clear pending input. **Bridge offline** means the WebSocket is unavailable; **Controller disconnected** means the WebSocket is open but no fresh UDP controller state is available.

### Simulated Arduino (no hardware)

With the bridge running, activate the same virtual environment in a second terminal:

```sh
python -m server.demo_controller --calibrated
```

Open **http://127.0.0.1:8080**, select **Controller**, then start the round. This fixture plays scripted gestures, not human-directed controls. Use browser **Simulator** for independent keyboard/touch play, including when no backend is running.

The fixture binds local UDP **5006**, sends complete Interface 3 state to **127.0.0.1:5005** at approximately **25 Hz**, and repeats a four-second movement/squeeze script. A light squeeze releases near 0.8 s. A light-to-strong-to-light squeeze releases near 2.8 s and increments only `strong_count`. Counters increment on release, not while held.

Without `--calibrated`, it sends neutral, uncalibrated state with unchanged counters. The `--calibrated` flag is an explicit communication-test bypass, not simulated successful calibration. It remains selected across simulated reboots.

```sh
python -m server.demo_controller --calibrated --scenario all --duration 6
```

| Scenario | Deterministic behavior |
| --- | --- |
| `normal` | No deliberate faults |
| `loss` | Drop scheduled states whose zero-based tick is a multiple of 5 |
| `duplicate` | Duplicate states at multiples of 9 without changing sequence/counters |
| `reorder` | Hold states at multiples of 7; send them after the next deliverable newer state |
| `pause` | Stop transmission from 0.6 to 1.2 s; acquisition/counters continue |
| `restart` | New boot session at 4 s; send a delayed old-session packet after the first new state |
| `all` | Combine all fault scenarios; force the restart announcement through |

Use `--host`/`--port` for the backend destination, `--bind-host`/`--command-port` for the simulator's local endpoint, and `--duration` to stop automatically. `--command-port 0` selects an ephemeral local port for automated tests. Stop the fixture before switching to a physical controller. Calibration command responses will be added separately.

### Firmware integration

The source of truth is [Joyce's nine-page Interface 3 specification](docs/GestureForge_Interface_3_Wireless_Protocol.pdf). Send a complete UTF-8 JSON object of at most **512 bytes** to the computer's LAN IPv4 address on UDP **5005** every 40 ms. Keep 50 Hz sensor acquisition separate from 25 Hz transmission. Listen for commands on Arduino UDP **5006**.

```json
{"type":"state","version":1,"session_id":"a42f912b","seq":105,"timestamp_ms":4200,"tilt":-0.65,"pressure":0.72,"motion":"LEFT","squeeze":"STRONG","light_count":3,"strong_count":1,"calibrated":true}
```

- `session_id` is a unique boot identifier of 1-32 ASCII characters. A new session retires the previous one for this backend process's lifetime. This is a trusted, single-controller LAN protocol; accepted new sessions may update the learned endpoint. It is not authentication.
- `seq`, `timestamp_ms`, `light_count`, and `strong_count` are uint32. Sequence ordering uses `0 < ((new - old) & 0xffffffff) < 0x80000000`, including rollover. Board timestamps are not compared with the PC clock.
- Counters are cumulative across calibration/fault states and wrap modulo 2^32. Never reset them without a new session. Each accepted calibrated state produces one attack per new counter increment.
- First contact, a new session, timeout recovery, and transition into calibrated gameplay establish baselines without firing. A jump above 10 in either counter conservatively rebaselines both and emits no attacks from that packet. Mixed recovered attacks are emitted light-first, then strong; counters cannot reconstruct their original ordering.
- Invalid, duplicate, out-of-order, and retired-session states do not refresh freshness. Only accepted state does. After **250 ms** using the PC monotonic clock, the backend publishes disconnected/not-ready state with `sample: null`. It retains sequence/session history, so duplicates cannot reconnect the controller.
- While calibrating or faulted, send `calibrated: false`, `motion: "NEUTRAL"`, and `squeeze: "NONE"`. The browser must stop movement and inhibit attacks when disconnected or not ready.
- ACK and terminal status messages are routed separately, only for the active session and learned controller IP. They do not establish contact, refresh state freshness, or enable gameplay. Command correlation/retries are not implemented yet.

Allow inbound UDP 5005 on the computer's private-network firewall. WSL2/Windows may require extra networking configuration even when loopback tests pass. Use reachable, non-isolated Wi-Fi; do not expose these UDP ports to the public internet.

### Backend-to-browser WebSocket contract

Connect to `/ws` on the bridge's HTTP origin. These are internal application messages, not additions to the Arduino wire protocol.

**Latest state:** a new client immediately receives a snapshot. `sample` contains the validated Interface 3 state unchanged. `ready` means connected with `sample.calibrated=true`; it is not proof of a backend-managed FINISH transaction yet.

```json
{"type":"controller","connected":true,"ready":true,"status":"ready","session_id":"a42f912b","input_epoch":1,"sample":{"type":"state","version":1,"session_id":"a42f912b","seq":105,"timestamp_ms":4200,"tilt":-0.65,"pressure":0.72,"motion":"LEFT","squeeze":"STRONG","light_count":3,"strong_count":1,"calibrated":true}}
```

`status` is `ready`, `uncalibrated` (also covers sensor faults), or `disconnected`. While disconnected, `sample` is null and `ready` is false. `session_id` is null before first contact and retains the last active session after timeout:

```json
{"type":"controller","connected":false,"ready":false,"status":"disconnected","session_id":"a42f912b","input_epoch":2,"sample":null}
```

**Discrete attacks:** one message per completed event. `counter` identifies that individual event's cumulative counter value, including rollover. Multiple recovered increments have the same accepting state `seq` but distinct counter values.

```json
{"type":"attack","session_id":"a42f912b","seq":106,"attack":"LIGHT","counter":4,"input_epoch":1}
```

**Input boundaries (Task 3 additive internal fields):** `input_epoch` is a backend-process-local generation, initially zero. It advances on first contact/recovery, session change, calibrated/unready transitions, disconnection, and implausible-counter resynchronization. State coalescing may hide an entire unready/ready cycle; the epoch still changes. Browser attacks must match both session and epoch. Epochs are not Arduino fields and do not change Joyce's wire contract.

**Start/resume barrier:** before activating a controller round, the browser sends:

```json
{"type":"input_sync","request_id":1}
```

The backend deliberately discards this client's pending attack FIFO entries from inactive gameplay, leaves other clients untouched, and enqueues this response in the discrete FIFO:

```json
{"type":"input_sync","request_id":1,"controller":{"type":"controller","connected":true,"ready":true,"status":"ready","session_id":"a42f912b","input_epoch":1,"sample":{"type":"state","version":1,"session_id":"a42f912b","seq":105,"timestamp_ms":4200,"tilt":-0.65,"pressure":0.72,"motion":"LEFT","squeeze":"STRONG","light_count":3,"strong_count":1,"calibrated":true}}}
```

Request IDs are positive uint32. The browser waits for its matching response, verifies the current ready session/epoch, and uses the barrier snapshot's counters as its cutoff. It does not use a newer coalesced snapshot's counters, which could suppress legitimate FIFO events. In-flight pre-barrier messages precede the response and are ignored while inactive; post-barrier events follow it. A paused/cancelled request or stale/mismatched reply cannot start a round. The barrier is an input handoff, not a calibration transaction.

**Calibration responses:** validated ACK or terminal messages are wrapped without treating them as state. Terminal `ERROR` does not change readiness by itself yet because no command transaction has been correlated; authoritative state must remain uncalibrated after a failure.

```json
{"type":"calibration_response","message":{"type":"ack","version":1,"session_id":"a42f912b","command_id":2,"status":"OK"}}
{"type":"calibration_response","message":{"type":"calibration_status","version":1,"session_id":"a42f912b","command_id":2,"phase":"NEUTRAL","status":"COMPLETE"}}
```

The existing browser request `{"type":"calibrate"}` currently returns:

```json
{"type":"calibration","sent":false,"reason":"CALIBRATION_NOT_IMPLEMENTED"}
```

**Buffering:** each connection has one coalesced state slot and a FIFO capped at 128 discrete messages (attacks, calibration responses, sync replies, and local calibration notices). State is sent first when available; FIFO ordering is preserved among discrete messages. An attack may refer to an earlier state than the latest snapshot, so it is not discarded solely because its `seq` is older. The browser queues up to 128 individual attacks between animation frames, deduplicates by modular per-strength counter, and gates playback by session, epoch, readiness, and active round.

Browser overflow or input waiting at least 250 ms for an animation frame clears the queue and explicitly pauses with an explanation; it never silently drops a burst and keeps playing. Resume establishes a new barrier. Browser controller freshness also expires at 250 ms; ACKs, sync replies, and duplicate snapshots do not refresh it. Simulator inputs share the same projectile function and bounded queue, but work without a WebSocket or backend.

On overflow, the connection closes with WebSocket code **1013**, rather than silently dropping an event and continuing. A blocked write times out after 2 s with the same close policy. One slow client does not block other clients or UDP processing. Delivery is ordered within a healthy connection, not durable across disconnects: reconnecting clients receive only the latest snapshot and future events, never historical attacks. Already queued events describe when they were accepted; disconnected/not-ready status is not permission to replay them during recovery.

### Watch backend messages directly

In a third terminal with the virtual environment active, run this client. Start the simulated controller after it connects to observe a full cycle:

```sh
python - <<'PY'
import asyncio
from aiohttp import ClientSession

async def main():
    previous = None
    async with ClientSession() as client:
        async with client.ws_connect("http://127.0.0.1:8080/ws") as ws:
            async for message in ws:
                packet = message.json()
                if packet["type"] == "controller":
                    status = (packet["connected"], packet["ready"], packet["session_id"])
                    if status == previous:
                        continue
                    previous = status
                print(packet, flush=True)

asyncio.run(main())
PY
```

### Run the game and bridge tests

```sh
node --test tests/game.test.mjs
python -m unittest discover -s tests -p 'test_*.py' -v
```

To run only the simulator tests and real UDP/WebSocket loopback scenario:

```sh
python -m unittest discover -s tests -p test_demo_controller.py -v
```

The loopback test starts the real simulator in a subprocess, sends UDP through the backend to a WebSocket client, and exercises loss, duplicates, reordering, a transmission pause/recovery, session restart, and a delayed retired-session packet. It uses temporary loopback ports and takes about six seconds. Backend tests also cover counter/sequence rollover, baselines, oversized datagrams, invalid traffic during timeout, epochs, synchronization, and explicit WebSocket overflow closure. JavaScript tests cover release timing, peak strength, event queues, readiness/session changes, freshness, scoring, and projectiles.

### Optional real-browser end-to-end test

`tests/browser_e2e.mjs` uses Node 22 built-ins and an existing Chrome/Chromium DevTools endpoint; it adds no package dependency. Keep the backend running on HTTP 8080 / UDP 5005. Do **not** run another simulator: the test starts finite-lived fixtures itself, using local port 5006. It checks actual keyboard/touch DOM events, Canvas projectile creation, normal controller play, inactive-event suppression, fault recovery, mobile layout, and uncaught browser exceptions.

With a local Chrome/Chromium already launched using `--headless=new --remote-debugging-port=9222` and a separate temporary `--user-data-dir`, run:

```sh
node tests/browser_e2e.mjs http://127.0.0.1:8080 http://127.0.0.1:9222
```

For this WSL setup, Windows Chrome and Node can be used without installing Linux browser tooling. Start Chrome in another WSL terminal:

```sh
"/mnt/c/Program Files/Google/Chrome/Application/chrome.exe" \
  --headless=new --disable-gpu --no-first-run --no-default-browser-check \
  --remote-debugging-port=9223 \
  --user-data-dir="C:\Users\me\AppData\Local\Temp\gestureforge-browser-test"
```

Then run (backend active, simulator stopped):

```sh
"/mnt/c/Program Files/nodejs/node.exe" \
  "$(wslpath -w "$PWD/tests/browser_e2e.mjs")" \
  http://127.0.0.1:8080 http://127.0.0.1:9223 "$PWD"
```

The Windows driver invokes the Python fixtures through the default WSL distribution. An optional fifth argument is a screenshot output path. This is an optional smoke test, not a requirement for ordinary play or the unit suites. Actual Arduino firmware, Wi-Fi routing, vibration/LED feedback, and sensor ergonomics still require hardware testing. Directional dodge-attacks remain intentionally unimplemented.
