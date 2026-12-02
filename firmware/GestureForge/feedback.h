#pragma once
#include <stdint.h>
#include "recognition.h"
enum class FeedbackMode { OFFLINE, WAITING, CALIBRATING, READY, ERROR };
void initializeFeedback();
void updateFeedback(uint32_t now, FeedbackMode mode);
void pulseFeedback(uint32_t now, Squeeze kind);
void stopFeedback();
void updateFeedbackTest(uint32_t now, uint32_t elapsed);
