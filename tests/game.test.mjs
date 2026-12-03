// AI-implemented file by OpenAI Codex for GestureForge.
import assert from "node:assert/strict";
import { test } from "node:test";
import { ARENA, createRound, advanceRound, fireAttack } from "../game/assets/arena.mjs";
import {
  AttackQueue, CALIBRATION_STEPS, ControllerInput, Simulator, calibrationStep,
} from "../game/assets/controller.mjs";

const neutral = { motion: "NEUTRAL", squeeze: "NONE" };
const light = { motion: "LEFT", squeeze: "LIGHT" };
const strong = { motion: "RIGHT", squeeze: "STRONG" };

function advance(round, input, seconds) {
  for (let remaining = seconds; remaining > 0.00001; remaining -= 0.02) {
    advanceRound(round, input, Math.min(0.02, remaining), () => 0.5);
  }
}

test("continuous movement, neutral stop, and simultaneous explicit attacks", () => {
  const round = createRound();
  advance(round, light, 0.2);
  assert.ok(round.playerX < ARENA.width / 2);
  const leftX = round.playerX;
  advance(round, neutral, 0.2);
  assert.equal(round.playerX, leftX);
  advance(round, strong, 0.4);
  assert.ok(round.playerX > ARENA.width / 2);
  fireAttack(round, { attack: "STRONG" });
  assert.equal(round.pulses.filter((pulse) => pulse.power === 2).length, 3);
  assert.equal(round.attacks, 1);
});

test("hardware squeeze classification never fires, including on release", () => {
  const round = createRound();
  for (const input of [neutral, light, strong, light, neutral]) advance(round, input, 0.3);
  assert.equal(round.attacks, 0);
  assert.equal(round.pulses.length, 0);
});

test("light simulator cycle fires exactly once on release, including a sub-frame tap", () => {
  const simulator = new Simulator();
  const round = createRound();
  simulator.update(0, {}, true);
  for (const now of [1, 3, 7]) simulator.update(now, { light: true }, true);
  assert.deepEqual(simulator.drain(8), []);
  simulator.update(9, {}, true);
  assert.equal(round.attacks, 0);
  for (const action of simulator.drain(10)) fireAttack(round, action);
  assert.equal(round.attacks, 1);
  assert.equal(round.pulses[0].power, 1);
  simulator.update(11, {}, true);
  assert.deepEqual(simulator.drain(12), []);
});

test("strong and slow light-to-strong cycles retain the peak until full release", () => {
  for (const ramp of [false, true]) {
    const simulator = new Simulator();
    simulator.update(0, {}, true);
    simulator.update(1, ramp ? { light: true } : { strong: true }, true);
    simulator.update(500, { light: true, strong: true }, true);
    simulator.update(1000, { light: true }, true);
    assert.deepEqual(simulator.drain(1001), []);
    simulator.update(1100, {}, true);
    assert.deepEqual(simulator.drain(1101), [{ attack: "STRONG" }]);
  }
});

test("multiple quick simulator releases survive until the next animation frame", () => {
  const simulator = new Simulator();
  simulator.update(0, {}, true);
  simulator.update(1, { light: true }, true);
  simulator.update(2, {}, true);
  simulator.update(3, { strong: true }, true);
  simulator.update(4, {}, true);
  assert.deepEqual(simulator.drain(10), [{ attack: "LIGHT" }, { attack: "STRONG" }]);
});

test("cancelled, inactive, and initially held simulator gestures do not fire", () => {
  for (const cancel of ["cancel", "reset", "inactive", "calibration"]) {
    const simulator = new Simulator();
    simulator.update(0, {}, true);
    simulator.update(1, { strong: true }, true);
    if (cancel === "inactive") simulator.update(2, { strong: true }, false);
    else if (cancel === "calibration") simulator.calibrate(2);
    else simulator[cancel]();
    simulator.update(3, {}, true);
    assert.deepEqual(simulator.drain(4), []);
  }
  const simulator = new Simulator();
  simulator.update(0, { strong: true }, true);
  simulator.update(1, {}, true);
  assert.deepEqual(simulator.drain(2), []);
});

test("bounded or delayed attack queues fail explicitly rather than replaying a burst", () => {
  const queue = new AttackQueue(2);
  queue.push({ attack: "LIGHT" }, 0);
  queue.push({ attack: "LIGHT" }, 1);
  queue.push({ attack: "LIGHT" }, 2);
  assert.match(queue.error, /overflow/i);
  assert.deepEqual(queue.take(3), []);
  const delayed = new AttackQueue();
  delayed.push({ attack: "LIGHT" }, 0);
  assert.deepEqual(delayed.take(250), []);
  assert.match(delayed.error, /delayed/i);
});

test("a centered pulse hits a target and the round ends on the clock", () => {
  const round = createRound();
  round.targets.push({ x: ARENA.width / 2, y: 330, radius: 20, shielded: false, hp: 1, speed: 0 });
  fireAttack(round, { attack: "LIGHT" });
  advance(round, neutral, 0.3);
  assert.equal(round.score, 100);
  assert.equal(round.hits, 1);
  advance(round, neutral, 46);
  assert.equal(round.remaining, 0);
  const x = round.playerX;
  advance(round, strong, 0.2);
  assert.equal(round.playerX, x);
  assert.equal(fireAttack(round, { attack: "STRONG" }), false);
});

test("shielded targets take two basic hits or one strong projectile and retain scoring", () => {
  for (const attack of ["LIGHT", "STRONG"]) {
    const round = createRound();
    round.targets.push({
      x: ARENA.width / 2, y: 330, radius: 23, shielded: true, hp: 2, speed: 0,
    });
    fireAttack(round, { attack });
    advance(round, neutral, 0.2);
    if (attack === "LIGHT") {
      assert.equal(round.score, 0);
      assert.equal(round.targets[0].hp, 1);
      fireAttack(round, { attack });
      advance(round, neutral, 0.2);
    }
    assert.equal(round.score, 200);
    assert.equal(round.hits, 1);
  }
});

test("the simulator produces independent motion and pressure and all five timed steps", () => {
  const simulator = new Simulator();
  let sample = simulator.sample(500, { left: true, strong: true });
  assert.equal(sample.motion, "LEFT");
  assert.equal(sample.squeeze, "STRONG");
  assert.equal(sample.calibrated, true);
  simulator.calibrate(1000);
  for (const [index, step] of CALIBRATION_STEPS.entries()) {
    sample = simulator.sample(1000 + 2200 * index, {});
    assert.equal(sample.calibration_phase, step.phase);
    assert.equal(sample.calibrated, false);
  }
  sample = simulator.sample(12000, {});
  assert.equal(sample.calibration_phase, "COMPLETE");
  assert.equal(sample.calibrated, true);
  assert.equal(calibrationStep("RIGHT", 300), 2, "reported phase takes priority");
  assert.equal(calibrationStep(undefined, 2200), 1);
  assert.equal(calibrationStep(undefined, 11000), -1);
});

function state(seq = 0, { epoch = 1, session = "boot-a", ready = true, connected = true, ...extra } = {}) {
  return {
    type: "controller", connected, ready: connected && ready,
    status: connected ? ready ? "ready" : "uncalibrated" : "disconnected",
    input_epoch: epoch, session_id: session,
    sample: connected ? {
      type: "state", version: 1, session_id: session, seq, timestamp_ms: seq * 40,
      tilt: 0, pressure: 0, motion: "NEUTRAL", squeeze: "NONE",
      light_count: 0, strong_count: 0, calibrated: ready, ...extra,
    } : null,
  };
}

function attack(counter, kind = "LIGHT", { epoch = 1, session = "boot-a", seq = 1 } = {}) {
  return {
    type: "attack", input_epoch: epoch, session_id: session, seq,
    attack: kind, counter,
  };
}

function start(input = new ControllerInput(), snapshot = state(), now = 0, id = 1) {
  input.handle(snapshot, now);
  assert.deepEqual(input.begin(id, now), { type: "input_sync", request_id: id });
  assert.equal(input.handle({ type: "input_sync", request_id: id, controller: snapshot }, now), "started");
  return input;
}

test("coalesced state can be ahead of multiple attack events, all consumed exactly once", () => {
  const input = start();
  input.handle(state(20, { light_count: 3, strong_count: 2 }), 10);
  for (let counter = 1; counter <= 3; counter++) input.handle(attack(counter), 11);
  for (let counter = 1; counter <= 2; counter++) input.handle(attack(counter, "STRONG"), 12);
  input.handle(attack(2, "STRONG"), 13);
  input.handle(attack(1), 13);
  const round = createRound();
  for (const action of input.drain(14)) fireAttack(round, action);
  assert.equal(round.attacks, 5);
  assert.equal(round.pulses.length, 9);
  assert.deepEqual(input.drain(15), []);
});

test("counter wrap is accepted and duplicate/older individual events are ignored", () => {
  const input = start(new ControllerInput(), state(0, { light_count: 0xffffffff }));
  input.handle(attack(0), 1);
  input.handle(attack(0xffffffff), 2);
  input.handle(attack(0), 3);
  assert.deepEqual(input.drain(4).map(({ counter }) => counter), [0]);
});

test("start/resume barrier excludes inactive events without using newer state counters as a cutoff", () => {
  const input = new ControllerInput();
  input.handle(state(), 0);
  input.handle(attack(1), 1);
  assert.deepEqual(input.drain(2), []);
  input.begin(1, 3);
  input.handle(state(10, { light_count: 5 }), 4);
  input.handle(attack(2), 5);
  input.handle({ type: "input_sync", request_id: 1, controller: state(3, { light_count: 2 }) }, 6);
  for (const counter of [1, 2, 3, 4, 5]) input.handle(attack(counter, "LIGHT", { seq: counter }), 7);
  assert.deepEqual(input.drain(8).map(({ counter }) => counter), [3, 4, 5]);
});

test("pause, round restart, and source reset clear pending events and need a new barrier", () => {
  for (const operation of ["stop", "reset"]) {
    const input = start();
    input.handle(attack(1), 1);
    input[operation]();
    input.handle(attack(2), 2);
    assert.deepEqual(input.drain(3), []);
    start(input, state(3, { light_count: 2 }), 4, 2);
    input.handle(attack(1), 5);
    input.handle(attack(2), 5);
    input.handle(attack(3), 6);
    assert.deepEqual(input.drain(7).map(({ counter }) => counter), [3]);
  }
});

test("hidden unready/recovery transitions invalidate old events through input epochs", () => {
  const input = start();
  input.handle(attack(1), 1);
  input.handle(state(10, { epoch: 3, light_count: 4 }), 2);
  assert.equal(input.playing, false);
  assert.deepEqual(input.drain(3), []);
  start(input, state(11, { epoch: 3, light_count: 4 }), 4, 2);
  input.handle(attack(5, "LIGHT", { epoch: 1 }), 5);
  input.handle(attack(5, "LIGHT", { epoch: 3 }), 6);
  assert.deepEqual(input.drain(7).map(({ input_epoch }) => input_epoch), [3]);
});

test("disconnect, uncalibrated state, and new sessions stop movement and clear attacks", () => {
  for (const snapshot of [
    state(2, { connected: false, epoch: 2 }),
    state(2, { ready: false, epoch: 2 }),
    state(0, { session: "boot-b", epoch: 2 }),
  ]) {
    const input = start();
    input.handle(attack(1), 1);
    input.handle(snapshot, 2);
    assert.equal(input.playing, false);
    assert.deepEqual(input.drain(3), []);
    if (!snapshot.connected) assert.equal(input.sample(3), null);
  }
});

test("browser freshness is 250 ms and duplicates/ACKs/sync messages cannot refresh it", () => {
  const input = start();
  input.handle(attack(1), 1);
  input.handle(state(), 100);
  input.handle({ type: "calibration", sent: false }, 200);
  input.handle({ type: "input_sync", request_id: 99, controller: state() }, 220);
  assert.equal(input.ready(249), true);
  assert.equal(input.sample(250), null);
  assert.equal(input.playing, false);
  assert.deepEqual(input.drain(250), []);
  input.handle(state(1, { light_count: 5 }), 251);
  input.handle(attack(5), 252);
  assert.equal(input.playing, false);
});

test("calibration response cancels input without treating completion as calibration success", () => {
  const input = start();
  input.handle(attack(1), 1);
  input.handle({
    type: "calibration_response",
    message: { type: "calibration_status", session_id: "boot-a", status: "COMPLETE" },
  }, 2);
  assert.equal(input.playing, false);
  assert.deepEqual(input.drain(3), []);
});

test("late/mismatched sync replies cannot restart a stopped round", () => {
  const input = new ControllerInput();
  input.handle(state(), 0);
  input.begin(1, 1);
  input.stop();
  input.handle({ type: "input_sync", request_id: 1, controller: state() }, 2);
  assert.equal(input.playing, false);
  input.begin(2, 3);
  input.handle(state(1, { epoch: 2 }), 4);
  input.handle({ type: "input_sync", request_id: 2, controller: state() }, 5);
  assert.equal(input.playing, false);
});

test("hardware queue overflow pauses explicitly, then a new sync safely recovers", () => {
  const input = start();
  input.attacks = new AttackQueue(2);
  for (const counter of [1, 2, 3]) input.handle(attack(counter), counter);
  assert.equal(input.playing, false);
  assert.match(input.reason, /overflow/i);
  assert.deepEqual(input.drain(4), []);
  start(input, state(4, { light_count: 3 }), 5, 2);
  input.handle(attack(4), 6);
  assert.equal(input.drain(7).length, 1);
});
