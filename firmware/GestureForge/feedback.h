#pragma once
#include <stdint.h>
#include "recognition.h"
enum class FeedbackMode { OFFLINE, WAITING, CALIBRATING, READY, ERROR };
void initializeFeedback();
void updateFeedback(uint32_t now, FeedbackMode mode);
void pulseFeedback(uint32_t now, Squeeze kind);
void stopFeedback();
void updateFeedbackTest(uint32_t now, uint32_t elapsed);
// All motor playback uses finite DRV2605L ROM sequences (not D6/RTP).
enum class HapticPattern { MOVEMENT, LIGHT, STRONG, COMBINED };
void playHaptic(uint32_t now, HapticPattern pattern);
// Audio uses the existing Wi-Fi link and computer speakers; no extra GPIO.
enum class OutputMode { HAPTIC, AUDIO };
void setOutputMode(OutputMode mode);
OutputMode outputMode();
const char* outputModeName();
void playFeedback(uint32_t now, HapticPattern pattern);
uint32_t feedbackEventId();
uint32_t feedbackEventMs();
const char* feedbackEventName();
void serviceHaptic(uint32_t now);
bool hapticReady();
const char* hapticStatus();
