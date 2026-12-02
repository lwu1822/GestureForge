#include "feedback.h"
#include "config.h"
namespace {
uint32_t pulseStart = 0;
uint16_t pulseLength = 0;
void setMotor(bool active) {
    if (GF::motorEnabled) digitalWrite(GF::motorPin, active == GF::motorActiveHigh ? HIGH : LOW);
}
void setRgb(bool red, bool green, bool blue) {
    digitalWrite(LED_BUILTIN, (red || green || blue) ? HIGH : LOW);
    if (!GF::externalLedEnabled) return;
    digitalWrite(GF::ledRedPin, red ? HIGH : LOW);
    digitalWrite(GF::ledGreenPin, green ? HIGH : LOW);
    digitalWrite(GF::ledBluePin, blue ? HIGH : LOW);
}
void initializeOutput(uint8_t pin) {
    digitalWrite(pin, LOW);
    pinMode(pin, OUTPUT);
}
void expirePulse(uint32_t now) {
    if (pulseLength && static_cast<uint32_t>(now - pulseStart) >= pulseLength) stopFeedback();
}
}
void initializeFeedback() {
    pinMode(LED_BUILTIN, OUTPUT);
    if (GF::externalLedEnabled) {
        initializeOutput(GF::ledRedPin);
        initializeOutput(GF::ledGreenPin);
        initializeOutput(GF::ledBluePin);
    }
    if (GF::motorEnabled) {
        // Set inactive output latch before changing direction.
        digitalWrite(GF::motorPin, GF::motorActiveHigh ? LOW : HIGH);
        pinMode(GF::motorPin, OUTPUT);
    }
    setRgb(false, false, false); stopFeedback();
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
    expirePulse(now);
    switch (mode) {
        case FeedbackMode::OFFLINE: setRgb(true, false, false); break;
        case FeedbackMode::WAITING: setRgb(true, true, false); break;
        case FeedbackMode::CALIBRATING: {
            const bool on = now % 500 < 250;
            setRgb(on, on, false); break;
        }
        case FeedbackMode::READY: setRgb(false, true, false); break;
        case FeedbackMode::ERROR: {
            const bool on = now % 1000 < 100 || (now % 1000 >= 200 && now % 1000 < 300);
            setRgb(on, false, false); break;
        }
    }
}
void updateFeedbackTest(uint32_t now, uint32_t elapsed) {
    // Manual test only: retain the original 80 ms motor pulse limit.
    expirePulse(now);
    if (elapsed < 500u) setRgb(true, false, false);
    else if (elapsed < 1000u) setRgb(true, true, false);
    else if (elapsed < 1500u) setRgb(false, true, false);
    else if (elapsed < 2000u) setRgb(false, false, true);
    else setRgb(false, false, false);
}
