#include "feedback.h"
#include "config.h"
#include <Wire.h>

namespace {
// DRV2605L registers, TI SLOS854D, sections 8.5/8.6.
constexpr uint8_t STATUS=0x00, MODE=0x01, LIBRARY=0x03, SEQ=0x04,
                  GO=0x0C, CLAMP=0x17, FEEDBACK=0x1A, CONTROL3=0x1D;
bool ready = false, playing = false, fault = false;
uint32_t started = 0, lastPoll = 0;
OutputMode selectedOutput = GF::motorEnabled ? OutputMode::HAPTIC : OutputMode::AUDIO;
uint32_t eventId = 0, eventMs = 0;
const char* eventName = nullptr;

bool writeReg(uint8_t reg, uint8_t value) {
    Wire.beginTransmission(GF::hapticAddress);
    Wire.write(reg); Wire.write(value);
    return Wire.endTransmission() == 0;
}
bool readReg(uint8_t reg, uint8_t& value) {
    Wire.beginTransmission(GF::hapticAddress); Wire.write(reg);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom(static_cast<uint8_t>(GF::hapticAddress), static_cast<uint8_t>(1)) != 1) return false;
    if (!Wire.available()) return false;
    value = static_cast<uint8_t>(Wire.read());
    return true;
}
bool matches(uint8_t reg, uint8_t mask, uint8_t expected) {
    uint8_t v;
    return readReg(reg, v) && (v & mask) == expected;
}
void latchFault() {
    // Best effort stop. Finite, zero-terminated ROM effects end autonomously
    // if the stop command cannot reach the driver. No automatic retry/play.
    if (ready || playing) writeReg(GO, 0);
    ready = false; playing = false; fault = true;
    selectedOutput = OutputMode::AUDIO; eventName = nullptr;
}
bool configurationOK() {
    // Recheck before GO, including after possible intermittent power loss.
    // Status bits 1/0: over-temperature / over-current.
    return matches(STATUS, 0xE3, 0xE0) && matches(MODE, 0xFF, 0) &&
           matches(LIBRARY, 0x07, GF::hapticLibrary) &&
           matches(CLAMP, 0xFF, GF::hapticClamp) &&
           matches(FEEDBACK, 0x80, 0) && matches(CONTROL3, 0x30, 0x20);
}
void initHaptic() {
    if (!GF::motorEnabled) return;
    Wire.begin();
    Wire.setClock(100000);
    uint8_t fb = 0, ctrl3 = 0;
    if (!matches(STATUS, 0xE3, 0xE0) || !writeReg(MODE, 0) || !writeReg(GO, 0) ||
        !readReg(FEEDBACK, fb) || !readReg(CONTROL3, ctrl3) ||
        !writeReg(FEEDBACK, fb & 0x7F) ||
        !writeReg(CONTROL3, (ctrl3 | 0x20) & 0xEF) || // ERM open loop, supply compensation enabled
        !writeReg(CLAMP, GF::hapticClamp) || !writeReg(LIBRARY, GF::hapticLibrary) ||
        !configurationOK()) {
        fault = true; return;
    }
    ready = true;
}
void setRgb(bool red, bool green, bool blue) {
    digitalWrite(LED_BUILTIN, (red || green || blue) ? HIGH : LOW);
    if (!GF::externalLedEnabled) return;
    digitalWrite(GF::ledRedPin, red ? HIGH : LOW);
    digitalWrite(GF::ledGreenPin, green ? HIGH : LOW);
    digitalWrite(GF::ledBluePin, blue ? HIGH : LOW);
}
void initializeOutput(uint8_t pin) {
    digitalWrite(pin, LOW); pinMode(pin, OUTPUT);
}
}
void initializeFeedback() {
    pinMode(LED_BUILTIN, OUTPUT);
    if (GF::externalLedEnabled) {
        initializeOutput(GF::ledRedPin); initializeOutput(GF::ledGreenPin); initializeOutput(GF::ledBluePin);
    }
    setRgb(false, false, false);
    initHaptic();
    if (!ready) selectedOutput = OutputMode::AUDIO;
}
bool hapticReady() { return ready; }
const char* hapticStatus() {
    if (!GF::motorEnabled) return "DISABLED";
    if (fault) return "FAULT";
    return ready ? "OK" : "OFF";
}
void stopFeedback() {
    eventName = nullptr;
    if (!playing) return;
    playing = false;
    if (ready && !writeReg(GO, 0)) { ready = false; fault = true; selectedOutput = OutputMode::AUDIO; }
}
OutputMode outputMode() { return selectedOutput; }
const char* outputModeName() { return selectedOutput == OutputMode::AUDIO ? "AUDIO" : "HAPTIC"; }
uint32_t feedbackEventId() { return eventId; }
uint32_t feedbackEventMs() { return eventMs; }
const char* feedbackEventName() { return eventName; }
void setOutputMode(OutputMode mode) {
    if (mode == selectedOutput) return; // idempotent UDP retries
    if (mode == OutputMode::HAPTIC && !ready) return;
    stopFeedback();
    if (mode == OutputMode::HAPTIC && !ready) return;
    selectedOutput = mode;
    eventName = nullptr; // never replay a cue from the previous mode
}
void playFeedback(uint32_t now, HapticPattern pattern) {
    if (selectedOutput == OutputMode::HAPTIC) { playHaptic(now, pattern); return; }
    switch (pattern) {
        case HapticPattern::MOVEMENT: eventName = "MOVEMENT"; break;
        case HapticPattern::LIGHT: eventName = "LIGHT"; break;
        case HapticPattern::STRONG: eventName = "STRONG"; break;
        case HapticPattern::COMBINED: eventName = "COMBINED"; break;
        default: return;
    }
    eventMs = now;
    ++eventId;
}
void playHaptic(uint32_t now, HapticPattern pattern) {
    if (selectedOutput != OutputMode::HAPTIC || !ready) return;
    // Movement must not interrupt an attack effect; attacks can preempt movement.
    if (playing && pattern == HapticPattern::MOVEMENT) return;
    stopFeedback();
    if (!ready || !configurationOK()) { latchFault(); return; }
    // Finite ROM effects, no sustained RTP. IDs from TI waveform table.
    uint8_t effect = 0;
    switch (pattern) {
        case HapticPattern::MOVEMENT: effect = 24; break; // sharp tick
        case HapticPattern::LIGHT: effect = 1; break;     // strong click (short)
        case HapticPattern::STRONG: effect = 47; break;   // buzz (finite)
        case HapticPattern::COMBINED: effect = 47; break; // buzz
    }
    if (!effect) return;
    // Terminate sequence explicitly and clear stale slots; verify every write.
    for (uint8_t i=0; i<8; ++i) {
        const uint8_t v = i == 0 ? effect : 0;
        if (!writeReg(SEQ+i, v) || !matches(SEQ+i, 0xFF, v)) { latchFault(); return; }
    }
    if (!configurationOK() || !writeReg(GO, 1)) { latchFault(); return; }
    playing = true; started = lastPoll = now;
}
void pulseFeedback(uint32_t now, Squeeze kind) {
    if (kind == Squeeze::LIGHT) playFeedback(now, HapticPattern::LIGHT);
    else if (kind == Squeeze::STRONG) playFeedback(now, HapticPattern::STRONG);
}
void serviceHaptic(uint32_t now) {
    if (!ready || !playing) return;
    if (now - started >= 800u) { stopFeedback(); return; } // extra best-effort stop
    if (now - lastPoll < 40u) return;
    lastPoll = now;
    uint8_t go;
    if (!matches(STATUS, 0xE3, 0xE0) || !readReg(GO, go)) { latchFault(); return; }
    if (!(go & 1)) playing = false;
}
void updateFeedback(uint32_t now, FeedbackMode mode) {
    if (mode != FeedbackMode::READY) stopFeedback();
    serviceHaptic(now);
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
    serviceHaptic(now);
    if (elapsed < 500u) setRgb(true, false, false);
    else if (elapsed < 1000u) setRgb(true, true, false);
    else if (elapsed < 1500u) setRgb(false, true, false);
    else if (elapsed < 2000u) setRgb(false, false, true);
    else setRgb(false, false, false);
}
