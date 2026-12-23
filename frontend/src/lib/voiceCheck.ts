/**
 * "Is the owner talking?" for one utterance of the Ultron window.
 *
 * The browser ears POST the sentence as raw 16-bit mono PCM to
 * /v1/ultron/voice/check, which answers { owner, score, too_short? }. With the
 * local Whisper ears the same answer comes together with the words.
 *
 * The server decides about short clips too: normally they pass (they can't be
 * judged), but while a send/post/PC action waits for a yes they don't (#81).
 * A broken check fails open: it must never make Ultron deaf.
 */

/** owner: answer it. short: rejected only because it was too short to judge. */
export type Verdict = { owner: boolean; short: boolean };

/** The server's answer. Without one, whoever speaks is the owner. */
export const verdict = (d: { owner?: boolean; too_short?: boolean }): Verdict => ({ owner: d.owner !== false, short: d.too_short === true });

const OWNER: Verdict = { owner: true, short: false };
// A hung server must not hang the reply: give up and fail open (the check takes ~0.3 s).
const CHECK_TIMEOUT_MS = 2000;

/** Server voice check of raw 16-bit mono PCM at `rate` Hz. */
export async function checkOwnerPcm(pcm: Int16Array<ArrayBuffer>, rate: number): Promise<Verdict> {
  try {
    const r = await fetch(`/v1/ultron/voice/check?rate=${rate}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: pcm,
      signal: AbortSignal.timeout(CHECK_TIMEOUT_MS),
    });
    return verdict(await r.json());
  } catch (e) {
    console.warn('[ultron] voice check failed:', e);
    return OWNER;
  }
}

/** No audio for an utterance (no mic buffer): an empty
 * clip, which the server lets through unless a yes is pending. */
export const checkNoAudio = (): Promise<Verdict> => checkOwnerPcm(new Int16Array(0), 16000);

/** What the window shows for a sentence it didn't act on. */
export const ignoredNote = (said: string, v: Verdict): string =>
  v.short
    ? `Non ho agito su “${said}”: troppo breve per capire che sei tu. Di' qualcosa in più, come “sì, per favore, Ultron” o “no, annulla”, oppure scrivilo.`
    : `Ignorato “${said}” (non è la tua voce).`;
