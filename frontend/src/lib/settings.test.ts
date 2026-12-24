import { describe, expect, it } from 'vitest';
import { DEFAULTS, readSettings } from './settings';

describe('readSettings', () => {
  it('parte dai valori predefiniti', () => {
    expect(readSettings(null)).toEqual(DEFAULTS);
    expect(readSettings('{rotto')).toEqual(DEFAULTS);
    expect(DEFAULTS.callMe).toBe('');
  });
  it('tiene le scelte salvate dalla versione precedente', () => {
    const old = { accent: 'gold', ears: 'whisper', pauseMs: 2000, autoListen: true, wakeWord: true, callMe: 'Fede', orb: 'classic', engine: 'browser' };
    expect(readSettings(JSON.stringify(old))).toEqual({ ...DEFAULTS, ...old });
  });
  it('lascia cadere quello che non esiste più', () => {
    const old = { engine: 'kokoro', kokoroVoice: 'bm_george', model: 'qwen3.5:2b', lang: 'hi-IN', callMe: 'sir', orb: 'humanoid', accent: 'rosa', rate: '2' };
    expect(readSettings(JSON.stringify(old))).toEqual(DEFAULTS);
  });
});
