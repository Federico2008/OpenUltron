/** What the microphone hears: the last seconds of sound, kept as raw samples. */

export const KEEP_S = 25;
const BLOCK = 2048; // ~85 ms at 24 kHz

export class Ears {
  /** Loudness of the last block, 0..1. */
  level = 0;
  /** How many samples have been heard so far: the place of "now". */
  now = 0;
  private readonly buf: Float32Array;
  private readonly nodes: AudioNode[];

  /**
   * *beat* runs at every block, ~12 times a second. It is the window's clock while it listens: the
   * browser slows the timers of a hidden page down, never its microphone.
   * ponytail: ScriptProcessor is deprecated but needs no extra worklet file.
   */
  constructor(ctx: AudioContext, private readonly stream: MediaStream, beat: () => void) {
    this.rate = ctx.sampleRate;
    this.buf = new Float32Array(this.rate * KEEP_S);
    const src = ctx.createMediaStreamSource(stream);
    const tap = ctx.createScriptProcessor(BLOCK, 1, 1);
    const mute = ctx.createGain();
    mute.gain.value = 0;
    tap.onaudioprocess = (e) => {
      this.hear(e.inputBuffer.getChannelData(0));
      beat();
    };
    src.connect(tap).connect(mute).connect(ctx.destination);
    this.nodes = [src, tap, mute];
  }

  readonly rate: number;

  private hear(x: Float32Array): void {
    let sum = 0;
    const room = this.buf.length;
    for (let i = 0; i < x.length; i++) {
      sum += x[i] * x[i];
      this.buf[(this.now + i) % room] = x[i];
    }
    this.now += x.length;
    this.level = Math.sqrt(sum / x.length);
  }

  /** The samples from one place to another, as 16-bit numbers. */
  clip(from: number, to = this.now): Int16Array<ArrayBuffer> {
    const start = Math.max(0, Math.floor(from), this.now - this.buf.length);
    const pcm = new Int16Array(Math.max(0, Math.floor(to) - start));
    for (let i = 0; i < pcm.length; i++) pcm[i] = Math.max(-1, Math.min(1, this.buf[(start + i) % this.buf.length])) * 32767;
    return pcm;
  }

  close(): void {
    for (const n of this.nodes) n.disconnect();
    this.stream.getTracks().forEach((t) => t.stop());
  }
}

/** Samples as a WAV file, which any speech model can read. */
export function wav(pcm: Int16Array<ArrayBuffer>, rate: number): Blob {
  const head = new DataView(new ArrayBuffer(44));
  const text = (at: number, s: string) => [...s].forEach((c, i) => head.setUint8(at + i, c.charCodeAt(0)));
  text(0, 'RIFF');
  head.setUint32(4, 36 + pcm.byteLength, true);
  text(8, 'WAVEfmt ');
  head.setUint32(16, 16, true);
  head.setUint16(20, 1, true); // plain samples
  head.setUint16(22, 1, true); // one channel
  head.setUint32(24, rate, true);
  head.setUint32(28, rate * 2, true);
  head.setUint16(32, 2, true);
  head.setUint16(34, 16, true);
  text(36, 'data');
  head.setUint32(40, pcm.byteLength, true);
  return new Blob([head, pcm], { type: 'audio/wav' });
}
