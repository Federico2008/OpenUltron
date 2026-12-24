/** Telling Ultron's own voice, coming back through the microphone, from the user's. */

const words = (s: string): string[] => s.toLowerCase().match(/[\p{L}\p{N}']+/gu) ?? [];
// The first 4 letters are enough: recognizers mishear a little.
const same = (heard: string, said: string) => heard === said || (heard.length >= 4 && said.startsWith(heard.slice(0, 4)));

/** Which heard words sit in a run of 3+ words that Ultron also said in a row. */
function repeated(heard: string[], said: string[]): boolean[] {
  const cut = new Array<boolean>(heard.length).fill(false);
  for (let i = 0; i < heard.length; i++) {
    for (let j = 0; j < said.length; j++) {
      let k = 0;
      while (i + k < heard.length && j + k < said.length && same(heard[i + k], said[j + k])) k++;
      if (k >= 3) cut.fill(true, i, i + k);
    }
  }
  return cut;
}

/**
 * Heard text that is Ultron's own words from the last seconds: 4+ words, 70% of them repeated in
 * order. You reusing a few of its words is not an echo. Same rule as the server's is_own_echo.
 */
export function isPastEcho(heard: string, said: string[]): boolean {
  const h = words(heard);
  return h.length >= 4 && repeated(h, words(said.join(' '))).filter(Boolean).length >= 0.7 * h.length;
}

/** While Ultron speaks (or has just stopped): at least half of the longer words are its own. */
export function isLiveEcho(heard: string, speaking: string): boolean {
  const said = words(speaking);
  const all = words(heard);
  const long = all.filter((w) => w.length > 3); // "the", "che", "di" match any reply
  if (!long.length) return all.length > 0 && all.every((w) => said.includes(w));
  return said.length > 0 && long.filter((w) => said.some((s) => same(w, s))).length / long.length >= 0.5;
}

/** Cut Ultron's own words out of what was heard when you talk over the end of a reply. */
export function cutEcho(heard: string, speaking: string): string {
  const tokens = heard.match(/\S+/g) ?? [];
  const cut = repeated(tokens.map((t) => words(t).join('')), words(speaking));
  return tokens.filter((_, i) => !cut[i]).join(' ');
}

/** A short answer ("sì", "invia") right after Ultron stops is the user, even if the reply had that word. */
export const isShortAnswer = (heard: string): boolean =>
  /^\s*(sì|si|no|ok|okay|va bene|certo|conferm[oa]|invia|manda|annulla|stop|basta|send|yes|yeah|cancel|nope)(?![\p{L}\p{N}])/iu.test(heard);

/**
 * You talking over Ultron (so it should stop): 3+ real words, under 30% of them words it is
 * saying now. Fewer words, or its own voice misheard, keep it talking; stop words are handled
 * separately. Same rule as the desktop app's is_barge_in.
 */
export function isBargeIn(heard: string, speaking: string): boolean {
  const said = words(speaking);
  const long = words(heard).filter((w) => w.length > 3);
  const mine = long.filter((w) => said.some((s) => s === w || s.startsWith(w.slice(0, 4))));
  return long.length >= 3 && mine.length < 0.3 * long.length;
}
