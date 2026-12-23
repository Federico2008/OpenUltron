/** Ultron's server is on this PC and serves this page: plain same-origin requests. */

export async function getJson<T>(path: string): Promise<T | null> {
  try {
    const r = await fetch(path);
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

/** Ultron's own voice (deep neural voice + metallic effect), as WAV. */
export async function ultronSpeech(text: string, signal?: AbortSignal): Promise<Blob> {
  const r = await fetch('/v1/ultron/speak', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text.slice(0, 1500) }),
    signal,
  });
  if (!r.ok) throw new Error(`voice ${r.status}`);
  return r.blob();
}

/** A recorded sentence to text, with the Whisper model on this PC. */
export async function transcribe(clip: Blob, language: string): Promise<string> {
  const form = new FormData();
  form.append('file', clip, 'frase.webm');
  form.append('language', language);
  const r = await fetch('/v1/speech/transcribe', { method: 'POST', body: form });
  const d = (await r.json().catch(() => ({}))) as { text?: string; detail?: string };
  if (!r.ok) throw new Error(d.detail || `errore ${r.status}`);
  return (d.text ?? '').trim();
}
