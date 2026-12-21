import { describe, expect, it } from 'vitest';
import { fillName, hidePartialPlaceholder, pickItalianVoice, systemPrompt } from '../lib/ultron-lang';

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
