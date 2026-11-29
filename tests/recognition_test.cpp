// AI-implemented file by OpenAI Codex for GestureForge.
#include "recognition.h"

#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <type_traits>

namespace {

static_assert(std::is_same<decltype(&initializeCalibration), void (*)()>::value,
              "initializeCalibration must keep the Interface 2 signature");
static_assert(std::is_same<decltype(&updateCalibration), void (*)(SensorData)>::value,
              "updateCalibration must keep the Interface 2 signature");
static_assert(std::is_same<decltype(&recognizeGesture), GestureResult (*)(SensorData)>::value,
              "recognizeGesture must keep the Interface 2 signature");
static_assert(std::is_same<decltype(&isCalibrationComplete), bool (*)()>::value,
              "isCalibrationComplete must keep the Interface 2 signature");

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            std::cerr << __FILE__ << ':' << __LINE__ << ": " << #condition << '\n'; \
            std::exit(EXIT_FAILURE); \
        } \
    } while (false)

constexpr uint32_t samplePeriodMs = 20;
constexpr uint32_t setupMs = 1200;
constexpr uint32_t phaseLengthMs = 2200;

struct Player {
    float neutral, left, right;
    float rest, light, strong;
};

constexpr Player referencePlayer{0, -30, 30, 0.12f, 0.32f, 0.70f};
constexpr Player lightGrip{8, -9, 27, 0.07f, 0.15f, 0.26f};
constexpr Player firmGrip{-12, -42, 6, 0.24f, 0.52f, 0.93f};
constexpr Player flippedAxis{3, 28, -22, 0.12f, 0.32f, 0.70f};

SensorData sample(float tilt, float pressure, uint32_t timestamp) {
    const float radians = tilt * 0.01745329252f;
    return {std::sin(radians), 0, std::cos(radians), 0, 0, 0, pressure, timestamp};
}

void capture(CalibrationPhase phase, float tilt, float pressure, uint32_t& now) {
    CHECK(getCalibrationStatus().phase == phase);
    for (uint32_t elapsed = 0; elapsed < phaseLengthMs; elapsed += samplePeriodMs) {
        const float noise = elapsed % (2 * samplePeriodMs) == 0 ? 0.5f : -0.5f;
        // During setup, deliberately send readings that should be excluded.
        const float readingTilt = elapsed < setupMs ? 60 : tilt + noise;
        const float readingPressure = elapsed < setupMs ? 0.95f : pressure + noise * 0.01f;
        updateCalibration(sample(readingTilt, readingPressure, now + elapsed));
    }
    now += phaseLengthMs;
    updateCalibration(sample(tilt, pressure, now));
}

uint32_t calibrate(const Player& player, uint32_t now = 0) {
    initializeCalibration();
    CHECK(!isCalibrationComplete());
    capture(CalibrationPhase::NEUTRAL, player.neutral, player.rest, now);
    capture(CalibrationPhase::TILT_LEFT, player.left, player.rest, now);
    capture(CalibrationPhase::TILT_RIGHT, player.right, player.rest, now);
    capture(CalibrationPhase::LIGHT_SQUEEZE, player.neutral, player.light, now);
    capture(CalibrationPhase::STRONG_SQUEEZE, player.neutral, player.strong, now);
    CHECK(isCalibrationComplete());
    CHECK(getCalibrationStatus().phase == CalibrationPhase::COMPLETE);
    CHECK(getCalibrationStatus().error == CalibrationError::NONE);
    return now;
}

GestureResult tick(float tilt, float pressure, uint32_t& now, uint32_t period = samplePeriodMs) {
    now += period;
    return recognizeGesture(sample(tilt, pressure, now));
}

GestureResult hold(float tilt, float pressure, uint32_t& now) {
    for (int index = 0; index < 14; ++index) {
        tick(tilt, pressure, now);
    }
    return tick(tilt, pressure, now);
}

void checkQuiet(GestureResult reading) {
    CHECK(reading.motion == Motion::NEUTRAL);
    CHECK(reading.squeeze == Squeeze::NONE);
}

void checkCalibrationFailure(CalibrationError error) {
    CHECK(!isCalibrationComplete());
    CHECK(getCalibrationStatus().phase == CalibrationPhase::FAILED);
    CHECK(getCalibrationStatus().error == error);
    checkQuiet(recognizeGesture(sample(-45, 1, 50000)));
}

void testClassification() {
    for (const Player& player : {referencePlayer, lightGrip, firmGrip, flippedAxis}) {
        uint32_t now = calibrate(player);
        const GestureResult rest = hold(player.neutral, player.rest, now);
        checkQuiet(rest);
        CHECK(std::fabs(rest.tilt) < 0.02f && rest.pressure < 0.02f);

        const GestureResult left = hold(player.left, player.light, now);
        CHECK(left.motion == Motion::LEFT && left.squeeze == Squeeze::LIGHT);
        CHECK(left.tilt < -0.95f && left.tilt >= -1);
        CHECK(std::fabs(left.pressure - (player.light - player.rest) /
                        (player.strong - player.rest)) < 0.02f);

        const GestureResult right = hold(player.right, player.strong, now);
        CHECK(right.motion == Motion::RIGHT && right.squeeze == Squeeze::STRONG);
        CHECK(right.tilt > 0.95f && right.tilt <= 1);
        CHECK(right.pressure > 0.95f && right.pressure <= 1);

        const GestureResult downgraded = hold(player.right, player.light, now);
        CHECK(downgraded.motion == Motion::RIGHT && downgraded.squeeze == Squeeze::LIGHT);
        checkQuiet(hold(player.neutral, player.rest, now));
    }
}

void testInvalidCalibration() {
    uint32_t now = 0;
    initializeCalibration();
    checkQuiet(recognizeGesture(sample(-40, 0.9f, 0)));
    for (uint32_t elapsed = 0; elapsed <= phaseLengthMs; elapsed += samplePeriodMs) {
        SensorData moving = sample(0, 0.1f, elapsed);
        moving.gz = 80;
        updateCalibration(moving);
    }
    checkCalibrationFailure(CalibrationError::INSUFFICIENT_SAMPLES);
    updateCalibration(sample(0, 0.1f, 10000));
    CHECK(getCalibrationStatus().phase == CalibrationPhase::FAILED);

    initializeCalibration();
    updateCalibration(sample(0, 0.1f, 0));
    for (int index = 0; index < 50; ++index) {
        updateCalibration(sample(0, 0.1f, setupMs));
    }
    updateCalibration(sample(0, 0.1f, phaseLengthMs));
    checkCalibrationFailure(CalibrationError::INSUFFICIENT_SAMPLES);

    initializeCalibration();
    updateCalibration(sample(0, 0.1f, 0));
    // Many valid samples in two short bursts are insufficient for a steady hold.
    for (uint32_t elapsed = setupMs; elapsed < phaseLengthMs; elapsed += samplePeriodMs) {
        if (elapsed < 1500 || elapsed >= 1840) {
            updateCalibration(sample(0, 0.1f, elapsed));
        }
    }
    updateCalibration(sample(0, 0.1f, phaseLengthMs));
    checkCalibrationFailure(CalibrationError::INSUFFICIENT_SAMPLES);

    initializeCalibration();
    for (uint32_t elapsed = 0; elapsed <= phaseLengthMs; elapsed += samplePeriodMs) {
        const float tilt = elapsed % (2 * samplePeriodMs) == 0 ? 8 : -8;
        updateCalibration(sample(tilt, 0.1f, elapsed));
    }
    checkCalibrationFailure(CalibrationError::UNSTABLE_HOLD);

    initializeCalibration();
    capture(CalibrationPhase::NEUTRAL, 0, 0.1f, now);
    capture(CalibrationPhase::TILT_LEFT, -30, 0.1f, now);
    capture(CalibrationPhase::TILT_RIGHT, -15, 0.1f, now);
    checkCalibrationFailure(CalibrationError::INVALID_TILT_RANGE);

    initializeCalibration();
    capture(CalibrationPhase::NEUTRAL, 0, 0.1f, now);
    capture(CalibrationPhase::TILT_LEFT, -30, 0.1f, now);
    capture(CalibrationPhase::TILT_RIGHT, 30, 0.1f, now);
    capture(CalibrationPhase::LIGHT_SQUEEZE, 0, 0.2f, now);
    capture(CalibrationPhase::STRONG_SQUEEZE, 0, 0.22f, now);
    checkCalibrationFailure(CalibrationError::INVALID_PRESSURE_RANGE);

    now = calibrate(referencePlayer, now);
    updateCalibration(sample(50, 1, now + 10000));
    CHECK(isCalibrationComplete());
    initializeCalibration();
    CHECK(getCalibrationStatus().phase == CalibrationPhase::NEUTRAL);
    CHECK(getCalibrationStatus().error == CalibrationError::NONE);
    checkQuiet(recognizeGesture(sample(-40, 0.9f, now)));
}

void testDebounceAndHysteresis() {
    uint32_t now = calibrate(referencePlayer);
    checkQuiet(hold(0, 0.12f, now));
    checkQuiet(tick(-60, 1, now));
    for (int index = 0; index < 10; ++index) {
        checkQuiet(tick(0, 0.12f, now));
    }
    CHECK(hold(-30, 0.70f, now).squeeze == Squeeze::STRONG);
    GestureResult nearThreshold = hold(-13, 0.49f, now);
    CHECK(nearThreshold.motion == Motion::LEFT && nearThreshold.squeeze == Squeeze::STRONG);
    checkQuiet(hold(0, 0.12f, now));
    checkQuiet(hold(-13, 0.20f, now));

    // A slower sensor cadence still uses elapsed time to confirm a gesture.
    checkQuiet(tick(0, 0.12f, now, 50));
    checkQuiet(tick(30, 0.32f, now, 50));
    checkQuiet(tick(30, 0.32f, now, 50));
    const GestureResult confirmed = tick(30, 0.32f, now, 50);
    CHECK(confirmed.motion == Motion::RIGHT && confirmed.squeeze == Squeeze::LIGHT);
}

void testTimingAndInvalidReadings() {
    uint32_t now = calibrate(referencePlayer, UINT32_MAX - 11050);
    CHECK(hold(30, 0.70f, now).motion == Motion::RIGHT);
    CHECK(now < 300);
    GestureResult result = recognizeGesture(sample(-30, 0.12f, now - 20));
    CHECK(result.motion == Motion::RIGHT && result.squeeze == Squeeze::STRONG);
    result = recognizeGesture(sample(-30, 0.12f, now));
    CHECK(result.motion == Motion::RIGHT && result.squeeze == Squeeze::STRONG);

    const float nan = std::numeric_limits<float>::quiet_NaN();
    result = tick(30, nan, now);
    CHECK(result.motion == Motion::RIGHT && result.squeeze == Squeeze::NONE);
    CHECK(result.pressure == 0);
    CHECK(hold(30, 0.70f, now).squeeze == Squeeze::STRONG);
    result = tick(nan, 0.70f, now);
    CHECK(result.motion == Motion::NEUTRAL && result.squeeze == Squeeze::STRONG);
    CHECK(result.tilt == 0);
    result = tick(30, 0.70f, now, 500);
    checkQuiet(result);
    CHECK(hold(30, 0.70f, now).squeeze == Squeeze::STRONG);
}

struct Trial {
    float tilt;
    float pressure;
    Motion motion;
    Squeeze squeeze;
};

struct Evaluation {
    int correct = 0;
    int trials = 0;
    int activeIdleSamples = 0;
    int idleSamples = 0;
    int detected = 0;
    uint32_t latencySum = 0;
    uint32_t maxLatency = 0;
};

float nextNoise(uint32_t& seed) {
    seed = seed * 1664525u + 1013904223u;
    return static_cast<float>(seed >> 24) / 127.5f - 1;
}

Evaluation evaluate(const Player& player, const Player& calibrationProfile) {
    const Trial trials[] = {
        {player.left, player.rest, Motion::LEFT, Squeeze::NONE},
        {player.right, player.rest, Motion::RIGHT, Squeeze::NONE},
        {player.neutral, player.light, Motion::NEUTRAL, Squeeze::LIGHT},
        {player.neutral, player.strong, Motion::NEUTRAL, Squeeze::STRONG}
    };
    constexpr uint32_t holdMs = 300;
    uint32_t now = calibrate(calibrationProfile);
    uint32_t seed = 119;  // Both sets of thresholds see identical noise.
    Evaluation evaluation;
    for (int repetition = 0; repetition < 10; ++repetition) {
        for (const Trial& trial : trials) {
            hold(player.neutral, player.rest, now);
            for (uint32_t elapsed = 0; elapsed < holdMs; elapsed += samplePeriodMs) {
                const float tilt = player.neutral + nextNoise(seed) * 3;
                const float pressure = player.rest + nextNoise(seed) * 0.02f;
                const GestureResult result = tick(tilt, pressure, now);
                ++evaluation.idleSamples;
                if (result.motion != Motion::NEUTRAL || result.squeeze != Squeeze::NONE) {
                    ++evaluation.activeIdleSamples;
                }
            }

            bool detected = false;
            bool correct = false;
            for (uint32_t elapsed = 0; elapsed < holdMs; elapsed += samplePeriodMs) {
                const float tilt = trial.tilt + nextNoise(seed) * 3;
                const float pressure = trial.pressure + nextNoise(seed) * 0.02f;
                const GestureResult result = tick(tilt, pressure, now);
                correct = result.motion == trial.motion && result.squeeze == trial.squeeze;
                if (correct && !detected) {
                    detected = true;
                    ++evaluation.detected;
                    evaluation.latencySum += elapsed;
                    if (elapsed > evaluation.maxLatency) {
                        evaluation.maxLatency = elapsed;
                    }
                }
            }
            ++evaluation.trials;
            evaluation.correct += correct;
        }
    }
    return evaluation;
}

void printEvaluation(const char* player, const char* thresholds, const Evaluation& evaluation) {
    std::cout << player << " / " << thresholds
              << " | correct " << evaluation.correct << '/' << evaluation.trials
              << " | idle activations " << evaluation.activeIdleSamples << '/'
              << evaluation.idleSamples;
    if (evaluation.detected > 0) {
        std::cout << " | latency avg "
                  << static_cast<double>(evaluation.latencySum) / evaluation.detected
                  << " ms, max " << evaluation.maxLatency << " ms"
                  << " (" << evaluation.detected << " detections)";
    }
    std::cout << '\n';
}

void testSyntheticEvaluation() {
    const Player players[] = {lightGrip, firmGrip};
    const char* names[] = {"Light grip", "Firm grip"};
    for (int index = 0; index < 2; ++index) {
        const Evaluation fixed = evaluate(players[index], referencePlayer);
        const Evaluation personalized = evaluate(players[index], players[index]);
        CHECK(personalized.correct == personalized.trials);
        CHECK(personalized.activeIdleSamples == 0);
        CHECK(personalized.detected == personalized.trials);
        CHECK(personalized.maxLatency <= 120);
        printEvaluation(names[index], "fixed", fixed);
        printEvaluation(names[index], "personalized", personalized);
    }
}

}  // namespace

int main() {
    testClassification();
    testInvalidCalibration();
    testDebounceAndHysteresis();
    testTimingAndInvalidReadings();
    testSyntheticEvaluation();
    std::cout << "Interface 2 recognition tests passed\n";
}
