#include "feedback.h"
#include "config.h"
namespace {
uint32_t pulseStart = 0;
uint16_t pulseLength = 0;
void setMotor(bool active) {
    if (GF::motorEnabled) digitalWrite(GF::motorPin, active == GF::motorActiveHigh ? HIGH : LOW);
}
void setLed(bool active) {
    digitalWrite(LED_BUILTIN, active ? HIGH : LOW);
    if (GF::externalLedEnabled) digitalWrite(GF::ledPin, active ? HIGH : LOW);
}
}
void initializeFeedback() {
    pinMode(LED_BUILTIN, OUTPUT);
    if (GF::externalLedEnabled) {
        digitalWrite(GF::ledPin, LOW); pinMode(GF::ledPin, OUTPUT);
    }
    if (GF::motorEnabled) {
        // Set inactive output latch before changing direction.
        digitalWrite(GF::motorPin, GF::motorActiveHigh ? LOW : HIGH);
        pinMode(GF::motorPin, OUTPUT);
    }
    setLed(false); setMotor(false);
}
void stopFeedback() { pulseLength = 0; setMotor(false); }
void pulseFeedback(uint32_t now, Squeeze kind) {
    if (kind == Squeeze::NONE) return;
    pulseStart = now;
    pulseLength = kind == Squeeze::STRONG ? 180 : 80;
    setMotor(true);
}
void updateFeedback(uint32_t now, FeedbackMode mode) {
    if (mode != FeedbackMode::READY) stopFeedback();
    if (pulseLength && static_cast<uint32_t>(now - pulseStart) >= pulseLength) stopFeedback();
    bool active = false;
    switch (mode) {
        case FeedbackMode::OFFLINE: active = now % 1000 < 100; break;
        case FeedbackMode::WAITING: active = now % 1000 < 500; break;
        case FeedbackMode::CALIBRATING: active = now % 300 < 150; break;
        case FeedbackMode::READY: active = pulseLength == 0; break;
        case FeedbackMode::ERROR: active = now % 1000 < 100 || (now % 1000 >= 200 && now % 1000 < 300); break;
    }
    setLed(active);
}
