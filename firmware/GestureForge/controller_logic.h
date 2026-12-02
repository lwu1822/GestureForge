// Portable release gate, independent of Arduino libraries.
#pragma once
#include <stdint.h>
#include "recognition.h"
class ReleaseGate {
public:
    struct Output { Squeeze held; Squeeze completed; bool ready; };
    void reset() {
        ready_ = false; releasing_ = false; since_ = 0;
        peak_ = last_ = Squeeze::NONE;
    }
    Output update(uint32_t now, bool rawReleased, Squeeze classified) {
        const bool released = rawReleased && classified == Squeeze::NONE;
        if (!ready_) {
            if (stableRelease(now, released)) { ready_ = true; releasing_ = false; }
            return {Squeeze::NONE, Squeeze::NONE, ready_};
        }
        if (classified != Squeeze::NONE) {
            last_ = classified;
            if (classified == Squeeze::STRONG || peak_ == Squeeze::NONE) peak_ = classified;
        }
        if (!released) {
            releasing_ = false;
            // A classifier reset must not look like a physical release.
            return {classified == Squeeze::NONE ? last_ : classified, Squeeze::NONE, true};
        }
        if (stableRelease(now, true)) {
            const Squeeze event = peak_;
            peak_ = last_ = Squeeze::NONE;
            return {Squeeze::NONE, event, true};
        }
        return {Squeeze::NONE, Squeeze::NONE, true};
    }
private:
    bool stableRelease(uint32_t now, bool released) {
        if (!released) { releasing_ = false; return false; }
        if (!releasing_) { releasing_ = true; since_ = now; }
        return static_cast<uint32_t>(now - since_) >= 100u;
    }
    bool ready_ = false, releasing_ = false;
    uint32_t since_ = 0;
    Squeeze peak_ = Squeeze::NONE, last_ = Squeeze::NONE;
};
