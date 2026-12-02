// AI-implemented file by OpenAI Codex for GestureForge.
import { advanceRound, createRound, fireAttack } from "./arena.mjs";
import { CALIBRATION_STEPS, ControllerInput, Simulator, calibrationStep } from "./controller.mjs";
import { createRenderer } from "./render.mjs";

const el = (id) => document.getElementById(id);
const canvas = el("arena");
const draw = createRenderer(canvas);
const simulator = new Simulator();
const controller = new ControllerInput();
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
let syncId = 0;
let inputNotice = "";
let calibrationNotice = "";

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
  simulator.cancel();
}

function pause(reason) {
  controller.stop(reason);
  clearControls();
  if (roundStatus !== "running") return;
  roundStatus = "paused";
  pauseReason = reason;
}

function activateRound() {
  clearControls();
  if (roundStatus !== "paused") round = createRound();
  roundStatus = "running";
  inputNotice = "";
  if (source === "simulator") {
    simulator.reset();
    simulator.update(performance.now(), controls(), true);
  }
  canvas.focus({ preventScroll: true });
}

function connect() {
  const endpoint = new URL("/ws", location.href);
  endpoint.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const connection = new WebSocket(endpoint);
  socket = connection;
  connection.addEventListener("open", () => {
    if (socket === connection) inputNotice = "";
  });
  connection.addEventListener("message", ({ data }) => {
    if (socket !== connection) return;
    let message;
    try {
      message = JSON.parse(data);
    } catch {
      pause("Invalid bridge message. Resume to resynchronize.");
      return;
    }
    if (!message || typeof message !== "object") {
      pause("Invalid bridge message. Resume to resynchronize.");
      return;
    }
    const wasPlaying = controller.playing;
    const started = controller.handle(message, performance.now()) === "started";
    if (wasPlaying && !controller.playing) pause(controller.reason);
    if (started) activateRound();
    if (message.type === "calibration_response") {
      calibrationNotice = "Controller calibration response received; the calibration workflow is not implemented yet.";
    } else if (message.type === "calibration" && !message.sent) {
      calibrationNotice = "Real controller calibration is not implemented yet.";
      pause(calibrationNotice);
    }
  });
  connection.addEventListener("close", (event) => {
    if (socket !== connection) return;
    socket = null;
    controller.reset("WebSocket connection lost.");
    pause("Bridge connection lost. Reconnect, then resume.");
    inputNotice = event.code === 1013
      ? "Bridge event buffer overflow. Reconnect and resume." : "WebSocket offline; reconnecting.";
    reconnectTimer = setTimeout(() => {
      if (source === "controller") connect();
    }, 1000);
  });
}

function selectSource(next) {
  if (source === next) return;
  pause("Input source changed.");
  clearControls();
  source = next;
  controller.reset();
  inputNotice = "";
  calibrationNotice = "";
  el("mode-simulator").setAttribute("aria-pressed", String(next === "simulator"));
  el("mode-controller").setAttribute("aria-pressed", String(next === "controller"));
  el("sim-controls").hidden = next !== "simulator";
  el("hardware-controls").hidden = next !== "controller";
  clearTimeout(reconnectTimer);
  if (socket) {
    const connection = socket;
    socket = null;
    connection.close();
  }
  if (next === "controller") connect();
}

function currentSample(now, active = controls()) {
  if (source === "simulator") return simulator.sample(now, active);
  return controller.sample(now);
}

function inputReady(sample) {
  return Boolean(sample?.calibrated && (source === "simulator" || controller.ready(performance.now())));
}

function startCalibration() {
  const now = performance.now();
  pause("Calibration started.");
  if (source !== "simulator") {
    calibrationNotice = "Real controller calibration is not implemented yet.";
    return;
  }
  simulator.calibrate(now);
  canvas.focus({ preventScroll: true });
}

function controllerPanel(sample) {
  let connectionText = "Simulator ready";
  let connectionState = "ready";
  let hint = "Hold to move. Press and release Space or Shift to attack.";
  if (source === "controller" && sample) {
    connectionText = sample.calibrated ? "Controller ready" : "Controller not ready";
    connectionState = sample.calibrated ? "ready" : "busy";
    hint = sample.calibrated
      ? "Bridge connected. Tilt to move; release a squeeze to attack."
      : "Bridge connected. Controller reports uncalibrated or invalid sensor data.";
  } else if (source === "controller" && socket?.readyState === WebSocket.OPEN) {
    connectionText = "Controller disconnected";
    connectionState = "busy";
    hint = "Bridge connected, but no fresh controller state within 250 ms.";
  } else if (source === "controller" && socket?.readyState === WebSocket.CONNECTING) {
    connectionText = "Bridge connecting";
    connectionState = "busy";
    hint = "Connecting to the backend WebSocket.";
  } else if (source === "controller") {
    connectionText = "Bridge offline";
    connectionState = "offline";
    hint = "Start the Python bridge and open the game at its address.";
  }
  el("connection").dataset.state = connectionState;
  text("connection", connectionText);
  text("source-hint", inputNotice || hint);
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
  let badge = "Practice";
  let badgeState = "ready";
  let prompt = source === "simulator"
    ? "Timed practice only; no physical controller calibration is performed."
    : "Real controller calibration is not implemented yet. Use a pre-calibrated controller or the Python --calibrated test fixture.";
  let pose = "";
  let step = -1;
  if (source === "controller") {
    badge = "Unavailable";
    badgeState = "";
  } else if (!sample.calibrated) {
    badge = "Practice only";
    badgeState = "busy";
    step = calibrationStep(sample.calibration_phase);
    if (step >= 0) {
      const stage = CALIBRATION_STEPS[step];
      pose = stage.title;
      prompt = `${stage.keys} Timed practice, not hardware calibration.`;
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
  el("calibrate").disabled = source === "controller";
  text("calibrate", source === "simulator" && sample?.calibrated ? "Try calibration"
    : step >= 0 ? "Restart practice" : "Controller calibration unavailable");
}

function roundPanel(sample) {
  const seconds = Math.ceil(round.remaining);
  text("time", `0:${String(seconds).padStart(2, "0")}`);
  text("score", round.score);
  text("hits", round.hits);
  el("pause").disabled = roundStatus !== "running";
  el("overlay").hidden = roundStatus === "running";
  el("play").disabled = !inputReady(sample) || Boolean(controller.waiting);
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
  if (controller.waiting) {
    title = "Synchronizing input";
    description = "Discarding inactive-round attacks before starting.";
    action = "Synchronizing...";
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
  if (source === "simulator") activateRound();
  else if (socket?.readyState === WebSocket.OPEN && !controller.waiting) {
    const message = controller.begin(++syncId, performance.now());
    socket.send(JSON.stringify(message));
  }
});

function updateSimulator() {
  if (source === "simulator") {
    simulator.update(performance.now(), controls(), roundStatus === "running");
  }
}

window.addEventListener("keydown", (event) => {
  if (source !== "simulator" || !keyActions[event.code] || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.closest?.("button, input, select, textarea, [contenteditable]")) return;
  event.preventDefault();
  if (event.repeat) return;
  pressedKeys.add(event.code);
  updateSimulator();
});
window.addEventListener("keyup", (event) => {
  pressedKeys.delete(event.code);
  updateSimulator();
});
window.addEventListener("blur", () => pause("Window focus lost."));
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) return;
  clearControls();
  pause("The game tab was hidden.");
});
for (const button of controlButtons) {
  button.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    if (event.button !== 0) return;
    button.setPointerCapture(event.pointerId);
    pressedPointers.set(event.pointerId, button.dataset.control);
    updateSimulator();
  });
  button.addEventListener("pointerup", (event) => {
    if (!pressedPointers.delete(event.pointerId)) return;
    updateSimulator();
  });
  for (const name of ["pointercancel", "lostpointercapture"]) {
    button.addEventListener(name, (event) => {
      if (!pressedPointers.delete(event.pointerId)) return;
      simulator.cancel();
      updateSimulator();
    });
  }
}

let previous = performance.now();
function frame(now) {
  const dt = Math.max(0, Math.min(0.05, (now - previous) / 1000));
  previous = now;
  if (controller.waiting && now - controller.waiting.at >= 1500) {
    controller.stop("Input synchronization timed out.");
    inputNotice = "Input synchronization timed out. Check the bridge and try again.";
  }
  const active = controls();
  const sample = source === "simulator"
    ? simulator.update(now, active, roundStatus === "running") : currentSample(now, active);
  if (roundStatus === "running") {
    if (!inputReady(sample) || (source === "controller" && !controller.playing)) {
      pause(controller.reason || (sample ? "Calibration started." : "Controller connection lost."));
    } else {
      const input = source === "simulator" ? simulator : controller;
      const actions = input.drain(now);
      if (input.attacks.error) pause(input.attacks.error);
      else {
        advanceRound(round, sample, dt);
        for (const action of actions) fireAttack(round, action);
      }
    }
    if (round.remaining <= 0) {
      pause("");
      roundStatus = "finished";
    }
  }
  draw(round, roundStatus === "ready");
  roundPanel(sample);
  controllerPanel(sample);
  calibrationPanel(sample, now);
  for (const button of controlButtons) button.dataset.active = Boolean(active[button.dataset.control]);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
