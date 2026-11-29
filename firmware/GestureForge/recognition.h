// AI-implemented file by OpenAI Codex for GestureForge.
#ifndef GESTUREFORGE_RECOGNITION_H
#define GESTUREFORGE_RECOGNITION_H

#include "sensor_data.h"

enum class Motion { NEUTRAL, LEFT, RIGHT };
enum class Squeeze { NONE, LIGHT, STRONG };

struct GestureResult {
    float tilt;      // Filtered, calibrated tilt in [-1, 1] with left negative.
    float pressure;  // Filtered, calibrated pressure in [0, 1].
    Motion motion;
    Squeeze squeeze;
};

void initializeCalibration();
void updateCalibration(SensorData data);
GestureResult recognizeGesture(SensorData data);
bool isCalibrationComplete();

enum class CalibrationPhase {
    NEUTRAL,
    TILT_LEFT,
    TILT_RIGHT,
    LIGHT_SQUEEZE,
    STRONG_SQUEEZE,
    COMPLETE,
    FAILED
};

enum class CalibrationError {
    NONE,
    INSUFFICIENT_SAMPLES,
    UNSTABLE_HOLD,
    INVALID_TILT_RANGE,
    INVALID_PRESSURE_RANGE
};

struct CalibrationStatus {
    CalibrationPhase phase;
    CalibrationError error;
};

// Display the current pose during calibration or the reason a retry is needed.
CalibrationStatus getCalibrationStatus();

#endif
