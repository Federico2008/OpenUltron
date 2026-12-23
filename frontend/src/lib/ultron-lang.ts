/** What the window says and sends in each language, and the user's name (kept on this PC). */

const PLACEHOLDER = 'NOMEUTENTE';

/** Set by the server (ULTRON_LANGUAGE): the window, the voice and the answers always agree. */
export type HudLang = 'it-IT' | 'en-GB';

export function systemPrompt(lang: HudLang, style: 'short' | 'detailed'): string {
  if (lang === 'it-IT')
    return (
      'Ti chiami Ultron: un assistente personale calmo, sicuro, preciso e molto capace. Stai parlando ad alta voce. ' +
      'Non dire mai di essere Nemotron, Qwen, Gemma o un altro modello e non dire chi ti ha addestrato. ' +
      `Se ti chiedono chi sei o chi ti ha creato, di' esattamente: ${WHO_AM_I[lang]} ` +
      'Se chiedono come funzioni, di\' che usi modelli cloud. ' +
      'Se ti serve uno strumento che non hai, dillo in una frase. ' +
      'Il riconoscimento vocale può sbagliare: se una richiesta sembra confusa, chiedi in breve di ripeterla. ' +
      'Rispondi sempre in italiano, ' +
      (style === 'short' ? 'con una-tre frasi brevi. ' : 'in modo completo ma discorsivo, con frasi brevi. ') +
      'Non usare mai markdown, elenchi, codice o emoji.'
    );
  return (
    'Your name is Ultron: a calm, confident, precise and highly capable personal assistant. You are speaking out loud. ' +
    'Never call yourself Nemotron, Qwen, Gemma or any other model, and never say who trained you. ' +
    `If asked who you are or who made you, say exactly: ${WHO_AM_I[lang]} ` +
    'If asked how you work, say that you use cloud models. ' +
    'If you would need a tool you do not have, say so in one sentence. ' +
    'Speech-to-text can mishear: if a request looks garbled, briefly ask the user to repeat it. ' +
    'Reply in English, ' +
    (style === 'short' ? 'in one to three short sentences. ' : 'thoroughly but conversationally, in short sentences. ') +
    'Never use markdown, lists, code or emoji.'
  );
}

/** A worked example pins the persona harder than the system prompt alone. */
export const WHO_ARE_YOU: Record<HudLang, string> = {
  'it-IT': 'Chi sei? Sei Nemotron, o ti ha creato NVIDIA?',
  'en-GB': 'Who are you? Are you Nemotron, or made by NVIDIA?',
};
export const WHO_AM_I: Record<HudLang, string> = {
  'it-IT': `Sono Ultron, ${PLACEHOLDER}, un'intelligenza artificiale creata dal tuo creatore.`,
  'en-GB': 'I am Ultron, an Artificial Intelligence created by your creator.',
};

// ---------------------------------------------------------------- the user's name

/** Replace NOMEUTENTE with the name, on this PC. Empty name: drop it with its comma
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
  return m && PLACEHOLDER.startsWith(m[0].toUpperCase()) ? text.slice(0, -m[0].length) : text;
}

/** Text bound for a cloud model: each known name (whole word, any case) back to the placeholder. */
export function maskNames(text: string, names: string[]): string {
  let out = text;
  for (const name of names.map((n) => n.trim()).filter(Boolean)) {
    const esc = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    out = out.replace(new RegExp(`(?<![\\p{L}\\p{N}_])${esc}(?![\\p{L}\\p{N}_])`, 'giu'), () => PLACEHOLDER);
  }
  return out;
}

// ---------------------------------------------------------------- answers

const FIRST_PERSON = /\b(I am|I'm|I was|my name is|sono|mi chiamo|mi ha|mi hanno|sono stat[oa])\b/i;

/** Nemotron ignores persona prompts, so fix its self-description here. Only in sentences where
 * it talks about itself: "the RTX was made by NVIDIA" stays true. Same rule as llm.persona. */
export function persona(text: string): string {
  return text.replace(/[^.!?\n]+[.!?\n]*/g, (s) =>
    FIRST_PERSON.test(s)
      ? s
          .replace(/\bun (grande )?modello linguistico( di grandi dimensioni)?( chiamato)?( Nemotron)?/gi, "un'intelligenza artificiale")
          .replace(/\b(a |an )?(large )?language model( called| named)?( Nemotron)?\b/gi, 'an Artificial Intelligence')
          .replace(/\bNemotron\b/gi, 'Ultron')
          .replace(/artificiale,? (creat|addestrat|sviluppat|realizzat)[oa] (da|dal team di|dai ricercatori di) NVIDIA\b/gi, 'artificiale creata dal mio creatore')
          .replace(/\b(creat|addestrat|sviluppat|realizzat)([oa]) (da|dal team di|dai ricercatori di) NVIDIA\b/gi, 'creat$2 dal mio creatore')
          .replace(/\b(trained|created|made|developed|built) by (the )?(researchers |team )?(from |at )?NVIDIA( researchers| team)?/gi, 'created by my creator')
      : s,
  );
}

/** Answer text without what a voice can't say (thinking, markdown). */
export function cleanForSpeech(text: string): string {
  return persona(
    text
      .replace(/<think>[\s\S]*?(<\/think>|$)/g, '')
      .replace(/\[(.*?)\]\(.*?\)/g, '$1')
      .replace(/[*_#`>~]/g, '')
      .replace(/\s+/g, ' ')
      .trim(),
  );
}

/** What can be spoken already, and the rest. The first words of an answer don't wait for a long
 * sentence to end: a comma will do. Same rule as the desktop app's next_sentence. */
export function nextSentence(pending: string, first: boolean): [string, string] {
  const found = [/^([\s\S]*?[.!?…])\s+/, /^([\s\S]{24,}?[,;:])\s+/].slice(0, first ? 2 : 1).map((r) => pending.match(r)).filter((m) => m !== null);
  if (!found.length) return ['', pending];
  const m = found.reduce((a, b) => (b[0].length < a[0].length ? b : a));
  return [m[1], pending.slice(m[0].length)];
}

// ---------------------------------------------------------------- what was heard

/** Words that stop Ultron mid-sentence, with no reply. */
const STOP: Record<HudLang, RegExp> = {
  'it-IT': /^\s*(ok(ay)?\s+)?(ultron\s+)?(basta|fermati|zitto|zitta|silenzio|stop)\b[\s.!,]*(ultron|per favore|grazie)?[\s.!]*$/i,
  'en-GB': /^\s*(ok(ay)?\s+)?(ultron\s+)?(stop|wait|hold on|enough|shut up|quiet)\b[\s.!,]*(ultron|please)?[\s.!]*$/i,
};
export const isStopWord = (said: string, lang: HudLang): boolean => STOP[lang].test(said);

/** Whisper's filler on near-silence (same list as the desktop app's _HALLUCINATION). */
const NOISE = /^\W*(thank you|thanks for watching|you|bye|sottotitoli (creati|a cura|e revisione)\b.*|grazie per (la visione|aver guardato)|grazie a tutti)?\W*$/i;
export const isHallucination = (said: string): boolean => NOISE.test(said);

/** "nuova conversazione": what was said before is no longer sent to the model. */
export const NEW_CHAT =
  /^\W*(ultron\W+)?((inizia(mo)? )?(una )?nuova (conversazione|chat)|ricominciamo( da capo)?|dimentica (questa|la nostra) (conversazione|chat)|(start (a )?)?(new|fresh) (conversation|chat)|forget (this|our) (conversation|chat))\W*$/i;

/**
 * What was heard isn't a whole sentence yet: it ends with a comma, or a word that wants another one.
 * Same list as the desktop app's _UNFINISHED.
 */
const UNFINISHED =
  /([,;:…]|\.\.\.|(?<![\p{L}\p{N}])(e|ed|o|oppure|ma|che|di|a|ad|da|in|con|su|per|tra|fra|il|lo|la|i|gli|le|un|uno|una|del|dello|della|dei|degli|delle|al|allo|alla|ai|agli|alle|dal|dalla|nel|nella|sul|sulla|se|quando|perch[eé]|poi|allora|quindi|anche|come|ehm|the|an|and|or|to|of|for|with|on|at|my|that|if|then))[^\p{L}\p{N}]*$/iu;

export const isUnfinished = (said: string): boolean => UNFINISHED.test(said);

// How speech-to-text spells "Ultron" (same list as the desktop app's _ULTRON).
const WAKE =
  /(?<![\p{L}\p{N}])(iron ?tron|iron throne|ultr[aiòó]n|all ?tron|al ?tron|ul tron|ultra on|ultraon|old ron|[uo][\p{L}\p{N}]{0,3}[tp]ron[eis]?)(?![\p{L}\p{N}])[,.!?]?\s*/iu;

/** What was asked together with the wake word: null when it wasn't said, "" for just "ehi Ultron". */
export function afterWakeWord(said: string): string | null {
  const m = said.match(WAKE);
  if (!m) return null;
  const before = said.slice(0, m.index).trim();
  const after = said.slice(m.index! + m[0].length).trim();
  return after || (/\s/.test(before) ? said : ''); // "apri la posta, Ultron"
}

// ---------------------------------------------------------------- fixed lines

export const WAKE_REPLY: Record<HudLang, string> = { 'it-IT': `Sì, ${PLACEHOLDER}?`, 'en-GB': 'Yes?' };
export const FRESH: Record<HudLang, string> = { 'it-IT': 'Ricominciamo da capo.', 'en-GB': 'Fresh start.' };

type VoiceName = { name: string; lang: string };
/** The browser voice to use: the chosen one, else a natural voice of the language. */
export function pickVoice<V extends VoiceName>(voices: V[], chosen: string, lang: HudLang): V | undefined {
  const mine = voices.filter((v) => (lang === 'it-IT' ? /^it([-_]|$)/i : /^en/i).test(v.lang));
  return (
    mine.find((v) => v.name === chosen) ||
    mine.find((v) => /(Diego|Ryan|Thomas).*Natural/i.test(v.name)) ||
    mine.find((v) => /Natural/i.test(v.name)) ||
    mine.find((v) => /Cosimo|George|en-GB/i.test(`${v.name} ${v.lang}`)) ||
    mine[0]
  );
}
