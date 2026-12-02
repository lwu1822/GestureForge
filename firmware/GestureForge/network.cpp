#include <Arduino.h>
#include <WiFiNINA.h>
#include <WiFiUdp.h>
#include <ArduinoJson.h>
#include <cstring>
#include "config.h"
#include "network.h"
#include "feedback.h"
#if defined(__has_include)
#  if __has_include("secrets.h")
#    include "secrets.h"
#  endif
#endif
#if !defined(GF_WIFI_SSID) || \
    !defined(GF_WIFI_PASSWORD) || \
    !defined(GF_SERVER_IP)
#error "Missing WiFi configuration in secrets.h"
#endif

static_assert(sizeof(GF_WIFI_SSID) > 1,
              "WiFi SSID cannot be empty");
namespace {
const char ssid[] = GF_WIFI_SSID;
const char password[] = GF_WIFI_PASSWORD;
IPAddress server(GF_SERVER_IP);
WiFiUDP udp;
bool online = false, requested = false, attempted = false;
uint32_t lastAttempt = 0, lastPoll = 0;
uint8_t failures = 0;
void disconnectSocket() {
    if (online) udp.stop();
    online = false; requested = false; failures = 0;
}
const char* motionName(Motion motion) {
    switch (motion) {
        case Motion::LEFT: return "LEFT";
        case Motion::RIGHT: return "RIGHT";
        default: return "NEUTRAL";
    }
}
const char* squeezeName(Squeeze squeeze) {
    switch (squeeze) {
        case Squeeze::LIGHT: return "LIGHT";
        case Squeeze::STRONG: return "STRONG";
        default: return "NONE";
    }
}
}
void initializeNetwork() {
    if (!ssid[0]) { Serial.println("WiFi disabled: create secrets.h for wireless demo."); return; }
    WiFi.setTimeout(GF::wifiConnectTimeoutMs);
}
bool networkReady() { return online; }
void serviceNetwork(uint32_t now) {
    if (!ssid[0]) return;
    if (!attempted || now - lastPoll >= GF::wifiPollMs) {
        lastPoll = now;
        const int status = WiFi.status();
        if (status != WL_CONNECTED) {
    if (online) {
        Serial.print("NETWORK: WiFi association lost, status=");
        Serial.println(status);
    }
    disconnectSocket();
}
        const uint32_t retryInterval =
    (status == WL_CONNECTED)
        ? 1000u
        : GF::wifiRetryMs;

if (!online && (!attempted ||
    now - lastAttempt >= retryInterval)) {
            attempted = true; lastAttempt = now;
            if (status == WL_NO_MODULE) { Serial.println("WiFi module unavailable"); return; }
            // Association is synchronous; retries are timeboxed and spaced out.
            if (status != WL_CONNECTED) {
    Serial.print("Connecting to SSID: ");
    Serial.println(ssid);

    uint32_t started = millis();

    int result;
    if (!password[0]) {
        result = WiFi.begin(ssid);
    } else {
        result = WiFi.begin(ssid, password);
    }

    Serial.print("WiFi.begin returned: ");
    Serial.println(result);

    Serial.print("Connection attempt duration (ms): ");
    Serial.println(millis() - started);

    Serial.print("Current WiFi status: ");
    Serial.println((int)WiFi.status());

    Serial.print("Arduino IP: ");
    Serial.println(WiFi.localIP());
}
            if (WiFi.status() == WL_CONNECTED && udp.begin(GF::localPort)) {
                online = true; failures = 0;
                Serial.print("WiFi connected, Arduino IP: "); Serial.println(WiFi.localIP());
                Serial.print("Sending to: "); Serial.print(server);
                Serial.print(":"); Serial.println(GF::serverPort);
            }
        }
    }
    if (!online) return;
    // Bounded packet processing; only accept the configured bridge endpoint.
    for (uint8_t i = 0; i < 3; ++i) {
        const int size = udp.parsePacket();
        if (size <= 0) break;
        if (size > GF::maxPacket || udp.remoteIP() != server || udp.remotePort() != GF::serverPort) {
            udp.flush(); continue;
        }
        char packet[GF::maxPacket + 1];
        const int n = udp.read(packet, sizeof(packet) - 1);
        udp.flush();
        if (n != size || n <= 0) continue;
        packet[n] = '\0';
        JsonDocument doc;
        if (deserializeJson(doc, packet, static_cast<size_t>(n)) || !doc.is<JsonObject>() ||
            !doc["command"].is<const char*>()) continue;
        const char* command = doc["command"].as<const char*>();
        if (std::strcmp(command, "CALIBRATE") == 0) requested = true;
        else if (std::strcmp(command, "SET_FEEDBACK_OUTPUT") == 0 && doc["mode"].is<const char*>()) {
            const char* mode = doc["mode"].as<const char*>();
            if (std::strcmp(mode, "AUDIO") == 0) setOutputMode(OutputMode::AUDIO);
            else if (std::strcmp(mode, "HAPTIC") == 0) setOutputMode(OutputMode::HAPTIC);
        }
    }
}
bool calibrationRequested() { const bool value = requested; requested = false; return value; }
bool sendState(uint32_t timestamp, const GestureResult& result, bool calibrated,
               const char* phase, const char* error) {
    if (!online) return false;
    JsonDocument doc;
    doc["timestamp"] = timestamp;
    doc["tilt"] = calibrated ? result.tilt : 0.0f;
    doc["pressure"] = calibrated ? result.pressure : 0.0f;
    doc["motion"] = calibrated ? motionName(result.motion) : "NEUTRAL";
    doc["squeeze"] = calibrated ? squeezeName(result.squeeze) : "NONE";
    doc["calibrated"] = calibrated;
    doc["feedback_output"] = outputModeName();
    doc["haptic_status"] = hapticStatus();
    doc["feedback_event_id"] = feedbackEventId();
    if (calibrated && feedbackEventName() && timestamp - feedbackEventMs() <= 500u) {
        doc["feedback_event"] = feedbackEventName();
        doc["feedback_event_ms"] = feedbackEventMs();
    }
    if (phase) doc["calibration_phase"] = phase;
    if (error) doc["calibration_error"] = error;
    char packet[GF::maxPacket + 1];
    const size_t n = serializeJson(doc, packet, sizeof(packet));
    bool ok = n > 0 && n <= GF::maxPacket && udp.beginPacket(server, GF::serverPort);
    if (ok) {
        const size_t written = udp.write(reinterpret_cast<const uint8_t*>(packet), n);
        const int sent = udp.endPacket();
        ok = written == n && sent == 1;
    }
    if (ok) {
    failures = 0;
} else if (++failures >= 3) {
    Serial.println(
        "NETWORK: consecutive UDP failures; reopening socket"
    );
    disconnectSocket();
}
    return ok;
}
