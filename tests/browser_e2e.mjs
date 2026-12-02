// Optional real-Chrome smoke test; uses only Node built-ins and the DevTools API.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const gameUrl = process.argv[2] ?? "http://127.0.0.1:8080";
const devtools = process.argv[3] ?? "http://127.0.0.1:9222";
const repo = process.argv[4] ?? fileURLToPath(new URL("../", import.meta.url));
const screenshot = process.argv[5];
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const target = await fetch(`${devtools}/json/new?about:blank`, { method: "PUT" }).then((r) => r.json());
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});
let nextId = 0;
const pending = new Map();
const pageErrors = [];
const fixtures = [];
socket.addEventListener("message", ({ data }) => {
  const packet = JSON.parse(data);
  if (packet.method === "Runtime.exceptionThrown") pageErrors.push(packet.params.exceptionDetails);
  const request = pending.get(packet.id);
  if (!request) return;
  pending.delete(packet.id);
  clearTimeout(request.timer);
  if (packet.error) request.reject(new Error(JSON.stringify(packet.error)));
  else request.resolve(packet.result);
});
function cdp(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error(`DevTools timeout: ${method}`));
    }, 5000);
    pending.set(id, { resolve, reject, timer });
    socket.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function wait(expression, timeout = 4000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const value = await evaluate(expression);
    if (value) return value;
    await sleep(30);
  }
  throw new Error(`Browser wait timed out: ${expression}`);
}
const click = (id) => evaluate(`document.getElementById(${JSON.stringify(id)}).click()`);
const running = "document.getElementById('overlay').hidden";
const paused = "document.getElementById('round-title').textContent === 'Round paused'";
const ready = "document.getElementById('connection').textContent === 'Controller ready'";
const counts = () => evaluate("[__probe.projectiles.filter(p => p.power === 1).length, __probe.projectiles.filter(p => p.power === 2).length]");
const clearShots = () => evaluate("__probe.projectiles = []");
async function key(code, down, repeat = false) {
  const value = {
    KeyA: ["a", 65], KeyD: ["d", 68], Space: [" ", 32], ShiftLeft: ["Shift", 16],
  }[code];
  await cdp("Input.dispatchKeyEvent", {
    type: down ? "keyDown" : "keyUp", code, key: value[0],
    windowsVirtualKeyCode: value[1], autoRepeat: repeat,
  });
}
async function touch(control, endType = "touchEnd") {
  const point = await evaluate(`(() => {
    const r = document.querySelector('[data-control="${control}"]').getBoundingClientRect();
    return {x: r.x + r.width / 2, y: r.y + r.height / 2};
  })()`);
  await cdp("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ ...point, id: 1 }] });
  await sleep(80);
  await cdp("Input.dispatchTouchEvent", { type: endType, touchPoints: [] });
  await sleep(60);
}
function fixture(scenario, duration) {
  const args = ["-u", "-m", "server.demo_controller", "--calibrated", "--scenario", scenario,
    "--duration", String(duration)];
  const child = process.platform === "win32"
    ? spawn("wsl.exe", ["--cd", repo, ".venv/bin/python", ...args], { windowsHide: true })
    : spawn(`${repo}/.venv/bin/python`, args, { cwd: repo });
  let output = "";
  child.stdout.on("data", (data) => { output += data; });
  child.stderr.on("data", (data) => { output += data; });
  const completion = new Promise((resolve, reject) => {
    child.on("error", reject);
    child.on("exit", (code) => {
      if (code !== 0) reject(new Error(`Fixture failed (${code}): ${output}`));
      else resolve(output.trim());
    });
  });
  completion.catch(() => {});
  fixtures.push(completion);
  return completion;
}

try {
  await cdp("Runtime.enable");
  await cdp("Page.enable");
  await cdp("Emulation.setDeviceMetricsOverride", {
    width: 1360, height: 1000, deviceScaleFactor: 1, mobile: false,
  });
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {
    const probe = window.__probe = {projectiles: [], messages: [], x: 480};
    const push = Array.prototype.push;
    Array.prototype.push = function(...items) {
      for (const item of items) {
        if (item && item.y === 443 && (item.power === 1 || item.power === 2) && typeof item.vx === 'number') {
          push.call(probe.projectiles, {power: item.power, x: item.x, at: performance.now()});
        }
      }
      return push.apply(this, items);
    };
    const translate = CanvasRenderingContext2D.prototype.translate;
    CanvasRenderingContext2D.prototype.translate = function(x, y) {
      if (y === 468) probe.x = x;
      return translate.call(this, x, y);
    };
    const NativeSocket = window.WebSocket;
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args);
        this.addEventListener('message', ({data}) => push.call(probe.messages, JSON.parse(data)));
      }
    };
    Math.random = () => 0.5;
  })()` });
  await cdp("Page.navigate", { url: gameUrl });
  await cdp("Page.bringToFront");
  await wait("document.readyState === 'complete' && document.getElementById('play') && !document.getElementById('play').disabled");
  await click("play");
  await wait(running);
  const initialX = await evaluate("__probe.x");
  await key("KeyA", true);
  await sleep(120);
  await key("KeyA", false);
  const leftX = await evaluate("__probe.x");
  assert.ok(leftX < initialX);
  await sleep(120);
  assert.ok(Math.abs(await evaluate("__probe.x") - leftX) < 1);
  await key("KeyD", true);
  await sleep(140);
  await key("KeyD", false);
  assert.ok(await evaluate("__probe.x") > leftX);

  await clearShots();
  await key("Space", true);
  await sleep(350);
  await key("Space", true, true);
  assert.deepEqual(await counts(), [0, 0]);
  await key("Space", false);
  await wait("__probe.projectiles.length === 1");
  assert.deepEqual(await counts(), [1, 0]);

  await clearShots();
  await key("Space", true);
  await sleep(250);
  await key("ShiftLeft", true);
  await sleep(180);
  await key("ShiftLeft", false);
  assert.deepEqual(await counts(), [0, 0]);
  await key("Space", false);
  await wait("__probe.projectiles.length === 3");
  assert.deepEqual(await counts(), [0, 3]);
  await clearShots();
  await key("Space", true);
  await evaluate("window.dispatchEvent(new Event('blur'))");
  await key("Space", false);
  await wait(paused);
  assert.deepEqual(await counts(), [0, 0]);
  await click("play");
  await wait(running);
  console.log("PASS desktop keyboard movement, neutral, auto-repeat, release/peak timing, blur cancellation");

  await click("mode-controller");
  await wait("document.getElementById('connection').textContent === 'Controller disconnected'");
  assert.equal(await evaluate("document.getElementById('calibrate').disabled"), true);
  assert.match(await evaluate("document.getElementById('calibration-prompt').textContent"), /not implemented/i);
  await clearShots();
  const normal = fixture("normal", 3.6);
  await wait(ready);
  await click("play");
  await wait(running);
  await wait("__probe.messages.some(m => m.type === 'controller' && m.sample?.squeeze === 'LIGHT')");
  assert.deepEqual(await counts(), [0, 0]);
  await wait("__probe.projectiles.some(p => p.power === 1)");
  await wait("__probe.messages.some(m => m.type === 'controller' && m.sample?.squeeze === 'STRONG')");
  assert.deepEqual(await counts(), [1, 0]);
  await wait("__probe.projectiles.filter(p => p.power === 2).length === 3");
  console.log(await normal);
  await wait(paused);
  assert.deepEqual(await counts(), [1, 3]);
  const disconnectedX = await evaluate("__probe.x");
  await sleep(100);
  assert.equal(await evaluate("__probe.x"), disconnectedX);
  console.log("PASS real Python fixture -> UDP -> backend -> WebSocket -> browser movement and projectile effects");

  await clearShots();
  const recovery = fixture("normal", 1.8);
  await wait(ready);
  await sleep(950);
  assert.equal(await evaluate(paused), true);
  assert.deepEqual(await counts(), [0, 0]);
  await click("play");
  await wait(running);
  await sleep(150);
  assert.deepEqual(await counts(), [0, 0]);
  console.log(await recovery);
  await wait(paused);
  console.log("PASS reconnection/manual resume discards attacks received while inactive");

  await clearShots();
  const faults = fixture("all", 5.4);
  await wait(ready);
  await click("play");
  await wait(running);
  await wait(paused);
  await wait(ready);
  await click("play");
  await wait(running);
  await wait("__probe.projectiles.filter(p => p.power === 2).length === 3");
  assert.deepEqual(await counts(), [0, 3]);
  await wait(paused);
  await wait(ready);
  await click("play");
  await wait(running);
  console.log(await faults);
  await wait(paused);
  assert.deepEqual(await counts(), [1, 3]);
  console.log("PASS real loss/duplicate/reorder/pause/restart fixture, epochs, and no phantom recovery attacks");

  await cdp("Emulation.setDeviceMetricsOverride", {
    width: 390, height: 844, deviceScaleFactor: 1, mobile: true,
  });
  await cdp("Emulation.setTouchEmulationEnabled", { enabled: true });
  await cdp("Page.navigate", { url: gameUrl });
  await wait("document.readyState === 'complete' && document.getElementById('play') && !document.getElementById('play').disabled");
  await click("play");
  await wait(running);
  await touch("light");
  assert.deepEqual(await counts(), [1, 0]);
  await clearShots();
  await touch("strong", "touchCancel");
  assert.deepEqual(await counts(), [0, 0]);
  await touch("strong");
  assert.deepEqual(await counts(), [0, 3]);
  const mobileX = await evaluate("__probe.x");
  await touch("left");
  assert.ok(await evaluate("__probe.x") < mobileX);
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  if (screenshot) {
    const { data } = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
    await writeFile(screenshot, Buffer.from(data, "base64"));
  }
  await click("calibrate");
  await wait(paused);
  assert.equal(await evaluate("document.getElementById('play').disabled"), true);
  assert.match(await evaluate("document.getElementById('calibration-prompt').textContent"), /practice/i);
  assert.deepEqual(pageErrors, []);
  console.log("PASS mobile touch release, cancellation, movement, layout, and no uncaught browser exceptions");
} catch (error) {
  console.error("Browser exceptions:", JSON.stringify(pageErrors));
  console.error(await evaluate("document.body.innerText").catch(() => "Page unavailable"));
  throw error;
} finally {
  await Promise.allSettled(fixtures);
  await cdp("Page.close").catch(() => {});
  socket.close();
}
