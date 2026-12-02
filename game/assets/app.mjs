// AI-implemented file by OpenAI Codex for GestureForge.
import { advanceRound, createRound, resetSqueeze } from "./arena.mjs";
import { CALIBRATION_ERRORS, CALIBRATION_STEPS, Simulator, calibrationStep } from "./controller.mjs";
import { createRenderer } from "./render.mjs";
import { FeedbackOutput } from "./feedback-output.mjs";

const el = (id) => document.getElementById(id);
const canvas = el("arena");
const draw = createRenderer(canvas);
const simulator = new Simulator();
const controlButtons = [...document.querySelectorAll("[data-control]")];
const keyActions = {
  KeyA: "left", ArrowLeft: "left", KeyD: "right", ArrowRight: "right",
  Space: "light", ShiftLeft: "strong", ShiftRight: "strong",
};
const pressedKeys = new Set();
const pressedPointers = new Map();
const stepIndicators = CALIBRATION_STEPS.map(({ title }) => {
  const item = document.createElement("li");
  item.setAttribute("aria-label", title);
  return item;
});
el("calibration-steps").append(...stepIndicators);

let source = "simulator";
let round = createRound();
let roundStatus = "ready";
let pauseReason = "";
let socket = null;
let reconnectTimer;
let latestSample = null;
let lastSampleAt = 0;
let requestAt = null;
let estimatedStart = null;
let calibrationNotice = "";
const feedbackOutput = new FeedbackOutput({
  panel: el("feedback-output-panel"), haptic: el("output-haptic"),
  audio: el("output-audio"), status: el("output-status"), socket: () => socket,
});

function text(id, value) {
  const element = el(id);
  const content = String(value);
  if (element.textContent !== content) element.textContent = content;
}

function controls() {
  const active = {};
  for (const key of pressedKeys) active[keyActions[key]] = true;
  for (const control of pressedPointers.values()) active[control] = true;
  return active;
}

function clearControls() {
  pressedKeys.clear();
  pressedPointers.clear();
}

function pause(reason) {
  if (roundStatus !== "running") return;
  roundStatus = "paused";
  pauseReason = reason;
  resetSqueeze(round);
}

function connect() {
  const endpoint = new URL("/ws", location.href);
  endpoint.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const connection = new WebSocket(endpoint);
  socket = connection;
  connection.addEventListener("message", ({ data }) => {
    if (socket !== connection) return;
    const message = JSON.parse(data);
    if (message.type === "controller") {
      latestSample = message.connected ? message.sample : null;
      feedbackOutput.observe(latestSample);
      lastSampleAt = performance.now();
      if (!latestSample || latestSample.calibrated || latestSample.calibration_phase === "FAILED") {
        estimatedStart = null;
      }
      if (latestSample && !latestSample.calibrated && requestAt !== null) {
        estimatedStart = lastSampleAt;
        requestAt = null;
      }
    } else if (message.type === "calibration" && !message.sent) {
      requestAt = null;
      calibrationNotice = "The bridge has no active controller. Check the UDP connection and retry.";
    }
  });
  connection.addEventListener("close", () => {
    if (socket !== connection) return;
    socket = null;
    feedbackOutput.reset();
    latestSample = null;
    estimatedStart = null;
    requestAt = null;
    reconnectTimer = setTimeout(connect, 1500);
  });
}

function selectSource(next) {
  if (source === next) return;
  pause("Input source changed.");
  clearControls();
  source = next;
  feedbackOutput.reset();
  latestSample = null;
  requestAt = null;
  estimatedStart = null;
  calibrationNotice = "";
  el("mode-simulator").setAttribute("aria-pressed", String(next === "simulator"));
  el("mode-controller").setAttribute("aria-pressed", String(next === "controller"));
  el("sim-controls").hidden = next !== "simulator";
  el("hardware-controls").hidden = next !== "controller";
  clearTimeout(reconnectTimer);
  if (next === "controller") {
    connect();
  } else if (socket) {
    const connection = socket;
    socket = null;
    connection.close();
  }
}

function currentSample(now, active = controls()) {
  if (source === "simulator") return simulator.sample(now, active);
  return now - lastSampleAt <= 1200 ? latestSample : null;
}

function inputReady(sample) {
  return Boolean(sample?.calibrated && requestAt === null);
}

function startCalibration() {
  const now = performance.now();
  if (source === "simulator") {
    simulator.calibrate(now);
    canvas.focus({ preventScroll: true });
  } else if (socket?.readyState === WebSocket.OPEN && currentSample(now)) {
    requestAt = now;
    estimatedStart = null;
    calibrationNotice = "";
    socket.send(JSON.stringify({ type: "calibrate" }));
  } else {
    return;
  }
  pause("Calibration started.");
}

function controllerPanel(sample) {
  let connectionText = "Simulator ready";
  let connectionState = "ready";
  let hint = "Use your keyboard or hold the buttons below the range.";
  if (source === "controller" && sample) {
    connectionText = "Controller connected";
    hint = "Receiving live tilt and squeeze data from the controller.";
  } else if (source === "controller" && socket?.readyState === WebSocket.OPEN) {
    connectionText = "Waiting for controller";
    connectionState = "busy";
    hint = "Send controller packets to the bridge’s UDP port.";
  } else if (source === "controller") {
    connectionText = "Bridge offline";
    connectionState = "offline";
    hint = "Start the Python bridge and open the game at its address.";
  }
  el("connection").dataset.state = connectionState;
  text("connection", connectionText);
  text("source-hint", hint);
  const tilt = Math.round((sample?.tilt ?? 0) * 100);
  const pressure = Math.round((sample?.pressure ?? 0) * 100);
  text("motion-value", ({ LEFT: "Left", RIGHT: "Right", NEUTRAL: "Neutral" })[sample?.motion] ?? "—");
  text("pressure-value", sample ? `${pressure}%` : "—");
  text("squeeze-value", ({ LIGHT: "Light squeeze", STRONG: "Strong squeeze", NONE: "No squeeze" })[sample?.squeeze] ?? "—");
  el("tilt-meter").setAttribute("aria-valuenow", tilt);
  el("pressure-meter").setAttribute("aria-valuenow", pressure);
  el("tilt-fill").style.left = `${50 + Math.min(0, tilt) / 2}%`;
  el("tilt-fill").style.width = `${Math.abs(tilt) / 2}%`;
  el("pressure-fill").style.width = `${pressure}%`;
}

function calibrationPanel(sample, now) {
  let badge = "Ready";
  let badgeState = "ready";
  let prompt = source === "simulator"
    ? "Practice the five controller poses in simulator mode."
    : "Release your squeeze and return to neutral before you play.";
  let pose = "";
  let step = -1;
  if (!sample) {
    badge = "Offline";
    badgeState = "";
    prompt = "Connect a controller to start calibration.";
  } else if (requestAt !== null) {
    badge = "Waiting";
    badgeState = "busy";
    prompt = "Waiting for the controller to begin calibration.";
  } else if (sample.calibration_phase === "FAILED") {
    badge = "Retry";
    badgeState = "error";
    prompt = CALIBRATION_ERRORS[sample.calibration_error] ?? "Calibration failed. Restart and repeat each hold.";
  } else if (!sample.calibrated) {
    badge = "In progress";
    badgeState = "busy";
    step = calibrationStep(sample.calibration_phase, estimatedStart === null ? null : now - estimatedStart);
    if (step >= 0) {
      const stage = CALIBRATION_STEPS[step];
      pose = stage.title;
      prompt = source === "simulator" ? stage.keys : stage.prompt;
      if (!sample.calibration_phase) prompt += " Timed estimate.";
    } else {
      prompt = estimatedStart === null
        ? "The controller is calibrating. Restart here to follow the prompts."
        : "Waiting for the controller to finish calibration.";
    }
  }
  if (calibrationNotice) {
    badge = "Check controller";
    badgeState = "error";
    prompt = calibrationNotice;
  }
  el("calibration-badge").dataset.state = badgeState;
  text("calibration-badge", badge);
  el("calibration-pose").hidden = !pose;
  text("calibration-pose", pose);
  text("calibration-prompt", prompt);
  el("calibration-steps").hidden = step < 0;
  stepIndicators.forEach((item, index) => {
    item.dataset.state = index < step ? "done" : "";
    if (index === step) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
  el("calibrate").disabled = !sample || requestAt !== null;
  text("calibrate", source === "simulator" && sample?.calibrated ? "Try calibration"
    : step >= 0 ? "Restart calibration" : "Calibrate controller");
}

function roundPanel(sample) {
  const seconds = Math.ceil(round.remaining);
  text("time", `0:${String(seconds).padStart(2, "0")}`);
  text("score", round.score);
  text("hits", round.hits);
  el("pause").disabled = roundStatus !== "running";
  el("overlay").hidden = roundStatus === "running";
  el("play").disabled = !inputReady(sample);
  let title = "Ready to play?";
  let description = "Line up your pulses as targets approach.";
  let action = "Start round";
  if (roundStatus === "paused") {
    title = "Round paused";
    description = pauseReason || "Resume when you’re ready.";
    action = "Resume round";
  } else if (roundStatus === "finished") {
    title = "Time’s up";
    description = `${round.hits} cleared · ${round.missed} missed · ${round.score} points`;
    action = "Play again";
  }
  if (!inputReady(sample)) description = sample ? "Finish calibration to play." : "Connect a controller or select Simulator.";
  text("round-title", title);
  text("round-description", description);
  text("play", action);
}

el("mode-simulator").addEventListener("click", () => selectSource("simulator"));
el("mode-controller").addEventListener("click", () => selectSource("controller"));
el("calibrate").addEventListener("click", startCalibration);
el("pause").addEventListener("click", () => pause(""));
el("play").addEventListener("click", () => {
  if (!inputReady(currentSample(performance.now()))) return;
  if (roundStatus !== "paused") round = createRound();
  roundStatus = "running";
  canvas.focus({ preventScroll: true });
});

window.addEventListener("keydown", (event) => {
  if (source !== "simulator" || !keyActions[event.code] || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.closest?.("button, input, select, textarea, [contenteditable]")) return;
  event.preventDefault();
  pressedKeys.add(event.code);
});
window.addEventListener("keyup", (event) => pressedKeys.delete(event.code));
window.addEventListener("blur", clearControls);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) return;
  clearControls();
  feedbackOutput.stop();
  pause("The game tab was hidden.");
});
for (const button of controlButtons) {
  button.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    if (event.button !== 0) return;
    button.setPointerCapture(event.pointerId);
    pressedPointers.set(event.pointerId, button.dataset.control);
  });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) {
    button.addEventListener(name, (event) => pressedPointers.delete(event.pointerId));
  }
}

let previous = performance.now();
function frame(now) {
  const dt = Math.max(0, Math.min(0.05, (now - previous) / 1000));
  previous = now;
  if (requestAt !== null && now - requestAt > 3000) {
    requestAt = null;
    calibrationNotice = "The controller did not report calibration. Check its command port and retry.";
  }
  const active = controls();
  const sample = currentSample(now, active);
  if (roundStatus === "running") {
    if (!inputReady(sample)) pause(sample ? "Calibration started." : "Controller connection lost.");
    else advanceRound(round, sample, dt);
    if (round.remaining <= 0) roundStatus = "finished";
  }
  draw(round, roundStatus === "ready");
  roundPanel(sample);
  controllerPanel(sample);
  feedbackOutput.render(source, sample, now);
  calibrationPanel(sample, now);
  for (const button of controlButtons) button.dataset.active = Boolean(active[button.dataset.control]);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
