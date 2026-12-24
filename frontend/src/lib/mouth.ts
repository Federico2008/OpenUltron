/** Ultron's voice while it is still being made: pieces of sound, heard one right after the other. */

/** One sentence on its way from the server. */
export type Sound = {
  rate: number;
  /** The next samples (16 bit, mono), or null at the end. */
  next: () => Promise<Int16Array | null>;
};

/** Reads 16-bit samples from a body that arrives in pieces of any length. */
export function samples(body: ReadableStream<Uint8Array>): () => Promise<Int16Array | null> {
  const reader = body.getReader();
  let odd: number | null = null; // half a sample, waiting for its other byte
  return async () => {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return null;
      const had: number = odd === null ? 0 : 1;
      const bytes = new Uint8Array((value.length + had) & ~1);
      if (odd !== null && bytes.length) bytes[0] = odd;
      if (!bytes.length) {
        odd = value.length ? value[0] : odd;
        continue;
      }
      bytes.set(value.subarray(0, bytes.length - had), had);
      odd = (value.length + had) % 2 ? value[value.length - 1] : null;
      return new Int16Array(bytes.buffer);
    }
  };
}

const MARGIN_S = 0.04; // before the first sound, or after a piece that came late

export class Mouth {
  /** Everything Ultron says goes through here, so the orb can follow it. */
  readonly out: AnalyserNode;
  private playing = new Set<AudioBufferSourceNode>();
  private waiting: (() => void)[] = [];
  private end = 0; // when the sound queued so far is over (seconds of the context)

  constructor(private readonly ctx: AudioContext) {
    this.out = ctx.createAnalyser();
    this.out.fftSize = 1024;
    this.out.connect(ctx.destination);
  }

  get speaking(): boolean {
    return this.playing.size > 0;
  }

  /** False if the browser won't play sound yet (nobody has touched the page). */
  async ready(): Promise<boolean> {
    if (this.ctx.state !== 'running') await Promise.race([this.ctx.resume(), new Promise((r) => setTimeout(r, 1000))]).catch(() => undefined);
    return (this.ctx.state as string) === 'running';
  }

  /** Play these samples right after the ones before. */
  push(pcm: Int16Array, rate: number): void {
    if (!pcm.length) return;
    const buffer = this.ctx.createBuffer(1, pcm.length, rate);
    const x = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) x[i] = pcm[i] / 32768;
    const src = this.ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(this.out);
    src.onended = () => {
      this.playing.delete(src);
      if (!this.playing.size) this.waiting.splice(0).forEach((f) => f());
    };
    this.playing.add(src);
    this.end = Math.max(this.end, this.ctx.currentTime + MARGIN_S);
    src.start(this.end);
    this.end += pcm.length / rate;
  }

  /** Everything queued has been heard. */
  finished(): Promise<void> {
    return this.playing.size ? new Promise((r) => this.waiting.push(r)) : Promise.resolve();
  }

  stop(): void {
    for (const src of this.playing) {
      src.onended = null; // it may never come: the sound card can be asleep by then
      src.stop();
    }
    this.playing.clear();
    this.end = 0;
    this.waiting.splice(0).forEach((f) => f());
  }
}
