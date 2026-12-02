#pragma once
#include <stdint.h>
#include "recognition.h"
void initializeNetwork();
void serviceNetwork(uint32_t now);
bool networkReady();
bool calibrationRequested();
bool sendState(uint32_t timestamp, const GestureResult& result, bool calibrated,
               const char* phase, const char* error);
