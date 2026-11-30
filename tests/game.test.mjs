// AI-implemented file by OpenAI Codex for GestureForge.
import assert from "node:assert/strict";
import { test } from "node:test";
import { ARENA, createRound, advanceRound } from "../game/assets/arena.mjs";
import { CALIBRATION_STEPS, Simulator, calibrationStep } from "../game/assets/controller.mjs";

const neutral = { motion: "NEUTRAL", squeeze: "NONE" };
const light = { motion: "LEFT", squeeze: "LIGHT" };
const strong = { motion: "RIGHT", squeeze: "STRONG" };

function advance(round, input, seconds) {
  for (let remaining = seconds; remaining > 0.00001; remaining -= 0.02) {
    advanceRound(round, input, Math.min(0.02, remaining), () => 0.5);
  }
}

test("motion and attack can happen together, with one attack per squeeze", () => {
  const round = createRound();
  advance(round, neutral, 0.12);
  advance(round, light, 0.34);
  assert.ok(round.playerX < ARENA.width / 2);
  assert.equal(round.attacks, 1);
  advance(round, light, 0.12);
  assert.equal(round.attacks, 1);
  advance(round, neutral, 0.04);
  advance(round, strong, 0.06);
  assert.equal(round.attacks, 1, "a brief neutral dropout does not re-arm");
  advance(round, neutral, 0.12);
  advance(round, strong, 0.04);
  assert.equal(round.attacks, 2);
  assert.equal(round.pulses.filter((pulse) => pulse.power === 2).length, 3);
});

test("a fast strong squeeze takes priority and a held input cannot fire at start", () => {
  const round = createRound();
  advance(round, strong, 0.28);
  assert.equal(round.attacks, 0);
  advance(round, neutral, 0.12);
  advance(round, light, 0.06);
  advance(round, strong, 0.04);
  assert.equal(round.attacks, 1);
  assert.equal(round.pulses.length, 3);
});

test("a short light tap fires once at release", () => {
  const round = createRound();
  advance(round, neutral, 0.12);
  advance(round, light, 0.04);
  assert.equal(round.attacks, 0);
  advance(round, neutral, 0.02);
  assert.equal(round.attacks, 1);
  assert.equal(round.pulses[0].power, 1);
  advance(round, neutral, 0.2);
  assert.equal(round.attacks, 1);
});

test("a centered pulse hits a target and the round ends on the clock", () => {
  const round = createRound();
  round.targets.push({ x: ARENA.width / 2, y: 330, radius: 20, shielded: false, hp: 1, speed: 0 });
  advance(round, neutral, 0.12);
  advance(round, { ...neutral, squeeze: "LIGHT" }, 0.3);
  assert.equal(round.score, 100);
  assert.equal(round.hits, 1);
  advance(round, neutral, 46);
  assert.equal(round.remaining, 0);
  const x = round.playerX;
  advance(round, strong, 0.2);
  assert.equal(round.playerX, x);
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
  assert.equal(calibrationStep("TILT_RIGHT", 300), 2, "reported phase takes priority");
  assert.equal(calibrationStep(undefined, 2200), 1);
  assert.equal(calibrationStep(undefined, 11000), -1);
});
