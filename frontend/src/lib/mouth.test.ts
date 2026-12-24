import { describe, expect, it } from 'vitest';
import { Mouth, samples } from './mouth';

const body = (...pieces: number[][]) =>
  new ReadableStream<Uint8Array>({
    start(c) {
      for (const p of pieces) c.enqueue(new Uint8Array(p));
      c.close();
    },
  });

describe('samples', () => {
  it('ricompone i campioni spezzati tra un pezzo e l’altro', async () => {
    const next = samples(body([1, 0, 2], [0], [], [3, 0, 255, 255, 5], [0]));
    const all: number[] = [];
    for (let x = await next(); x; x = await next()) all.push(...x);
    expect(all).toEqual([1, 2, 3, -1, 5]);
  });
});

/** A sound card whose clock only moves when told to. */
function card() {
  const started: { at: number; stopped: boolean; end: () => void }[] = [];
  const node = { connect: (x: unknown) => x };
  const ctx = {
    currentTime: 1,
    state: 'running',
    destination: node,
    createAnalyser: () => ({ ...node, fftSize: 0 }),
    createBuffer: (_: number, n: number) => ({ getChannelData: () => new Float32Array(n) }),
    createBufferSource: () => {
      const src = {
        ...node,
        onended: null as null | (() => void),
        start: (at: number) => started.push({ at, stopped: false, end: () => src.onended?.() }),
        stop: () => (started.find((s) => !s.stopped)!.stopped = true),
      };
      return src;
    },
  };
  return { ctx, started, mouth: new Mouth(ctx as unknown as AudioContext) };
}

describe('Mouth', () => {
  const half = new Int16Array(12000); // half a second at 24 kHz

  it('mette i pezzi uno dopo l’altro, senza buchi', () => {
    const { started, mouth } = card();
    mouth.push(half, 24000);
    mouth.push(half, 24000);
    expect(started[0].at).toBeCloseTo(1.04);
    expect(started[1].at).toBeCloseTo(1.54);
  });

  it('dopo un ritardo riparte da adesso', () => {
    const { ctx, started, mouth } = card();
    mouth.push(half, 24000);
    ctx.currentTime = 5;
    mouth.push(half, 24000);
    expect(started[1].at).toBeCloseTo(5.04);
  });

  it('ha finito quando è finito l’ultimo pezzo', async () => {
    const { started, mouth } = card();
    mouth.push(half, 24000);
    mouth.push(half, 24000);
    let over = false;
    void mouth.finished().then(() => (over = true));
    started[0].end();
    await Promise.resolve();
    expect(over).toBe(false);
    started[1].end();
    await Promise.resolve();
    expect(over).toBe(true);
    expect(mouth.speaking).toBe(false);
  });

  it('se lo fermi tace subito e nessuno resta ad aspettare', async () => {
    const { started, mouth } = card();
    mouth.push(half, 24000);
    mouth.push(half, 24000);
    const waiting = mouth.finished();
    mouth.stop();
    await waiting;
    expect(started.every((s) => s.stopped)).toBe(true);
    expect(mouth.speaking).toBe(false);
  });
});
