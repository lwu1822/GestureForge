// Browser-side rendering of discrete, firmware-generated feedback events.
export const CUES = Object.freeze({
  MOVEMENT: [[640, 45, 0]],
  LIGHT: [[880, 90, 0]],
  STRONG: [[440, 210, 0]],
  COMBINED: [[660, 80, 0], [990, 110, 125]],
});
export function nextCue(previous, current) {
  if (!previous?.calibrated || !current?.calibrated ||
      previous.feedback_output !== 'AUDIO' || current.feedback_output !== 'AUDIO' ||
      !Number.isInteger(previous.feedback_event_id) || !Number.isInteger(current.feedback_event_id) ||
      !Number.isInteger(current.feedback_event_ms) || !Number.isInteger(current.timestamp)) return null;
  const delta = (current.feedback_event_id - previous.feedback_event_id) >>> 0;
  const age = (current.timestamp - current.feedback_event_ms) >>> 0;
  return delta > 0 && delta < 0x80000000 && age <= 500 &&
    Object.hasOwn(CUES, current.feedback_event) ? current.feedback_event : null;
}
export class FeedbackOutput {
  constructor({panel, haptic, audio, status, socket, now = () => performance.now()}) {
    Object.assign(this, {panel, haptic, audio, status, socket, now});
    this.sample = null; this.pending = null; this.notice = ''; this.context = null;
    this.nodes = new Set(); this.generation = 0; this.unlocking = false;
    haptic.addEventListener('click', () => this.choose('HAPTIC'));
    audio.addEventListener('click', () => this.choose('AUDIO'));
  }
  stop() {
    for (const node of this.nodes) { try { node.stop(); } catch {} }
    this.nodes.clear();
  }
  reset() {
    this.generation++; this.unlocking = false;
    this.stop(); this.sample = null; this.pending = null; this.notice = '';
  }
  supported(sample = this.sample) {
    return ['HAPTIC', 'AUDIO'].includes(sample?.feedback_output);
  }
  async choose(mode) {
    if (!this.supported() || this.pending || this.unlocking || this.socket()?.readyState !== 1) return;
    if (mode === 'HAPTIC' && this.sample.haptic_status !== 'OK') return;
    const generation = this.generation;
    this.notice = '';
    if (mode === 'AUDIO') {
      this.unlocking = true;
      try {
        const Audio = globalThis.AudioContext || globalThis.webkitAudioContext;
        if (!Audio) throw new Error('Web Audio unavailable');
        if (!this.context || this.context.state === 'closed') this.context = new Audio();
        await this.context.resume();
        if (this.context.state !== 'running') throw new Error('Audio suspended');
      } catch {
        if (generation === this.generation) this.notice = 'Audio unavailable; check browser sound permissions and click Audio again.';
        return;
      } finally { if (generation === this.generation) this.unlocking = false; }
    } else this.stop();
    if (generation !== this.generation || !this.supported() || this.socket()?.readyState !== 1) return;
    if (this.sample.feedback_output === mode) {
      if (mode === 'AUDIO') this.play('LIGHT'); // audible browser unlock confirmation
      return;
    }
    this.pending = {mode, start: this.now(), last: -Infinity};
    this.tick(this.now());
  }
  tick(now) {
    if (!this.pending) return;
    if (now - this.pending.start > 3500) {
      this.pending = null;
      this.notice = 'Switch not confirmed. Check controller connection and try again.';
      return;
    }
    const socket = this.socket();
    if (socket?.readyState === 1 && now - this.pending.last >= 400) {
      try {
        socket.send(JSON.stringify({type: 'feedback_output', mode: this.pending.mode}));
        this.pending.last = now;
      } catch { this.pending = null; this.notice = 'Switch not sent; reconnect and retry.'; }
    }
  }
  observe(sample) {
    if (!sample) { this.reset(); return; }
    const previous = this.sample;
    this.sample = sample;
    if (this.pending && sample.feedback_output === this.pending.mode) {
      const mode = this.pending.mode;
      this.pending = null; this.notice = '';
      if (mode === 'AUDIO' && this.context?.state === 'running' && !document.hidden) this.play('LIGHT');
    }
    if (sample.feedback_output !== 'AUDIO' || !sample.calibrated) this.stop();
    const cue = nextCue(previous, sample);
    if (cue && this.pending?.mode !== 'HAPTIC' && this.context?.state === 'running' && !document.hidden) this.play(cue);
  }
  play(cue) {
    // Attacks preempt earlier cues; movement never cuts off an attack.
    if (cue === 'MOVEMENT' && this.nodes.size) return;
    this.stop();
    const ctx = this.context;
    const start = ctx.currentTime + 0.005;
    for (const [hz, ms, offset] of CUES[cue]) {
      const oscillator = ctx.createOscillator();
      const gain = ctx.createGain();
      const begin = start + offset / 1000, end = begin + ms / 1000;
      oscillator.type = 'sine'; oscillator.frequency.value = hz;
      gain.gain.setValueAtTime(0, begin);
      gain.gain.linearRampToValueAtTime(0.10, begin + 0.008);
      gain.gain.linearRampToValueAtTime(0, end);
      oscillator.connect(gain); gain.connect(ctx.destination);
      this.nodes.add(oscillator);
      oscillator.onended = () => { this.nodes.delete(oscillator); oscillator.disconnect(); gain.disconnect(); };
      oscillator.start(begin); oscillator.stop(end + 0.005);
    }
  }
  render(source, sample, now) {
    this.panel.hidden = source !== 'controller';
    if (source !== 'controller') return;
    if (!sample && this.sample) this.reset();
    this.tick(now);
    const supported = this.supported(sample);
    const ready = supported && this.socket()?.readyState === 1 && !this.pending && !this.unlocking;
    this.haptic.disabled = !ready || sample?.haptic_status !== 'OK'; this.audio.disabled = !ready;
    this.haptic.setAttribute('aria-pressed', String(supported && sample.feedback_output === 'HAPTIC'));
    this.audio.setAttribute('aria-pressed', String(supported && sample.feedback_output === 'AUDIO'));
    const message = !sample ? 'Connect the controller to choose feedback.' : !supported ? 'Upload the audio-enabled firmware to use this switch.' :
      this.notice || (this.unlocking ? 'Enabling browser audio…' : this.pending ? `Switching to ${this.pending.mode.toLowerCase()}…` :
      sample.feedback_output === 'AUDIO' ? (this.context?.state === 'running' ? `Audio active · computer speakers; motor playback off (driver ${sample.haptic_status || 'unknown'}).` : 'Audio selected on controller. Click Audio to enable sound in this tab.') :
      `Haptic selected · driver ${sample.haptic_status || 'unknown'}.`);
    if (this.status.textContent !== message) this.status.textContent = message;
  }
}
