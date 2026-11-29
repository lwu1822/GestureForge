// AI-implemented file by OpenAI Codex for GestureForge.
#ifndef GESTUREFORGE_SENSOR_DATA_H
#define GESTUREFORGE_SENSOR_DATA_H

struct SensorData {
    float ax, ay, az;          // Acceleration in g, including gravity.
    float gx, gy, gz;          // Angular velocity in degrees per second.
    float pressure;            // FSR reading in [0, 1], increasing with force.
    unsigned long timestamp;   // Monotonic milliseconds from millis().
};

#endif
