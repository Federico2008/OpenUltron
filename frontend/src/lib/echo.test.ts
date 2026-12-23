import { describe, expect, it } from 'vitest';
import { cutEcho, isBargeIn, isLiveEcho, isPastEcho, isShortAnswer } from './echo';

const SAID = [
  'I started a change to add a restart button in the desktop app and the browser.',
  'Self test passed: all 20 checks good in 39 seconds. Say show the report to see every check.',
];

describe('isPastEcho', () => {
  it("ignores Ultron's own words coming back through the mic", () => {
    expect(isPastEcho('self test passed all 20 checks good', SAID)).toBe(true);
    expect(isPastEcho('say show the report to see every check', SAID)).toBe(true);
    expect(isPastEcho('a restart button in the desktop app and the browser', SAID)).toBe(true);
  });
  it('lets the user through, even reusing its words', () => {
    expect(isPastEcho('Ultron, can you add a restart button in desktop app as well as browser?', SAID)).toBe(false);
    expect(isPastEcho('make sure the restart button change is minimal', SAID)).toBe(false);
    expect(isPastEcho('show the report', SAID)).toBe(false); // short command
    expect(isPastEcho('self test passed all checks', [])).toBe(false); // nothing said
  });
});

describe('isBargeIn', () => {
  const NOW = 'I started a change to add a restart button in the desktop app and the browser.';
  it('stops for you', () => {
    expect(isBargeIn('wait open chrome instead please', NOW)).toBe(true);
  });
  it('keeps talking for its own voice, misheard or not, and for noise', () => {
    expect(isBargeIn('started change restart button', NOW)).toBe(false);
    expect(isBargeIn('restart button desktop browser lyrtron', NOW)).toBe(false);
    expect(isBargeIn('hmm so', NOW)).toBe(false);
  });
});

describe('isLiveEcho', () => {
  const NOW = 'Ho aperto Spotify e alzato il volume. È tutto pronto.';
  it('riconosce la sua voce, anche capita un po’ male', () => {
    expect(isLiveEcho('aperto spotify e alzato', NOW)).toBe(true);
    expect(isLiveEcho('alzata il volume pronto', NOW)).toBe(true);
    expect(isLiveEcho('è', NOW)).toBe(true);
  });
  it('lascia passare te', () => {
    expect(isLiveEcho('metti invece una canzone tranquilla', NOW)).toBe(false);
    expect(isLiveEcho('metti una canzone', '')).toBe(false);
  });
});

describe('cutEcho', () => {
  it('toglie le sue parole e tiene le tue', () => {
    expect(cutEcho('alzato il volume. Però abbassa la luce', 'Ho alzato il volume.')).toBe('Però abbassa la luce');
    expect(cutEcho('abbassa la luce', 'Ho alzato il volume.')).toBe('abbassa la luce');
  });
});

describe('isShortAnswer', () => {
  it('un sì o un no sono dell’utente', () => {
    for (const s of ['sì', 'Sì, invia', 'no', 'annulla', 'va bene', 'yes']) expect(isShortAnswer(s)).toBe(true);
    for (const s of ['siamo pronti', 'notizie', 'bozza salvata']) expect(isShortAnswer(s)).toBe(false);
  });
});
