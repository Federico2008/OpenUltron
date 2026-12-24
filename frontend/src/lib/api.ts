/** Ultron's server is on this PC and serves this page: plain same-origin requests. */

import { samples, type Sound } from './mouth';

export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T | null> {
  try {
    const r = await fetch(path, { signal });
    return r.ok ? ((await r.json()) as T) : null;
  } catch {
    return null; // the server is restarting: the caller tries again later
  }
}

export async function send<T>(path: string, method: 'POST' | 'DELETE' = 'POST'): Promise<T | null> {
  try {
    const r = await fetch(path, { method });
    return r.ok ? ((await r.json()) as T) : null;
  } catch {
    return null;
  }
}

/** Ultron's own voice (deep neural voice + metallic effect), while it is being made. */
export async function ultronSpeech(text: string, signal?: AbortSignal): Promise<Sound> {
  const r = await fetch('/v1/ultron/speak', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text.slice(0, 1500) }),
    signal,
  });
  if (!r.ok) throw new Error(`voice ${r.status}`);
  const rate = Number(r.headers.get('X-Rate'));
  if (r.status === 204 || !r.body || !rate) return { rate: 24000, next: async () => null }; // nothing to say
  return { rate, next: samples(r.body) };
}

export type Heard = { text: string; owner?: boolean; too_short?: boolean };

/** A recorded sentence to text, with the Whisper model on this PC, and who said it. */
export async function transcribe(clip: Blob, language: string, signal?: AbortSignal): Promise<Heard> {
  const form = new FormData();
  form.append('file', clip, 'frase.wav');
  form.append('language', language);
  const r = await fetch('/v1/speech/transcribe', { method: 'POST', body: form, signal });
  const d = (await r.json().catch(() => ({}))) as Partial<Heard> & { detail?: string };
  if (!r.ok) throw new Error(d.detail || `errore ${r.status}`);
  return { ...d, text: (d.text ?? '').trim() };
}
