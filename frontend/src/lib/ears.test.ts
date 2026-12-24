import { describe, expect, it } from 'vitest';
import { Ears, KEEP_S, wav } from './ears';

/** A microphone that hears what the test says. */
function microphone(rate: number) {
  const node = () => ({ connect: (x: unknown) => x, disconnect: () => undefined, gain: { value: 1 }, onaudioprocess: null as null | ((e: unknown) => void) });
  const tap = node();
  const ctx = { sampleRate: rate, destination: node(), createMediaStreamSource: node, createScriptProcessor: () => tap, createGain: node };
  let stopped = false;
  let beats = 0;
  const stream = { getTracks: () => [{ stop: () => (stopped = true) }] };
  const ears = new Ears(ctx as unknown as AudioContext, stream as unknown as MediaStream, () => beats++);
  const hear = (x: Float32Array) => tap.onaudioprocess!({ inputBuffer: { getChannelData: () => x } });
  return { ears, hear, beats: () => beats, stopped: () => stopped };
}

describe('Ears', () => {
  it('ritaglia la frase dai suoni appena sentiti', () => {
    const { ears, hear, beats } = microphone(100);
    hear(new Float32Array(50).fill(0));
    hear(new Float32Array(50).fill(0.5));
    expect(ears.now).toBe(100);
    expect(ears.level).toBeCloseTo(0.5);
    expect(beats()).toBe(2);
    const clip = ears.clip(48, 53);
    expect([...clip]).toEqual([0, 0, 16383, 16383, 16383]);
  });

  it('ricorda solo gli ultimi secondi', () => {
    const { ears, hear } = microphone(100);
    for (let s = 0; s < KEEP_S + 3; s++) hear(new Float32Array(100).fill(s / 100));
    const clip = ears.clip(0);
    expect(clip.length).toBe(KEEP_S * 100);
    expect(clip[0]).toBe(Math.trunc(0.03 * 32767));
    expect(clip.at(-1)).toBe(Math.trunc(((KEEP_S + 2) / 100) * 32767));
  });

  it('chiude il microfono', () => {
    const { ears, stopped } = microphone(100);
    ears.close();
    expect(stopped()).toBe(true);
  });
});

describe('wav', () => {
  it('scrive un file che ogni modello sa leggere', async () => {
    const b = new DataView(await wav(new Int16Array([1, -1, 300]), 24000).arrayBuffer());
    const text = (at: number, n: number) => String.fromCharCode(...new Uint8Array(b.buffer, at, n));
    expect([text(0, 4), text(8, 8), text(36, 4)]).toEqual(['RIFF', 'WAVEfmt ', 'data']);
    expect([b.getUint32(4, true), b.getUint32(24, true), b.getUint32(28, true), b.getUint32(40, true)]).toEqual([42, 24000, 48000, 6]);
    expect([b.getInt16(44, true), b.getInt16(46, true), b.getInt16(48, true)]).toEqual([1, -1, 300]);
  });
});
