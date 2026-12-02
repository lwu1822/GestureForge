#pragma once
#include <Arduino.h>
namespace GF {
constexpr uint8_t fsrPin = A0;
constexpr uint8_t ledRedPin = 5;   // Each RGB channel uses its own resistor
constexpr uint8_t ledGreenPin = 9;
constexpr uint8_t ledBluePin = 10;
constexpr bool externalLedEnabled = true; // Common-cathode RGB, active HIGH
constexpr uint32_t feedbackTestMs = 2200;
constexpr bool motorEnabled = false;
// Enable only after verifying stable I2C, motor ratings and supply capacity.
constexpr uint8_t hapticAddress = 0x5A;
constexpr uint8_t hapticLibrary = 2; // ERM library B, provisional for this motor
constexpr uint8_t hapticClamp = 115; // 115 * 21.59 mV = 2.48 V full-scale average (ERM open loop)
constexpr uint32_t hapticTestMs = 4200;
constexpr bool invertFsr = false; // FSR from 3.3V to A0, resistor from A0 to GND
constexpr uint16_t adcMax = 4095;
constexpr uint32_t sampleMs = 20;
constexpr uint32_t sensorGapMs = 150;
constexpr uint32_t wifiRetryMs = 20000;
constexpr uint32_t wifiPollMs = 250;
constexpr uint32_t wifiConnectTimeoutMs = 15000;
constexpr uint16_t localPort = 5006;
constexpr uint16_t serverPort = 4210;
constexpr uint16_t maxPacket = 512;
constexpr uint32_t diagnosticMs = 500;
}
