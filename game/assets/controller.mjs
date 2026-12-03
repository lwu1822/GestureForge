// AI-implemented file by OpenAI Codex for GestureForge.
export const STAGE_MS = 2200;
export const FRESH_MS = 250;
export const ATTACK_LIMIT = 128;
export const CALIBRATION_STEPS = [
  { phase: "NEUTRAL", title: "Neutral", prompt: "Hold the controller level and relax your grip.", keys: "Release all controls." },
  { phase: "LEFT", title: "Tilt left", prompt: "Tilt left and hold that position.", keys: "Hold A or ←." },
  { phase: "RIGHT", title: "Tilt right", prompt: "Tilt right and hold that position.", keys: "Hold D or →." },
  { phase: "LIGHT", title: "Light squeeze", prompt: "Return to neutral and hold a light squeeze.", keys: "Hold Space." },
  { phase: "STRONG", title: "Strong squeeze", prompt: "Hold a comfortable strong squeeze.", keys: "Hold Shift." },
];

export const CALIBRATION_ERRORS = {
  INSUFFICIENT_SAMPLES: "Check the sensor connection and hold each pose until the prompt changes.",
  UNSTABLE_HOLD: "Hold your position and squeeze level steady during each capture.",
  INVALID_TILT_RANGE: "Tilt at least 8 degrees to each side of neutral during the respective prompts.",
  INVALID_PRESSURE_RANGE: "Use a relaxed grip at rest and make the two squeeze levels more distinct.",
};

export function calibrationStep(phase, elapsed) {
  if (phase) return CALIBRATION_STEPS.findIndex((step) => step.phase === phase);
  if (elapsed === null || elapsed === undefined || elapsed < 0) return -1;
  const index = Math.floor(elapsed / STAGE_MS);
  return index < CALIBRATION_STEPS.length ? index : -1;
}

export class AttackQueue {
  constructor(limit = ATTACK_LIMIT) {
    this.limit = limit;
    this.items = [];
    this.error = "";
  }

  clear() {
    this.items = [];
  }

  push(action, now) {
    if (this.error) return;
    if (this.items.length >= this.limit) {
      this.clear();
      this.error = "Attack input overflow. Round paused; resume to resynchronize.";
      return;
    }
    this.items.push({ action, at: now });
  }

  take(now) {
    if (this.items.some(({ at }) => now - at >= FRESH_MS)) {
      this.clear();
      this.error = "Attack input was delayed. Round paused; resume to resynchronize.";
    }
    const actions = this.items.map(({ action }) => action);
    this.clear();
    return actions;
  }
}

export class Simulator {
  startedAt = null;
  armed = false;
  peak = "NONE";
  attacks = new AttackQueue();

  cancel() {
    this.armed = false;
    this.peak = "NONE";
    this.attacks.clear();
  }

  reset() {
    this.cancel();
    this.attacks.error = "";
  }

  calibrate(now) {
    this.cancel();
    this.startedAt = now;
  }

  update(now, controls, enabled) {
    const sample = this.sample(now, controls);
    if (!enabled || !sample.calibrated) {
      this.cancel();
    } else if (sample.squeeze === "NONE") {
      if (this.armed && this.peak !== "NONE") this.attacks.push({ attack: this.peak }, now);
      this.armed = true;
      this.peak = "NONE";
    } else if (this.armed && (sample.squeeze === "STRONG" || this.peak === "NONE")) {
      this.peak = sample.squeeze;
    }
    return sample;
  }

  drain(now) {
    return this.attacks.take(now);
  }

  sample(now, controls) {
    const step = this.startedAt === null ? -1 : calibrationStep(undefined, now - this.startedAt);
    const direction = Number(Boolean(controls.right)) - Number(Boolean(controls.left));
    return {
      timestamp: Math.floor(now) >>> 0,
      tilt: direction,
      pressure: controls.strong ? 1 : controls.light ? 0.42 : 0,
      motion: direction < 0 ? "LEFT" : direction > 0 ? "RIGHT" : "NEUTRAL",
      squeeze: controls.strong ? "STRONG" : controls.light ? "LIGHT" : "NONE",
      calibrated: step === -1,
      calibration_phase: step === -1 ? "COMPLETE" : CALIBRATION_STEPS[step].phase,
    };
  }
}

const uint32 = (value) => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const newer = (value, baseline) => {
  const delta = (value - baseline) >>> 0;
  return delta > 0 && delta < 0x80000000;
};

export class ControllerInput {
  latest = null;
  lastStateAt = -Infinity;
  epoch = null;
  playing = false;
  waiting = null;
  reason = "";
  attacks = new AttackQueue();
  seen = { LIGHT: 0, STRONG: 0 };

  stop(reason = "") {
    this.playing = false;
    this.waiting = null;
    this.attacks.clear();
    this.reason = reason;
  }

  reset(reason = "") {
    this.stop(reason);
    this.latest = null;
    this.lastStateAt = -Infinity;
    this.epoch = null;
    this.attacks.error = "";
  }

  sample(now) {
    if (now - this.lastStateAt >= FRESH_MS) {
      if (this.playing) this.stop("Controller state timed out.");
      return null;
    }
    return this.latest?.connected ? this.latest.sample : null;
  }

  ready(now) {
    return Boolean(this.sample(now)?.calibrated && this.latest?.ready);
  }

  begin(requestId, now) {
    this.stop();
    this.attacks.error = "";
    this.waiting = { id: requestId, at: now };
    return { type: "input_sync", request_id: requestId };
  }

  handle(message, now) {
    if (!message || typeof message !== "object") return;
    if (message.type === "controller") {
      if (!Number.isSafeInteger(message.input_epoch) || message.input_epoch < 0 ||
          (this.epoch !== null && message.input_epoch < this.epoch)) return;
      if (message.connected && (!message.sample ||
          message.sample.session_id !== message.session_id || !uint32(message.sample.seq))) return;
      const wasReady = this.ready(now);
      const boundary = message.input_epoch !== this.epoch ||
        message.session_id !== this.latest?.session_id;
      const sameState = !boundary && message.sample && this.latest?.sample &&
        message.sample.seq === this.latest.sample.seq;
      if (!boundary && message.sample && this.latest?.sample &&
          !sameState && !newer(message.sample.seq, this.latest.sample.seq)) return;
      if (boundary || !message.ready || !message.connected || (this.playing && !wasReady)) {
        this.stop(boundary ? "Controller session or readiness changed."
          : message.connected ? "Controller is not ready." : "Controller disconnected.");
      }
      this.latest = message;
      this.epoch = message.input_epoch;
      if (!sameState) this.lastStateAt = now;
    } else if (message.type === "input_sync") {
      if (message.request_id !== this.waiting?.id) return;
      const snapshot = message.controller;
      if (!this.ready(now) || !snapshot?.ready || snapshot.input_epoch !== this.epoch ||
          snapshot.session_id !== this.latest.session_id ||
          !uint32(snapshot.sample?.light_count) || !uint32(snapshot.sample?.strong_count)) {
        this.stop("Controller changed while synchronizing. Try again when ready.");
        return;
      }
      // The barrier snapshot, not later coalesced telemetry, defines the cutoff.
      this.seen = { LIGHT: snapshot.sample.light_count, STRONG: snapshot.sample.strong_count };
      this.waiting = null;
      this.playing = true;
      return "started";
    } else if (message.type === "attack") {
      if (!this.playing || !this.ready(now) || message.input_epoch !== this.epoch ||
          message.session_id !== this.latest.session_id ||
          !["LIGHT", "STRONG"].includes(message.attack) ||
          !uint32(message.counter) || !uint32(message.seq) ||
          !newer(message.counter, this.seen[message.attack])) return;
      this.seen[message.attack] = message.counter;
      this.attacks.push(message, now);
      if (this.attacks.error) this.stop(this.attacks.error);
    } else if (message.type === "calibration_response" &&
               message.message?.session_id === this.latest?.session_id) {
      this.stop("Controller calibration response received. Calibration UI is not implemented yet.");
    }
  }

  drain(now) {
    if (!this.playing || !this.ready(now)) {
      this.attacks.clear();
      return [];
    }
    const actions = this.attacks.take(now);
    if (this.attacks.error) this.stop(this.attacks.error);
    return actions;
  }
}
