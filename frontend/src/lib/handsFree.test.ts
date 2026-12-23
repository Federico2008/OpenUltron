import { describe, expect, it } from 'vitest';
import { shouldAutoStartMic, standbyHint } from './handsFree';

describe('shouldAutoStartMic', () => {
  const ready = { autoListen: true, tourOpen: false, alreadyAttempted: false, micActive: false };
  it('starts only when hands-free is on and nothing blocks it', () => {
    expect(shouldAutoStartMic(ready)).toBe(true);
    expect(shouldAutoStartMic({ ...ready, autoListen: false })).toBe(false);
    expect(shouldAutoStartMic({ ...ready, tourOpen: true })).toBe(false);
    expect(shouldAutoStartMic({ ...ready, alreadyAttempted: true })).toBe(false); // the user stopped it
    expect(shouldAutoStartMic({ ...ready, micActive: true })).toBe(false);
  });
});

describe('standbyHint', () => {
  it('dice come parlare', () => {
    expect(standbyHint(false, false)).toContain('Spazio');
    expect(standbyHint(true, false)).toContain('parla quando vuoi');
    expect(standbyHint(true, true)).toContain('Ultron');
  });
});
