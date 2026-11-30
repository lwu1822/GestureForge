// AI-implemented file by OpenAI Codex for GestureForge.
import { ARENA } from "./arena.mjs";

const { width, height, playerY } = ARENA;
const idleTargets = [
  { x: 132, y: 123, radius: 18, shielded: false, hp: 1 },
  { x: 773, y: 172, radius: 23, shielded: true, hp: 2 },
  { x: 829, y: 75, radius: 18, shielded: false, hp: 1 },
  { x: 219, y: 276, radius: 23, shielded: true, hp: 2 },
];

function path(ctx, points) {
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  for (const point of points.slice(1)) ctx.lineTo(...point);
}

function ring(ctx, x, y, radius) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
}

function makeBackdrop() {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const sky = ctx.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, "#172536");
  sky.addColorStop(1, "#0a111a");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, width, height);

  ctx.strokeStyle = "#29394b";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = 20; x < width; x += 46) {
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, height);
  }
  for (let y = 18; y < height; y += 46) {
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(width, y + 0.5);
  }
  ctx.stroke();

  const glow = ctx.createRadialGradient(width / 2, 260, 25, width / 2, 260, 470);
  glow.addColorStop(0, "#2b687439");
  glow.addColorStop(1, "#0a111a81");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, width, height);

  for (const radius of [92, 141, 204]) {
    ring(ctx, width / 2, 242, radius);
    ctx.strokeStyle = "#6c94ac36";
    ctx.stroke();
  }
  ctx.setLineDash([5, 7]);
  path(ctx, [[24, playerY], [width - 24, playerY]]);
  ctx.strokeStyle = "#76e6cc55";
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.strokeStyle = "#7595ad80";
  for (const [x, direction] of [[24, 1], [width - 24, -1]]) {
    for (const [y, vertical] of [[23, 1], [height - 23, -1]]) {
      path(ctx, [[x, y + 16 * vertical], [x, y], [x + 16 * direction, y]]);
      ctx.stroke();
    }
  }
  return canvas;
}

function drawTarget(ctx, target) {
  const { x, y, radius, shielded, hp } = target;
  ctx.save();
  ctx.translate(x, y);
  const color = shielded ? "#ffb567" : "#78dfec";
  ctx.strokeStyle = color;
  ctx.shadowColor = color;
  ctx.shadowBlur = 15;
  ctx.lineWidth = 2.3;
  ring(ctx, 0, 0, radius);
  ctx.fillStyle = shielded ? "#7e482d70" : "#25536570";
  ctx.fill();
  ctx.stroke();
  ctx.shadowBlur = 0;
  if (shielded && hp === 2) {
    ring(ctx, 0, 0, radius - 6);
    ctx.stroke();
  }
  ctx.rotate(Math.PI / 4);
  ctx.fillStyle = color;
  ctx.fillRect(-4, -4, 8, 8);
  ctx.restore();
}

function drawPlayer(ctx, round) {
  ctx.save();
  ctx.translate(round.playerX, playerY);
  ctx.shadowColor = "#65e3ca";
  ctx.shadowBlur = round.flash ? 26 : 11;
  path(ctx, [[0, -22], [26, 16], [9, 10], [0, 15], [-9, 10], [-26, 16]]);
  ctx.closePath();
  ctx.fillStyle = "#2a676b";
  ctx.fill();
  ctx.strokeStyle = "#9af3e2";
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.fillStyle = "#e1fffa";
  ctx.fillRect(-2, -8, 4, 13);
  ctx.restore();
}

export function createRenderer(canvas) {
  const ctx = canvas.getContext("2d");
  const backdrop = makeBackdrop();
  return function draw(round, ready) {
    ctx.drawImage(backdrop, 0, 0);
    for (const target of ready ? idleTargets : round.targets) drawTarget(ctx, target);
    for (const pulse of round.pulses) {
      ctx.strokeStyle = pulse.power === 2 ? "#ffba78" : "#9effdf";
      ctx.lineWidth = pulse.power === 2 ? 5 : 3;
      path(ctx, [[pulse.x, pulse.y], [pulse.x - pulse.vx * 0.019, pulse.y + 14]]);
      ctx.stroke();
    }
    for (const burst of round.bursts) {
      ctx.save();
      ctx.globalAlpha = Math.min(1, burst.time * 4);
      ctx.strokeStyle = burst.shielded ? "#ffc68e" : "#a1f2ff";
      ctx.lineWidth = 2;
      ring(ctx, burst.x, burst.y, 15 + (0.24 - burst.time) * 130);
      ctx.stroke();
      ctx.restore();
    }
    drawPlayer(ctx, round);
  };
}
