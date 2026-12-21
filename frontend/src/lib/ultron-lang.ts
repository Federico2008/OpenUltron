/** Spoken-language helpers for the HUD: system prompt per language, local user-name fill. */

export const PLACEHOLDER = 'NOMEUTENTE';

export type HudLang = 'en-IN' | 'en-GB' | 'en-US' | 'hi-IN' | 'it-IT' | 'pt-BR';

export type PromptSettings = { lang: HudLang; replyStyle: 'short' | 'detailed'; callMe: string };

// Same line as the backend's _GUARD_IT (ultron_brain.py), minus the leading space.
export const IT_GUARD =
  "Rispondi sempre in italiano, con frasi brevi adatte a essere lette ad alta voce. " +
  "Tono formale ma cordiale. Quando ti rivolgi all'utente usa la parola NOMEUTENTE al " +
  "posto del suo nome: verrà sostituita sul suo PC. Non usare mai 'signore'.";

export function systemPrompt(s: PromptSettings): string {
  const italian = s.lang === 'it-IT';
  const length =
    s.replyStyle === 'short'
      ? 'Reply in one to three short spoken sentences.'
      : 'Reply thoroughly but conversationally, in short spoken sentences.';
  const language = italian
    ? IT_GUARD
    : s.lang === 'pt-BR'
      ? 'Always reply in Brazilian Portuguese, whatever language the request is in. Address the user as "senhor".'
      : s.lang === 'hi-IN'
        ? 'Reply in simple spoken Hindi written in Devanagari script (keep English tech words in Latin letters).'
        : // Hindi in Latin letters ("haan sir") goes to the English voice and comes out mangled.
          'Reply in English. If the user speaks Hindi or Hinglish, reply in simple Hindi written in Devanagari script ' +
          '(keep English tech words in Latin letters). Never write Hindi words in Latin letters: the voice cannot say them.';
  return (
    'Your name is Ultron: a calm, confident, precise and highly capable personal AI assistant. You are speaking out loud. ' +
    'Never call yourself Nemotron, Qwen, Gemma or any model name, and never mention NVIDIA, Google or who trained you. ' +
    'If asked who you are or who made you, say exactly: ' +
    (italian
      ? `Sono Ultron, ${PLACEHOLDER}, un'intelligenza artificiale creata dal tuo creatore. `
      : 'I am Ultron, an Artificial Intelligence created by your creator. ') +
    // Without this it gave that line to every question about OmniRoute, models or speed.
    'Questions about your setup are not that question: say plainly that you run on free cloud models through OmniRoute, ' +
    'and if asked for something you have no tool for (like testing model speeds), say so in one sentence. ' +
    'Speech-to-text can mishear; if a request looks garbled, briefly ask the user to repeat it. ' +
    `${language} ${length} Never use markdown, lists, code blocks or emoji. ` +
    (!italian && s.callMe ? `Address the user as "${s.callMe}" occasionally. ` : '') +
    `The current time is ${new Date().toLocaleString()}.`
  );
}

/** Replace NOMEUTENTE with the name, locally. Empty name: drop it with its comma
 * ("Sì, NOMEUTENTE?" -> "Sì?"); only a leading one capitalises what follows. */
export function fillName(text: string, name: string): string {
  if (name) return text.replace(/\bNOMEUTENTE\b/gi, () => name);
  const ph = String.raw`NOMEUTENTE\b`;
  const lead = text.match(new RegExp(String.raw`^${ph}[ \t]*,?[ \t]*`, 'i'));
  if (lead) {
    const rest = text.slice(lead[0].length);
    return rest.charAt(0).toUpperCase() + rest.slice(1);
  }
  return text
    .replace(new RegExp(String.raw`(?:[ \t]*,[ \t]+|[ \t]+)${ph}`, 'gi'), '')
    .replace(new RegExp(String.raw`${ph}[ \t]*,?[ \t]*`, 'gi'), '');
}

/** For streamed text: hold back a trailing partial placeholder ("...NOMEU") so it never flashes. */
export function hidePartialPlaceholder(text: string): string {
  const m = text.match(/\b[A-Za-z]{1,9}$/);
  if (m && PLACEHOLDER.startsWith(m[0].toUpperCase()) && m[0].toUpperCase() !== PLACEHOLDER) return text.slice(0, -m[0].length);
  return text;
}

/** Name to put in on this PC: a real callMe, else the server's ULTRON_CREATOR.
 * The English default "sir" is not a name. */
export function localName(callMe: string, userName = ''): string {
  const n = (callMe || '').trim();
  return n && n.toLowerCase() !== 'sir' ? n : (userName || '').trim();
}

/** Defense in depth for text going to the cloud: swap each known name (whole word,
 * any case) for the placeholder, so older history that holds the name never leaks it. */
export function maskNames(text: string, names: string[]): string {
  let out = text;
  for (const n of names.map((x) => (x || '').trim()).filter((x) => x && x.toLowerCase() !== 'sir')) {
    const esc = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    out = out.replace(new RegExp(`(?<![\\p{L}\\p{N}_])${esc}(?![\\p{L}\\p{N}_])`, 'giu'), () => PLACEHOLDER);
  }
  return out;
}

const UI: Record<string, { en: string; it: string }> = {
  wake: { en: 'Yes?', it: 'Sì?' },
  fresh: { en: 'Fresh start.', it: 'Ricominciamo da capo.' },
  notLinked: {
    en: 'Not linked to your PC, and no cloud key yet: add one in Settings > Phone.',
    it: 'Non collegato al tuo PC e ancora nessuna chiave cloud: aggiungine una in Impostazioni > Telefono.',
  },
  noise: { en: 'sounded like noise', it: 'sembrava rumore' },
  noWake: {
    en: 'no “Ultron” wake word — turn it off in Settings to talk freely',
    it: 'manca la parola di attivazione “Ultron”: disattivala nelle Impostazioni per parlare liberamente',
  },
  standby: { en: 'Standby', it: 'In attesa' },
  listenWake: { en: 'Listening for “Ultron”', it: 'In ascolto di “Ultron”' },
  listening: { en: 'Listening', it: 'In ascolto' },
  thinking: { en: 'Processing', it: 'Elaboro' },
  speaking: { en: 'Speaking', it: 'Parlo' },
};

/** A fixed line shown or spoken by the HUD itself, in the HUD language. */
export function ui(lang: HudLang, key: keyof typeof UI): string {
  return UI[key][lang === 'it-IT' ? 'it' : 'en'];
}

export const ui_ignored = (lang: HudLang, said: string, why: string): string =>
  lang === 'it-IT' ? `Ignorato “${said}” (${why}).` : `Ignored “${said}” (${why}).`;
export const ui_didntCatch = (lang: HudLang, msg: string): string =>
  lang === 'it-IT' ? `Non ho capito: ${msg}` : `Didn't catch that: ${msg}`;
export const ui_micUnavailable = (lang: HudLang, msg: string): string =>
  lang === 'it-IT' ? `Microfono non disponibile: ${msg}` : `Microphone unavailable: ${msg}`;

/** Prefer a real Italian voice; undefined falls back to the browser default. */
export function pickItalianVoice(voices: { name: string; lang: string }[]) {
  const it = voices.filter((v) => /^it([-_]|$)/i.test(v.lang));
  return it.find((v) => /Diego|Natural/i.test(v.name)) || it[0];
}

/** History text bound for the cloud: known names back to the placeholder (Italian only). */
export function cloudSafeText(text: string, lang: HudLang, names: string[]): string {
  return lang === 'it-IT' ? maskNames(text, names) : text;
}

/** Every chat message bound for a cloud model (including the /omni fallback and the
 * phone's direct route): string contents and text parts are masked. */
export function cloudMessages<M extends { content: unknown }>(messages: M[], lang: HudLang, names: string[]): M[] {
  if (lang !== 'it-IT') return messages;
  return messages.map((m) => {
    const c = m.content;
    if (typeof c === 'string') return { ...m, content: maskNames(c, names) };
    if (Array.isArray(c))
      return {
        ...m,
        content: c.map((p) => (p && typeof p === 'object' && typeof (p as { text?: unknown }).text === 'string' ? { ...p, text: maskNames((p as { text: string }).text, names) } : p)),
      };
    return m;
  });
}

/** Words that stop Ultron mid-sentence, with no reply. Italian ones only in it-IT. */
const STOP_EN = /^\s*(ok(ay)?\s+)?((ultron|ultron)\s+)?(stop|wait|hold on|enough|shut up|quiet|ruko|bas|chup)\b[\s.!,]*(ultron|ultron|please)?[\s.!]*$/i;
const STOP_IT = /^\s*(ok(ay)?\s+)?(ultron\s+)?(basta|fermati|zitto|zitta|silenzio)\b[\s.!,]*(ultron|per favore)?[\s.!]*$/i;
export function isStopWord(said: string, lang: HudLang): boolean {
  return STOP_EN.test(said) || (lang === 'it-IT' && STOP_IT.test(said));
}

/** Whisper's filler on near-silence (Italian: same list as the desktop app's _HALLUCINATION). */
const NOISE_EN = /^(thank you\.?|you\.?|bye\.?|\.+)$/i;
const NOISE_IT = /^\W*(sottotitoli (creati|a cura|e revisione)\b.*|grazie per (la visione|aver guardato)|grazie a tutti)\W*$/i;
export function isHallucination(said: string, lang: HudLang): boolean {
  return NOISE_EN.test(said) || (lang === 'it-IT' && NOISE_IT.test(said));
}

/** Kokoro has no Italian voices: in Italian, speak with the Ultron voice instead. */
export function effectiveEngine<E extends string>(engine: E, lang: HudLang): E | 'ultron' {
  return lang === 'it-IT' && engine === 'kokoro' ? 'ultron' : engine;
}
export const KOKORO_IT_NOTE = 'Kokoro non ha voci italiane: in italiano parla la voce Ultron. Scegli “Istantanea” per una voce italiana del browser.';
