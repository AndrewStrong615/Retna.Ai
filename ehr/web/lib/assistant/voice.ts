// Plays the recorded clips (assistant/make_voice.py), one after the other. No voice service, no speechSynthesis: a browser may send that text to a server.
import CLIPS from "./clips.json";
import type { Clip } from "./answer";

type Entry = { at: number; secs: number; text: string };
const ALL = CLIPS as Record<string, Entry>, LEAD = 0.02;       // every clip begins this long before its first sound
export const words = (say: Clip[]) => say.map((c) => ALL[c].text).join(" ");
export const known = (say: Clip[]) => say.every((c) => ALL[c]);
const GAP = 0.1;                                              // between two clips

export type Playing = { text: string; until: number };      // until: Date.now() of its last sound
export class Voice {
  private ctx: AudioContext | null = null; private sound: AudioBuffer | null = null; private shift = 0; private nodes: AudioBufferSourceNode[] = [];
  playing: Playing | null = null; loaded: Promise<void> = Promise.resolve();      // done: it can speak, or it said that it cannot
  /** Inside a press (Start dictation): browsers let a page make sound only then. */
  open(failed: () => void) {
    if (this.ctx) { void this.ctx.resume(); return; }
    const ctx = this.ctx = new AudioContext();
    this.loaded = fetch(`${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/assistant/voice.mp3`).then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.arrayBuffer(); }).then((b) => ctx.decodeAudioData(b)).then((s) => {
      const x = s.getChannelData(0); let i = 0; while (i < x.length && Math.abs(x[i]) < 0.004) i++;       // an mp3 decoder may leave its own silence in front
      this.shift = Math.max(0, i / s.sampleRate - LEAD); this.sound = s;
    }).catch(() => { if (this.ctx === ctx) { void ctx.close(); this.ctx = null; failed(); } });                    // no voice then: the answer still stands on the screen
  }
  get ready() { return !!this.sound && this.ctx?.state === "running"; }
  /** Says the clips now; false = it cannot (not loaded, or a clip that does not exist: then nothing at all, never a part). */
  say(say: Clip[]): boolean {
    if (!this.ready || !say.length || !known(say)) return false;
    this.hush();
    const ctx = this.ctx!; let at = ctx.currentTime + 0.05; const begin = at;
    for (const [i, c] of say.entries()) {
      const { at: from, secs } = ALL[c], n = ctx.createBufferSource(); n.buffer = this.sound; n.connect(ctx.destination);
      n.start(at, from + this.shift, secs); this.nodes.push(n); at += secs + (/\.$/.test(ALL[c].text) || /^[A-Z].*\.$/.test(ALL[say[i + 1]]?.text ?? "") ? GAP : 0);
    }
    const late = (ctx.outputLatency || ctx.baseLatency || 0) * 1000;
    this.playing = { text: words(say), until: Date.now() + 50 + (at - begin) * 1000 + late };
    return true;
  }
  hush() { for (const n of this.nodes) try { n.stop(); } catch { /* had ended */ } this.nodes = []; if (this.playing && this.playing.until > Date.now()) this.playing.until = Date.now(); }
  close() { this.hush(); void this.ctx?.close(); this.ctx = null; this.sound = null; this.playing = null; }
}
