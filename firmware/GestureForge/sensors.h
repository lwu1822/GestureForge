#pragma once
#include <stdint.h>
#include "sensor_data.h"
bool initializeSensors();
bool readSensors(SensorData& data);
uint16_t lastRawPressure();
