#include <Arduino.h>
#include <Arduino_LSM6DS3.h>
#include <cmath>
#include "config.h"
#include "sensors.h"
namespace { uint16_t rawPressure = 0; }
bool initializeSensors() {
    analogReadResolution(12);
    pinMode(GF::fsrPin, INPUT);
    return IMU.begin() != 0;
}
uint16_t lastRawPressure() { return rawPressure; }
bool readSensors(SensorData& data) {
    if (!IMU.accelerationAvailable() || !IMU.gyroscopeAvailable()) return false;
    SensorData next{};
    if (!IMU.readAcceleration(next.ax, next.ay, next.az)) return false;
    if (!IMU.readGyroscope(next.gx, next.gy, next.gz)) return false;
    int reading = analogRead(GF::fsrPin);
    if (reading < 0 || reading > GF::adcMax) return false;
    rawPressure = static_cast<uint16_t>(reading);
    next.pressure = static_cast<float>(rawPressure) / GF::adcMax;
    if (GF::invertFsr) next.pressure = 1.0f - next.pressure;
    if (!std::isfinite(next.ax) || !std::isfinite(next.ay) || !std::isfinite(next.az) ||
        !std::isfinite(next.gx) || !std::isfinite(next.gy) || !std::isfinite(next.gz)) return false;
    next.timestamp = millis();
    data = next;
    return true;
}
