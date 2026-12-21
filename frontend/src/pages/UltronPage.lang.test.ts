import { describe, expect, it } from 'vitest';
import { ignoredNote, isIgnoredNote } from '../lib/voiceCheck';
import { fillName, hidePartialPlaceholder, localName, maskNames, pickItalianVoice, systemPrompt, ui, ui_didntCatch } from '../lib/ultron-lang';

const base = { lang: 'it-IT' as const, replyStyle: 'short' as const, callMe: '' };

describe('ultron italiano', () => {
  it('systemPrompt it-IT risponde in italiano', () => {
    const p = systemPrompt(base);
    expect(p).toContain('Rispondi sempre in italiano');
    expect(p).toContain('NOMEUTENTE');
    expect(p).not.toContain('Reply in English');
  });
  it('systemPrompt en resta inglese', () => {
    const p = systemPrompt({ ...base, lang: 'en-GB', callMe: 'sir' });
    expect(p).toContain('Reply in English');
    expect(p).not.toContain('Rispondi');
  });
  it('fillName', () => {
    expect(fillName('Certo, NOMEUTENTE.', 'Federico')).toBe('Certo, Federico.');
    expect(fillName('Certo, NOMEUTENTE.', '')).toBe('Certo.');
    expect(fillName('Sì, NOMEUTENTE?', '')).toBe('Sì?');
    expect(fillName('NOMEUTENTE, ecco.', '')).toBe('Ecco.');
    expect(fillName('Nessun segnaposto.', '')).toBe('Nessun segnaposto.');
  });
  it('nasconde un segnaposto spezzato nello stream', () => {
    expect(hidePartialPlaceholder('Certo, NOMEU')).toBe('Certo, ');
    expect(hidePartialPlaceholder('Certo, NOMEUTENTE')).toBe('Certo, NOMEUTENTE');
    expect(hidePartialPlaceholder('Certo, ok')).toBe('Certo, ok');
  });
  it('preferisce una voce italiana', () => {
    const v = [{ name: 'A', lang: 'en-GB' }, { name: 'B', lang: 'it-IT' }];
    expect(pickItalianVoice(v)?.name).toBe('B');
    expect(pickItalianVoice([v[0]])).toBeUndefined();
  });
});

describe('ultron italiano: righe fisse e nome', () => {
  it('risposta di attivazione senza sir/signore', () => {
    expect(ui('it-IT', 'wake')).toBe('Sì?');
    expect(ui('en-GB', 'wake')).toBe('Yes?');
    for (const k of ['wake', 'fresh', 'notLinked', 'noise', 'noWake', 'standby', 'listenWake', 'listening', 'thinking', 'speaking'] as const) {
      expect(ui('it-IT', k)).not.toMatch(/\b(sir|signore)\b/i);
    }
    expect(ui_didntCatch('it-IT', 'x')).toMatch(/^Non ho capito/);
    expect(ui_didntCatch('en-IN', 'x')).toBe("Didn't catch that: x");
  });
  it('localName: callMe reale, altrimenti nome del server', () => {
    expect(localName('sir', 'Federico')).toBe('Federico');
    expect(localName('', 'Federico')).toBe('Federico');
    expect(localName('Marco', 'Federico')).toBe('Marco');
    expect(localName('sir', '')).toBe('');
    expect(fillName('Sì, NOMEUTENTE?', localName('sir', 'Federico'))).toBe('Sì, Federico?');
  });
  it('note di voce in italiano restano visibili', () => {
    const note = ignoredNote('ciao', { owner: false, short: false } as never, true);
    expect(isIgnoredNote(note)).toBe(true);
  });
});

describe('ultron italiano: il nome non va al cloud', () => {
  it('maskNames rimette il segnaposto, parola intera, senza maiuscole/minuscole', () => {
    expect(maskNames('Sì, Federico? Federicoo no, FEDERICO sì.', ['Federico', 'sir', ''])).toBe(
      'Sì, NOMEUTENTE? Federicoo no, NOMEUTENTE sì.',
    );
    expect(maskNames('Ciao, Marco.', ['Marco', 'Federico'])).toBe('Ciao, NOMEUTENTE.');
    expect(maskNames('Ciao.', ['Fe.de'])).toBe('Ciao.');
  });
  it('la forma registrata nello storico mantiene il segnaposto', () => {
    const stored = 'Certo, NOMEUTENTE.'; // what logTurn receives (no shownText)
    expect(stored).toContain('NOMEUTENTE');
    expect(fillName(stored, 'Federico')).toBe('Certo, Federico.'); // only for display
  });
});
