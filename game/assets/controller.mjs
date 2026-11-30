// AI-implemented file by OpenAI Codex for GestureForge.
export const STAGE_MS = 2200;
export const CALIBRATION_STEPS = [
  { phase: "NEUTRAL", title: "Neutral", prompt: "Hold the controller level and relax your grip.", keys: "Release all controls." },
  { phase: "TILT_LEFT", title: "Tilt left", prompt: "Tilt left and hold that position.", keys: "Hold A or ←." },
  { phase: "TILT_RIGHT", title: "Tilt right", prompt: "Tilt right and hold that position.", keys: "Hold D or →." },
  { phase: "LIGHT_SQUEEZE", title: "Light squeeze", prompt: "Return to neutral and hold a light squeeze.", keys: "Hold Space." },
  { phase: "STRONG_SQUEEZE", title: "Strong squeeze", prompt: "Hold a comfortable strong squeeze.", keys: "Hold Shift." },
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

export class Simulator {
  startedAt = null;

  calibrate(now) {
    this.startedAt = now;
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
