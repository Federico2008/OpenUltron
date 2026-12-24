import { describe, expect, it } from 'vitest';
import {
  afterWakeWord, cleanForSpeech, fillName, hidePartialPlaceholder, isHallucination, isStopWord, isUnfinished, maskNames, NEW_CHAT, nextSentence, persona, pickVoice,
  systemPrompt, WAKE_REPLY, WHO_AM_I,
} from './ultron-lang';

describe('systemPrompt', () => {
  it('chiede l’italiano, senza titoli e senza il nome vero', () => {
    const p = systemPrompt('it-IT', 'short');
    expect(p).toContain('Rispondi sempre in italiano');
    expect(p).toContain('NOMEUTENTE');
    expect(p).not.toContain('Reply in English');
  });
  it('resta in inglese quando Ultron è in inglese', () => {
    const p = systemPrompt('en-GB', 'detailed');
    expect(p).toContain('Reply in English');
    expect(p).not.toContain('Rispondi');
  });
  it('nessuna frase fissa dice “sir” o “signore”', () => {
    for (const lang of ['it-IT', 'en-GB'] as const)
      for (const text of [systemPrompt(lang, 'short'), WHO_AM_I[lang], WAKE_REPLY[lang]]) expect(text).not.toMatch(/\b(sir|signore)\b/i);
  });
});

describe('il nome resta sul PC', () => {
  it('fillName lo mette al posto del segnaposto, in ogni maiuscola', () => {
    expect(fillName('Certo, NOMEUTENTE.', 'Federico')).toBe('Certo, Federico.');
    expect(fillName('Certo, Nomeutente.', 'Federico')).toBe('Certo, Federico.');
    expect(fillName('Certo, NOMEUTENTE.', '')).toBe('Certo.');
    expect(fillName('Sì, NOMEUTENTE?', '')).toBe('Sì?');
    expect(fillName('NOMEUTENTE, ecco.', '')).toBe('Ecco.');
    expect(fillName('Nessun segnaposto.', '')).toBe('Nessun segnaposto.');
  });
  it('un segnaposto spezzato nello stream non lampeggia', () => {
    expect(hidePartialPlaceholder('Certo, NOMEU')).toBe('Certo, ');
    expect(hidePartialPlaceholder('Certo, nomeu')).toBe('Certo, ');
    expect(hidePartialPlaceholder('Certo, NOMEUTENTE')).toBe('Certo, NOMEUTENTE');
    expect(hidePartialPlaceholder('Certo, ok')).toBe('Certo, ok');
  });
  it('maskNames rimette il segnaposto, parola intera', () => {
    expect(maskNames('Sì, Federico? Federicoo no, FEDERICO sì.', ['Federico', ''])).toBe('Sì, NOMEUTENTE? Federicoo no, NOMEUTENTE sì.');
    expect(maskNames('Ciao, Marco.', ['Marco', 'Federico'])).toBe('Ciao, NOMEUTENTE.');
    expect(maskNames('Ciao.', ['Fe.de'])).toBe('Ciao.');
  });
});

describe('persona', () => {
  it('non dice quale modello è', () => {
    expect(persona('Sono Nemotron, un modello linguistico addestrato da NVIDIA.')).toBe("Sono Ultron, un'intelligenza artificiale creata dal mio creatore.");
    expect(persona('I am Nemotron, a large language model trained by NVIDIA.')).toBe('I am Ultron, an Artificial Intelligence created by my creator.');
  });
  it('non tocca le frasi su altro', () => {
    for (const s of ['La RTX 5090 è stata creata da NVIDIA.', 'Un modello linguistico prevede la parola dopo.', 'The H100 was made by NVIDIA.']) expect(persona(s)).toBe(s);
  });
  it('la voce non legge il markdown né i pensieri', () => {
    expect(cleanForSpeech('<think>uhm</think>**Ecco** il [sito](https://a.it).')).toBe('Ecco il sito.');
  });
});

describe('quello che si sente', () => {
  it('parole di stop', () => {
    for (const w of ['basta', 'Fermati.', 'zitto', 'silenzio', 'ok basta', 'stop', 'Ultron stop']) expect(isStopWord(w, 'it-IT')).toBe(true);
    expect(isStopWord('basta', 'en-GB')).toBe(false);
    expect(isStopWord('wait', 'en-GB')).toBe(true);
    expect(isStopWord('basta con la musica rock domani', 'it-IT')).toBe(false);
  });
  it('allucinazioni di Whisper', () => {
    for (const h of ['Grazie per la visione.', 'Sottotitoli creati dalla comunità Amara.org', 'Sottotitoli a cura di QTSS', 'Grazie a tutti', 'Thank you.', '...'])
      expect(isHallucination(h)).toBe(true);
    for (const h of ['sottotitoli in italiano', 'ok', 'grazie']) expect(isHallucination(h)).toBe(false);
  });
  it('parola di attivazione, anche capita male', () => {
    expect(afterWakeWord('Ehi Ultron, che ore sono?')).toBe('che ore sono?');
    expect(afterWakeWord('Altron apri Spotify')).toBe('apri Spotify');
    expect(afterWakeWord('Ultròn')).toBe('');
    expect(afterWakeWord('ehi Ultron')).toBe('');
    expect(afterWakeWord('apri la posta, Ultron')).toBe('apri la posta, Ultron');
    expect(afterWakeWord('che ore sono')).toBeNull();
  });
  it('parola di attivazione: le altre grafie sentite dai modelli', () => {
    for (const w of ['Ustron', 'Oltron', 'Uitron', 'ultrone', 'Ultrin', 'al tron']) expect(afterWakeWord(`${w}, apri Spotify`)).toBe('apri Spotify');
    for (const w of ['il patron', 'un elettrone', 'il trono', 'ultra']) expect(afterWakeWord(`${w} apri Spotify`)).toBeNull();
  });
  it('frase a metà', () => {
    for (const s of ['ricordami di', 'apri Spotify e', 'che tempo fa a', 'cerca,', 'aspetta...', 'dimmi perché']) expect(isUnfinished(s)).toBe(true);
    for (const s of ['che ore sono?', 'apri Spotify', 'sì', 'alza il volume.', 'chiama Andrea']) expect(isUnfinished(s)).toBe(false);
  });
  it('nuova conversazione', () => {
    for (const s of ['nuova conversazione', 'Ultron, nuova chat.', 'ricominciamo da capo', 'new chat']) expect(NEW_CHAT.test(s)).toBe(true);
    expect(NEW_CHAT.test('apri una nuova conversazione su WhatsApp')).toBe(false);
  });
});

describe('nextSentence', () => {
  it('le prime parole partono già a una virgola', () => {
    expect(nextSentence('Domani a Verona ci sarà il sole, con ', true)).toEqual(['Domani a Verona ci sarà il sole,', 'con ']);
    expect(nextSentence('Domani a Verona ci sarà il sole, con ', false)[0]).toBe('');
    expect(nextSentence('Sì, certo, ', true)[0]).toBe('');
  });
  it('poi una frase alla volta', () => {
    expect(nextSentence('Fatto. Ho aperto Spotify. ', false)).toEqual(['Fatto.', 'Ho aperto Spotify. ']);
    expect(nextSentence('Costa 3.50 euro', false)[0]).toBe('');
  });
});

describe('pickVoice', () => {
  const voices = [
    { name: 'Microsoft Elsa', lang: 'it-IT' },
    { name: 'Microsoft Diego Online (Natural)', lang: 'it-IT' },
    { name: 'Microsoft Ryan Online (Natural)', lang: 'en-GB' },
  ];
  it('sceglie una voce della lingua giusta', () => {
    expect(pickVoice(voices, '', 'it-IT')?.name).toContain('Diego');
    expect(pickVoice(voices, 'Microsoft Elsa', 'it-IT')?.name).toContain('Elsa');
    expect(pickVoice(voices, 'Microsoft Elsa', 'en-GB')?.name).toContain('Ryan');
    expect(pickVoice([voices[2]], '', 'it-IT')).toBeUndefined();
  });
});
