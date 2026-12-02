const MOVE_DEAD_ZONE = 0.10;
const MOVE_EXPONENT = 1.3;
const MAX_MOVE_SPEED = 650;
// AI-implemented file by OpenAI Codex for GestureForge.
export const ARENA = { width: 960, height: 530, playerY: 468, duration: 45 };

// const NORMAL_DELAY = 0.12;
const RELEASE_TIME = 0.1;

// export function resetSqueeze(round) {
//   round.squeeze = { armed: false, released: 0, lightFor: 0 };
// }
export function resetSqueeze(round) {
  round.squeeze = {
    armed: false,
    released: 0,
    peak: "NONE"
  };
}

export function createRound() {
  const round = {
    playerX: ARENA.width / 2,
    remaining: ARENA.duration,
    score: 0,
    hits: 0,
    missed: 0,
    attacks: 0,
    nextTarget: 0.3,
    spawnCount: 0,
    targets: [],
    pulses: [],
    bursts: [],
    flash: 0,
  };
  resetSqueeze(round);
  return round;
}

function fire(round, strong) {
  for (const direction of strong ? [-0.8, -0.6, -0.4, -0.2, 0, 0.2, 0.4, 0.6, 0.8] : [0]) {
    round.pulses.push({
      x: round.playerX, y: ARENA.playerY - 25, vx: direction * 390, power: strong ? 2 : 1,
    });
  }
  round.attacks += 1;
  round.flash = 0.18;
  resetSqueeze(round);
}

// function updateSqueeze(round, squeeze, dt) {
//   const trigger = round.squeeze;
//   if (squeeze === "NONE") {
//     if (trigger.armed && trigger.lightFor > 0) {
//       fire(round, false);
//       return;
//     }
//     trigger.released += dt;
//     trigger.lightFor = 0;
//     if (trigger.released >= RELEASE_TIME) trigger.armed = true;
//     return;
//   }
//   trigger.released = 0;
//   if (!trigger.armed) return;

//   if (squeeze === "STRONG") {
//     fire(round, true);
//   } else if (squeeze === "LIGHT") {
//     trigger.lightFor += dt;
//     if (trigger.lightFor >= NORMAL_DELAY) fire(round, false);
//   }
// }

function updateSqueeze(round, squeeze, dt) {
  const trigger = round.squeeze;

  // Confirm that the player has released the squeeze.
  if (squeeze === "NONE") {
    trigger.released = Math.min(
      RELEASE_TIME,
      trigger.released + dt
    );

    // Ignore brief pressure dropouts.
    if (trigger.released < RELEASE_TIME) return;

    // Fire once, using the highest recorded category.
    if (trigger.armed && trigger.peak !== "NONE") {
      fire(round, trigger.peak === "STRONG");
    }

    // Ready for the next physical squeeze.
    round.squeeze.armed = true;
    round.squeeze.released = RELEASE_TIME;
    return;
  }

  trigger.released = 0;

  // Require a confirmed release before accepting a press.
  if (!trigger.armed) return;

  // Upgrade the stored category, but never downgrade it.
  if (squeeze === "STRONG") {
    trigger.peak = "STRONG";
  } else if (
    squeeze === "LIGHT" &&
    trigger.peak === "NONE"
  ) {
    trigger.peak = "LIGHT";
  }
}


function spawnTarget(round, random, difficulty) {
  round.spawnCount += 1;
  const shielded = round.spawnCount % 5 === 0;
  round.targets.push({
    x: 45 + random() * (ARENA.width - 90),
    y: -30,
    radius: shielded ? 23 : 18,
    shielded,
    hp: shielded ? 2 : 1,
    speed: (shielded ? 80 : 105) + difficulty * 65,
  });
}

function updateTargets(round, dt) {
  for (const target of round.targets) target.y += target.speed * dt;
  for (const pulse of round.pulses) {
    pulse.x += pulse.vx * dt;
    pulse.y -= 670 * dt;
    for (const target of round.targets) {
      if (target.hp <= 0) continue;
      if (Math.hypot(pulse.x - target.x, pulse.y - target.y) > target.radius + 5) continue;
      target.hp -= pulse.power;
      pulse.spent = true;
      round.bursts.push({ x: target.x, y: target.y, time: 0.24, shielded: target.shielded });
      if (target.hp <= 0) {
        round.hits += 1;
        round.score += target.shielded ? 200 : 100;
      }
      break;
    }
  }

  round.targets = round.targets.filter((target) => {
    if (target.hp <= 0) return false;
    if (target.y + target.radius < ARENA.playerY) return true;
    round.missed += 1;
    return false;
  });
  round.pulses = round.pulses.filter((pulse) => !pulse.spent && pulse.y > -20 &&
    pulse.x > -20 && pulse.x < ARENA.width + 20);
  for (const burst of round.bursts) burst.time -= dt;
  round.bursts = round.bursts.filter((burst) => burst.time > 0);
}

function calculateVelocity(input) {
  // Preserve compatibility with motion-only inputs.
  const fallback =
    input.motion === "LEFT" ? -1 :
    input.motion === "RIGHT" ? 1 : 0;

  const rawTilt = Number.isFinite(input.tilt)
    ? input.tilt
    : fallback;

  const tilt = Math.max(-1, Math.min(1, rawTilt));
  const magnitude = Math.abs(tilt);

  // Ignore minor movements near neutral.
  if (magnitude <= MOVE_DEAD_ZONE) {
    return 0;
  }

  // Rescale the usable tilt range to [0, 1].
  const normalized =
    (magnitude - MOVE_DEAD_ZONE) /
    (1 - MOVE_DEAD_ZONE);

  // Nonlinear response for more precise aiming.
  const response = Math.pow(
    normalized,
    MOVE_EXPONENT
  );

  return Math.sign(tilt) *
         MAX_MOVE_SPEED *
         response;
}


export function advanceRound(round, input, dt, random = Math.random) {
  const step = Math.min(dt, round.remaining);
  if (step <= 0) return;
  round.remaining = Math.max(0, round.remaining - step);
  const velocity = calculateVelocity(input);

round.playerX = Math.max(
    30,
    Math.min(
        ARENA.width - 30,
        round.playerX + velocity * step
    )
);
  round.flash = Math.max(0, round.flash - step);
  updateSqueeze(round, input.squeeze, step);

  const difficulty = 1 - round.remaining / ARENA.duration;
  round.nextTarget -= step;
  if (round.nextTarget <= 0) {
    spawnTarget(round, random, difficulty);
    round.nextTarget += 0.96 - difficulty * 0.42;
  }
  updateTargets(round, step);
}
