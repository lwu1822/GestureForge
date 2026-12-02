// GestureForge integrated firmware; Arduino Nano 33 IoT.
// The existing teammate sensor_data.h and recognition.cpp/.h are required.
#include <Arduino.h>
#include "config.h"
#include "sensors.h"
#include "recognition.h"
#include "controller_logic.h"
#include "feedback.h"
#include "network.h"
#include <WiFiNINA.h>

namespace {
enum class Mode { WAITING, CALIBRATING, COMPLETE, FAILED };
Mode mode = Mode::WAITING;
ReleaseGate gate;
bool imuReady = false, haveSample = false, csv = false, wasOnline = false;
bool phaseClockStarted = false, gameReady = false, stale = false;
bool feedbackTest = false, hapticTest = false;
uint8_t hapticTestStep = 0;
Motion previousMotion = Motion::NEUTRAL;
bool combinedSqueeze = false;
uint32_t testStarted = 0;
uint32_t lastAttempt = 0, lastFresh = 0, lastDiagnostic = 0, lastImuRetry = 0, phaseStarted = 0;
CalibrationPhase trackedPhase = CalibrationPhase::NEUTRAL;
const char* failure = nullptr;
SensorData sample{};
GestureResult result{};
uint32_t validSamples = 0, sentPackets = 0, missingSamples = 0;
uint32_t neutralCount = 0, lightCount = 0;
float neutralSum = 0, lightSum = 0, releaseThreshold = 0;

const char* phaseName(CalibrationPhase p) {
    switch (p) {
        case CalibrationPhase::NEUTRAL: return "NEUTRAL";
        case CalibrationPhase::TILT_LEFT: return "TILT_LEFT";
        case CalibrationPhase::TILT_RIGHT: return "TILT_RIGHT";
        case CalibrationPhase::LIGHT_SQUEEZE: return "LIGHT_SQUEEZE";
        case CalibrationPhase::STRONG_SQUEEZE: return "STRONG_SQUEEZE";
        case CalibrationPhase::COMPLETE: return "COMPLETE";
        case CalibrationPhase::FAILED: return "FAILED";
    }
    return "FAILED";
}
const char* errorName(CalibrationError e) {
    switch (e) {
        case CalibrationError::INSUFFICIENT_SAMPLES: return "INSUFFICIENT_SAMPLES";
        case CalibrationError::UNSTABLE_HOLD: return "UNSTABLE_HOLD";
        case CalibrationError::INVALID_TILT_RANGE: return "INVALID_TILT_RANGE";
        case CalibrationError::INVALID_PRESSURE_RANGE: return "INVALID_PRESSURE_RANGE";
        default: return "NONE";
    }
}
const char* statusPhase() {
    if (mode == Mode::WAITING) return nullptr;
    if (mode == Mode::FAILED) return "FAILED";
    return phaseName(getCalibrationStatus().phase);
}
void inhibit() {
    gate.reset(); result = GestureResult{}; gameReady = false; stopFeedback();
    previousMotion = Motion::NEUTRAL; combinedSqueeze = false;
}
void failCalibration(const char* why) {
    mode = Mode::FAILED; failure = why; inhibit();
    if (!csv) { Serial.print("Calibration failed: "); Serial.println(why); }
}
void startCalibration() {
    inhibit(); initializeCalibration(); failure = nullptr;
    phaseClockStarted = false; trackedPhase = CalibrationPhase::NEUTRAL;
    neutralSum = lightSum = 0; neutralCount = lightCount = 0;
    mode = Mode::CALIBRATING;
    if (!csv) Serial.println("Calibration started: NEUTRAL");
}
// Match the existing recognition module's 1.2s settle + 1s hold window
// and validity criteria to derive a raw pressure release threshold.
void trackRawReleaseReference(const SensorData& data) {
    const uint32_t now = data.timestamp;
    const auto phase = getCalibrationStatus().phase;
    if (!phaseClockStarted || phase != trackedPhase) {
        phaseClockStarted = true; trackedPhase = phase; phaseStarted = now;
    }
    const uint32_t elapsed = now - phaseStarted;
    if (elapsed < 3000 || elapsed >= 4500) return;
    const float a2 = data.ax*data.ax + data.ay*data.ay + data.az*data.az;
    const float g2 = data.gx*data.gx + data.gy*data.gy + data.gz*data.gz;
    if (!(a2 >= 0.64f && a2 <= 1.44f && g2 <= 400.0f)) return;
    if (phase == CalibrationPhase::NEUTRAL) { neutralSum += data.pressure; ++neutralCount; }
    else if (phase == CalibrationPhase::LIGHT_SQUEEZE) { lightSum += data.pressure; ++lightCount; }
}
void processSample(const SensorData& data) {
    const uint32_t now = data.timestamp;
    if (haveSample && now - lastFresh > GF::sensorGapMs) {
        inhibit();
        if (mode == Mode::CALIBRATING) failCalibration("INSUFFICIENT_SAMPLES");
    }
    haveSample = true; stale = false; lastFresh = now; ++validSamples; sample = data;
    if (mode == Mode::CALIBRATING) {
        trackRawReleaseReference(data);
        const auto before = getCalibrationStatus().phase;
        updateCalibration(data);
        const auto status = getCalibrationStatus();
        if (status.phase != before) {
            trackedPhase = status.phase; phaseStarted = now;
            if (!csv) { Serial.print("Phase: "); Serial.println(phaseName(status.phase)); }
        }
        if (status.phase == CalibrationPhase::FAILED) failCalibration(errorName(status.error));
        else if (isCalibrationComplete()) {
            if (neutralCount < 12 || lightCount < 12) failCalibration("INSUFFICIENT_SAMPLES");
            else {
                const float rest = neutralSum / neutralCount, light = lightSum / lightCount;
                if (light - rest < 0.04f) failCalibration("INVALID_PRESSURE_RANGE");
                else {
                    releaseThreshold = rest + 0.35f * (light - rest);
                    mode = Mode::COMPLETE;
                    if (!csv) Serial.println("Calibration complete. Relax grip to arm.");
                }
            }
        }
    } else if (mode == Mode::COMPLETE) {
        result = recognizeGesture(data);
        const auto gated = gate.update(now, data.pressure <= releaseThreshold, result.squeeze);
        result.squeeze = gated.held;
        const bool wasReady = gameReady;
        if (gated.ready && !gameReady && !csv) Serial.println("Controller ready");
        gameReady = gated.ready;
        if (gameReady && networkReady() && !csv) {
            if (gated.held == Squeeze::STRONG && result.motion != Motion::NEUTRAL)
                combinedSqueeze = true;
            if (gated.completed != Squeeze::NONE) {
                if (gated.completed == Squeeze::STRONG &&
                    (combinedSqueeze || result.motion != Motion::NEUTRAL))
                    playFeedback(now, HapticPattern::COMBINED);
                else pulseFeedback(now, gated.completed);
                combinedSqueeze = false;
            } else if (wasReady && previousMotion == Motion::NEUTRAL &&
                       result.motion != Motion::NEUTRAL && gated.held == Squeeze::NONE) {
                playFeedback(now, HapticPattern::MOVEMENT);
            }
            if (gated.held == Squeeze::NONE) combinedSqueeze = false;
        } else combinedSqueeze = false;
        previousMotion = result.motion;
    }
    if (csv && Serial && Serial.availableForWrite() >= 64) {
        Serial.print(data.timestamp); Serial.print(',');
        Serial.print(data.ax, 4); Serial.print(','); Serial.print(data.ay, 4); Serial.print(',');
        Serial.print(data.az, 4); Serial.print(','); Serial.print(data.gx, 3); Serial.print(',');
        Serial.print(data.gy, 3); Serial.print(','); Serial.print(data.gz, 3); Serial.print(',');
        Serial.println(data.pressure, 4);
    }
    // Never generate a new timestamp for a cached reading. During calibration,
    // stale recovery, or diagnostic CSV, the bridge gets neutral unready states.
    const bool ready = mode == Mode::COMPLETE && gameReady && !csv;
    if (sendState(now, result, ready, statusPhase(), failure)) ++sentPackets;
}
FeedbackMode feedbackMode() {
    if (!networkReady()) return FeedbackMode::OFFLINE;
    if (!imuReady || stale || mode == Mode::FAILED) return FeedbackMode::ERROR;
    if (mode == Mode::CALIBRATING) return FeedbackMode::CALIBRATING;
    if (mode == Mode::COMPLETE && gameReady && !csv) return FeedbackMode::READY;
    return FeedbackMode::WAITING;
}
void serialCommands() {
    for (uint8_t i = 0; i < 8 && Serial.available(); ++i) {
        const int c = Serial.read();
        if (c == 'C' || c == 'c') startCalibration();
        else if (c == 'X' || c == 'x') {
            inhibit(); initializeCalibration(); mode = Mode::WAITING; failure = nullptr;
        } else if (c == 'A' || c == 'a') {
            setOutputMode(OutputMode::AUDIO); Serial.println(outputModeName());
        } else if (c == 'V' || c == 'v') {
            setOutputMode(OutputMode::HAPTIC); Serial.println(outputModeName());
        } else if (c == 'T' || c == 't') {
            if (csv) continue; // leave diagnostic recording first
            // RGB-only offline test; no motor activation.
            if (mode == Mode::CALIBRATING) failCalibration("INSUFFICIENT_SAMPLES");
            inhibit();
            if (!csv) Serial.println("Feedback test: red, yellow, green, blue, off; gameplay inhibited");
            testStarted = millis(); feedbackTest = true;
            return;
        } else if (c == 'H' || c == 'h') {
            if (csv) continue;
            if (outputMode() != OutputMode::HAPTIC) { Serial.println("Select Haptic on the website before H test."); continue; }
            if (!hapticReady()) { Serial.print("HAPTIC="); Serial.println(hapticStatus()); continue; }
            if (mode == Mode::CALIBRATING) failCalibration("INSUFFICIENT_SAMPLES");
            inhibit();
            Serial.println("Haptic test: movement, light, strong, combined; gameplay inhibited");
            hapticTestStep = 0; testStarted = millis(); hapticTest = true;
            return;
        } else if (c == 'D' || c == 'd') {
            csv = !csv; inhibit();
            if (csv) Serial.println("timestamp_ms,ax,ay,az,gx,gy,gz,pressure");
            else Serial.println("CSV mode off; release grip to rearm.");
        }
    }
}
void diagnostic(uint32_t now) {
    if (csv || !Serial || now - lastDiagnostic < GF::diagnosticMs) return;
    lastDiagnostic = now;
    Serial.print("IMU="); Serial.print(imuReady ? (stale ? "STALE" : "OK") : "FAIL");
    Serial.print(" WiFi="); Serial.print(networkReady() ? "OK" : "OFF");

    // Serial.print(" WiFiStatus=");
    // Serial.print((int)WiFi.status());

    // Serial.print(" LocalIP=");
    // Serial.print(WiFi.localIP());

    Serial.print(" HAPTIC="); Serial.print(hapticStatus());
    Serial.print(" OUTPUT="); Serial.print(outputModeName());
    Serial.print(" ADC="); Serial.print(lastRawPressure());
    Serial.print(" FSR="); Serial.print(sample.pressure, 3);
    Serial.print(" ax="); Serial.print(sample.ax, 3);
    Serial.print(" phase="); Serial.print(statusPhase() ? statusPhase() : "WAITING");
    Serial.print(" ready="); Serial.print(gameReady && !csv);
    Serial.print(" samples="); Serial.print(validSamples);
    Serial.print(" sent="); Serial.print(sentPackets);
    Serial.print(" missed="); Serial.println(missingSamples);
}
}
void controllerSetup() {
    Serial.begin(115200);
    initializeFeedback(); initializeCalibration();
    imuReady = initializeSensors(); initializeNetwork();
    Serial.println("GestureForge: C=calibrate, X=cancel, D=toggle CSV, T=RGB test, H=haptic test, A=audio, V=haptic");
}
void controllerLoop() {
    uint32_t now = millis();
    if (hapticTest) {
        // Offline diagnostic only. Each ROM effect ends without further commands.
        serviceHaptic(now);
        const uint32_t elapsed = now - testStarted;
        if (!hapticReady() || elapsed >= GF::hapticTestMs) {
            stopFeedback(); hapticTest = false; inhibit();
            Serial.print("Haptic test ended; HAPTIC="); Serial.println(hapticStatus());
            return;
        }
        if (hapticTestStep < 4 && elapsed >= 1000u * hapticTestStep) {
            const HapticPattern patterns[] = {HapticPattern::MOVEMENT, HapticPattern::LIGHT,
                HapticPattern::STRONG, HapticPattern::COMBINED};
            const char* names[] = {"MOVEMENT", "LIGHT", "STRONG", "COMBINED"};
            Serial.println(names[hapticTestStep]);
            playHaptic(now, patterns[hapticTestStep++]);
        }
        return;
    }
    if (feedbackTest) {
        // Avoid network/IMU/serial work during the manual feedback test.
        const uint32_t elapsed = now - testStarted;
        updateFeedbackTest(now, elapsed);
        if (elapsed < GF::feedbackTestMs) return;
        stopFeedback(); feedbackTest = false;
        inhibit();
        return;
    }
    serialCommands();
    if (feedbackTest || hapticTest) return;
    if (!imuReady && now - lastImuRetry >= 2000) {
        lastImuRetry = now; imuReady = initializeSensors();
    }
    if (imuReady && now - lastFresh > GF::sensorGapMs && !stale) {
        stale = true; inhibit();
        if (mode == Mode::CALIBRATING) failCalibration("INSUFFICIENT_SAMPLES");
    }
    if (imuReady && now - lastAttempt >= GF::sampleMs) {
        lastAttempt = now; // skip missed intervals; no catch-up replay
        SensorData data{};
        if (readSensors(data)) processSample(data); else ++missingSamples;
    }
    updateFeedback(millis(), feedbackMode());
    // Association may block, so keep the motor inactive before reconnecting.
    if (!networkReady()) stopFeedback();
    serviceNetwork(millis());
    const bool online = networkReady();
    if (online != wasOnline) {
        inhibit();
        if (mode == Mode::CALIBRATING) failCalibration("INSUFFICIENT_SAMPLES");
        wasOnline = online;
    }
    if (calibrationRequested()) startCalibration();
    diagnostic(millis());
}
