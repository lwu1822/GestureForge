// AI-implemented file by OpenAI Codex for GestureForge.
#include "recognition.h"

#include <cmath>
#include <cstdint>

namespace {

constexpr uint32_t settleMs = 3000;
constexpr uint32_t captureMs = 1500;
constexpr uint32_t minCaptureSpanMs = 750;
constexpr uint32_t maxCaptureGapMs = 150;
constexpr uint32_t minCaptureSamples = 12;
constexpr float maxHoldRotation = 20.0f;  // degrees per second
constexpr float maxTiltDeviation = 3.0f;  // degrees
constexpr float maxPressureDeviation = 0.035f;
constexpr float maxSqueezeDeviation = 0.060f;
constexpr float minTiltSeparation = 8.0f;  // degrees from neutral
constexpr float minPressureSeparation = 0.04f;
constexpr float radiansToDegrees = 57.2957795f;

constexpr uint32_t nominalSampleMs = 20;
constexpr uint32_t maxRecognitionGapMs = 150;
constexpr uint32_t debounceMs = 60;
constexpr float filterTimeConstantMs = 35.0f;
constexpr float motionEnter = 0.50f;
constexpr float motionExit = 0.35f;
constexpr float lightSqueezeEnter = 0.40f;
constexpr float strongSqueezeEnter = 0.60f; // Fraction of the gap between two levels.
constexpr float squeezeExit = 0.35f;

struct SampleClock {
    bool started = false;
    uint32_t previous = 0;

    bool advance(uint32_t now, uint32_t& elapsed) {
        elapsed = started ? now - previous : 0;
        // Subtraction preserves millis() rollover. The upper half of the
        // range represents an old sample, assuming updates within 2^31 ms.
        if (started && (elapsed == 0 || elapsed >= 0x80000000u)) {
            return false;
        }
        started = true;
        previous = now;
        return true;
    }
};

// Welford's algorithm tracks the mean and variance without storing samples.
struct RunningStats {
    uint32_t count = 0;
    float mean = 0;
    float squaredDifferences = 0;

    void add(float value) {
        ++count;
        const float delta = value - mean;
        mean += delta / count;
        squaredDifferences += delta * (value - mean);
    }

    bool spreadExceeds(float maxDeviation) const {
        return squaredDifferences > count * maxDeviation * maxDeviation;
    }
};

struct PoseCapture {
    RunningStats tilt;
    RunningStats pressure;
    uint32_t firstSample = 0;
    uint32_t lastSample = 0;

    void add(uint32_t now, float tiltDegrees, float pressureReading) {
        if (tilt.count == 0 || now - lastSample > maxCaptureGapMs) {
            *this = PoseCapture{};
            firstSample = now;
        }
        lastSample = now;
        tilt.add(tiltDegrees);
        pressure.add(pressureReading);
    }

    bool hasEnoughSamples() const {
        return tilt.count >= minCaptureSamples && lastSample - firstSample >= minCaptureSpanMs;
    }
};

struct Calibration {
    CalibrationStatus status{CalibrationPhase::NEUTRAL, CalibrationError::NONE};
    SampleClock clock;
    uint32_t phaseStartedAt = 0;
    PoseCapture capture;
    float neutralTilt = 0;
    float leftDelta = 0;
    float rightDelta = 0;
    float restPressure = 0;
    float lightPressure = 0;
    float strongPressure = 0;
};

template <typename State>
struct DebouncedState {
    State current{};
    State candidate{};
    uint32_t candidateSince = 0;

    State update(State next, uint32_t now) {
        if (next != candidate) {
            candidate = next;
            candidateSince = now;
        } else if (now - candidateSince >= debounceMs) {
            current = candidate;
        }
        return current;
    }
};

struct Recognition {
    SampleClock clock;
    DebouncedState<Motion> motion;
    DebouncedState<Squeeze> squeeze;
    GestureResult result{};

    void resetMotion() {
        motion = {};
        result.tilt = 0;
        result.motion = Motion::NEUTRAL;
    }

    void resetSqueeze() {
        squeeze = {};
        result.pressure = 0;
        result.squeeze = Squeeze::NONE;
    }
};

Calibration calibration;
Recognition recognition;

float clamp(float value, float lower, float upper) {
    if (value < lower) {
        return lower;
    }
    if (value > upper) {
        return upper;
    }
    return value;
}

bool validPressure(float pressure) {
    return pressure >= 0 && pressure <= 1;
}

bool measureTilt(const SensorData& data, float minG, float maxG, float& degrees) {
    const float yzSquared = data.ay * data.ay + data.az * data.az;
    const float normSquared = data.ax * data.ax + yzSquared;
    if (!(normSquared >= minG * minG && normSquared <= maxG * maxG)) {
        return false;
    }
    // Project gravity onto the controller's left/right axis.
    degrees = std::atan2(data.ax, std::sqrt(yzSquared)) * radiansToDegrees;
    return true;
}

bool holdingStill(const SensorData& data) {
    const float rotationSquared = data.gx * data.gx + data.gy * data.gy + data.gz * data.gz;
    return rotationSquared <= maxHoldRotation * maxHoldRotation;
}

void failCalibration(CalibrationError error) {
    calibration.status = {CalibrationPhase::FAILED, error};
}

bool captureIsStable(CalibrationPhase phase,
                     const PoseCapture& capture) {
    if (phase == CalibrationPhase::NEUTRAL) {
        return !capture.tilt.spreadExceeds(maxTiltDeviation) &&
               !capture.pressure.spreadExceeds(maxPressureDeviation);
    }

    if (phase == CalibrationPhase::TILT_LEFT ||
        phase == CalibrationPhase::TILT_RIGHT) {
        return !capture.tilt.spreadExceeds(maxTiltDeviation);
    }

    return !capture.pressure.spreadExceeds(maxSqueezeDeviation);
}

void finishPhase() {
    const PoseCapture& capture = calibration.capture;
    CalibrationPhase& phase = calibration.status.phase;
    if (!capture.hasEnoughSamples()) {
        failCalibration(CalibrationError::INSUFFICIENT_SAMPLES);
        return;
    }
    if (!captureIsStable(phase, capture)) {
        failCalibration(CalibrationError::UNSTABLE_HOLD);
        return;
    }

    switch (phase) {
        case CalibrationPhase::NEUTRAL:
            calibration.neutralTilt = capture.tilt.mean;
            calibration.restPressure = capture.pressure.mean;
            phase = CalibrationPhase::TILT_LEFT;
            break;
        case CalibrationPhase::TILT_LEFT:
            calibration.leftDelta = capture.tilt.mean - calibration.neutralTilt;
            phase = CalibrationPhase::TILT_RIGHT;
            break;
        case CalibrationPhase::TILT_RIGHT:
            calibration.rightDelta = capture.tilt.mean - calibration.neutralTilt;
            if (std::fabs(calibration.leftDelta) < minTiltSeparation ||
                std::fabs(calibration.rightDelta) < minTiltSeparation ||
                calibration.leftDelta * calibration.rightDelta >= 0) {
                failCalibration(CalibrationError::INVALID_TILT_RANGE);
                return;
            }
            phase = CalibrationPhase::LIGHT_SQUEEZE;
            break;
        case CalibrationPhase::LIGHT_SQUEEZE:
            calibration.lightPressure = capture.pressure.mean;
            if (calibration.lightPressure - calibration.restPressure < minPressureSeparation) {
                failCalibration(CalibrationError::INVALID_PRESSURE_RANGE);
                return;
            }
            phase = CalibrationPhase::STRONG_SQUEEZE;
            break;
        case CalibrationPhase::STRONG_SQUEEZE:
            calibration.strongPressure = capture.pressure.mean;
            if (calibration.strongPressure - calibration.lightPressure < minPressureSeparation) {
                failCalibration(CalibrationError::INVALID_PRESSURE_RANGE);
                return;
            }
            phase = CalibrationPhase::COMPLETE;
            break;
        case CalibrationPhase::COMPLETE:
        case CalibrationPhase::FAILED:
            break;
    }
}

Motion classifyMotion(float tilt, Motion previous) {
    if (tilt <= -motionEnter || (previous == Motion::LEFT && tilt < -motionExit)) {
        return Motion::LEFT;
    }
    if (tilt >= motionEnter || (previous == Motion::RIGHT && tilt > motionExit)) {
        return Motion::RIGHT;
    }
    return Motion::NEUTRAL;
}

Squeeze classifySqueeze(float pressure,
                        float lightLevel,
                        Squeeze previous) {
    const float strongGap = 1.0f - lightLevel;

    if (pressure >= lightLevel + strongGap * strongSqueezeEnter ||
        (previous == Squeeze::STRONG &&
         pressure > lightLevel + strongGap * squeezeExit)) {
        return Squeeze::STRONG;
    }

    if (pressure >= lightLevel * lightSqueezeEnter ||
        (previous != Squeeze::NONE &&
         pressure > lightLevel * squeezeExit)) {
        return Squeeze::LIGHT;
    }

    return Squeeze::NONE;
}

}  // namespace

void initializeCalibration() {
    calibration = Calibration{};
    recognition = Recognition{};
}

void updateCalibration(SensorData data) {
    if (isCalibrationComplete() || calibration.status.phase == CalibrationPhase::FAILED) {
        return;
    }

    const uint32_t now = static_cast<uint32_t>(data.timestamp);
    uint32_t elapsed;
    if (!calibration.clock.advance(now, elapsed)) {
        return;
    }
    if (elapsed == 0) {
        calibration.phaseStartedAt = now;
    }
    const uint32_t phaseElapsed = now - calibration.phaseStartedAt;
    if (phaseElapsed >= settleMs + captureMs) {
        finishPhase();
        calibration.capture = PoseCapture{};
        calibration.phaseStartedAt = now;
        return;
    }

    float tilt;
    if (phaseElapsed >= settleMs && validPressure(data.pressure) &&
        measureTilt(data, 0.8f, 1.2f, tilt) && holdingStill(data)) {
        calibration.capture.add(now, tilt, data.pressure);
    }
}

GestureResult recognizeGesture(SensorData data) {
    if (!isCalibrationComplete()) {
        return {};
    }

    const uint32_t now = static_cast<uint32_t>(data.timestamp);
    uint32_t elapsed;
    if (!recognition.clock.advance(now, elapsed)) {
        return recognition.result;
    }
    if (elapsed > maxRecognitionGapMs) {
        recognition.resetMotion();
        recognition.resetSqueeze();
        elapsed = 0;
    }
    const float interval = elapsed == 0 ? nominalSampleMs : elapsed;
    const float weight = interval / (filterTimeConstantMs + interval);
    GestureResult& result = recognition.result;

    float tilt;
    if (measureTilt(data, 0.5f, 1.5f, tilt)) {
        const float offset = tilt - calibration.neutralTilt;
        const float normalized = offset * calibration.rightDelta >= 0
            ? offset / calibration.rightDelta : -offset / calibration.leftDelta;
        result.tilt += weight * (clamp(normalized, -1, 1) - result.tilt);
        const Motion nextMotion = classifyMotion(result.tilt, recognition.motion.current);
        result.motion = recognition.motion.update(nextMotion, now);
    } else {
        recognition.resetMotion();
    }

    if (validPressure(data.pressure)) {
        const float range = calibration.strongPressure - calibration.restPressure;
        const float normalized = (data.pressure - calibration.restPressure) / range;
        const float lightLevel = (calibration.lightPressure - calibration.restPressure) / range;
        result.pressure += weight * (clamp(normalized, 0, 1) - result.pressure);
        const Squeeze nextSqueeze = classifySqueeze(result.pressure, lightLevel, recognition.squeeze.current);
        result.squeeze = recognition.squeeze.update(nextSqueeze, now);
    } else {
        recognition.resetSqueeze();
    }

    return result;
}

bool isCalibrationComplete() {
    return calibration.status.phase == CalibrationPhase::COMPLETE;
}

CalibrationStatus getCalibrationStatus() {
    return calibration.status;
}
