import { describe, expect, it } from 'vitest';
import { ignoredNote, isIgnoredNote } from '../lib/voiceCheck';
import {
  cloudMessages,
  cloudSafeText,
  effectiveEngine,
  fillName,
  hidePartialPlaceholder,
  isHallucination,
  isStopWord,
  localName,
  maskNames,
  pickItalianVoice,
  systemPrompt,
  ui,
  ui_didntCatch,
} from '../lib/ultron-lang';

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
  it('systemPrompt pt-BR risponde in portoghese', () => {
    const p = systemPrompt({ ...base, lang: 'pt-BR' });
    expect(p).toContain('Always reply in Brazilian Portuguese');
    expect(p).not.toContain('Rispondi');
    expect(p).not.toContain('Reply in English');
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

describe('ultron italiano: revisione finale', () => {
  it('cloudMessages maschera ogni messaggio (anche /omni e telefono)', () => {
    const msgs = [
      { role: 'system', content: 'Chiama Federico così.' },
      { role: 'user', content: 'ciao Federico' },
      { role: 'user', content: [{ type: 'text', text: 'guarda, Federico' }, { type: 'image_url', image_url: 'x' }] },
    ];
    const out = cloudMessages(msgs, 'it-IT', ['sir', 'Federico']);
    expect(JSON.stringify(out)).not.toContain('Federico');
    expect(out[1].content).toBe('ciao NOMEUTENTE');
    expect(msgs[1].content).toBe('ciao Federico'); // l'originale non cambia
    expect(cloudMessages(msgs, 'en-GB', ['Federico'])).toBe(msgs);
  });
  it('cloudSafeText solo in italiano', () => {
    expect(cloudSafeText('dimmi di Federico', 'it-IT', ['Federico'])).toBe('dimmi di NOMEUTENTE');
    expect(cloudSafeText('dimmi di Federico', 'en-GB', ['Federico'])).toBe('dimmi di Federico');
  });
  it('parole di stop italiane', () => {
    for (const w of ['basta', 'Fermati.', 'zitto', 'silenzio', 'ok basta']) expect(isStopWord(w, 'it-IT')).toBe(true);
    expect(isStopWord('basta', 'en-GB')).toBe(false);
    expect(isStopWord('stop', 'it-IT')).toBe(true);
    expect(isStopWord('basta con la musica rock domani', 'it-IT')).toBe(false);
  });
  it('allucinazioni di Whisper italiane', () => {
    for (const h of ['Grazie per la visione.', 'Sottotitoli creati dalla comunità Amara.org', 'Sottotitoli a cura di QTSS', 'Grazie a tutti', 'Grazie per aver guardato'])
      expect(isHallucination(h, 'it-IT')).toBe(true);
    expect(isHallucination('Grazie per la visione.', 'en-GB')).toBe(false);
    expect(isHallucination('sottotitoli in italiano', 'it-IT')).toBe(false);
    expect(isHallucination('Thank you.', 'en-GB')).toBe(true);
    expect(isHallucination('ok', 'it-IT')).toBe(false);
  });
  it('il segnaposto vale in ogni maiuscola', () => {
    expect(fillName('Certo, Nomeutente.', 'Federico')).toBe('Certo, Federico.');
    expect(fillName('Certo, nomeutente.', 'Federico')).toBe('Certo, Federico.');
    expect(fillName('Sì, Nomeutente?', '')).toBe('Sì?');
    expect(hidePartialPlaceholder('Certo, Nomeu')).toBe('Certo, ');
    expect(hidePartialPlaceholder('Certo, nomeu')).toBe('Certo, ');
    expect(hidePartialPlaceholder('Certo, nomeutente')).toBe('Certo, nomeutente');
  });
  it('Kokoro non ha voci italiane: ripiega sulla voce Ultron', () => {
    expect(effectiveEngine('kokoro', 'it-IT')).toBe('ultron');
    expect(effectiveEngine('kokoro', 'en-GB')).toBe('kokoro');
    expect(effectiveEngine('browser', 'it-IT')).toBe('browser');
  });
});
