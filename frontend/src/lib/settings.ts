/** The window's settings, saved in this browser profile. */

export const ACCENTS = {
  ultron: { label: 'Rosso Ultron', c: '#ff2a1f' },
  neon: { label: 'Blu neon', c: '#2f9bff' },
  arc: { label: 'Ciano', c: '#3ee6ff' },
  crimson: { label: 'Cremisi', c: '#ff4d5e' },
  gold: { label: 'Oro', c: '#ffc247' },
  emerald: { label: 'Smeraldo', c: '#3dffa8' },
  violet: { label: 'Viola', c: '#b388ff' },
} as const;
export type Accent = keyof typeof ACCENTS;

export type Settings = {
  accent: Accent;
  ears: 'browser' | 'whisper'; // browser = Edge/Chrome cloud recognition, live + fast
  engine: 'ultron' | 'browser';
  browserVoice: string; // '' = the best voice of the language
  rate: number; // browser voice only
  replyStyle: 'short' | 'detailed';
  callMe: string; // '' = the name in Ultron's .env; never sent to the cloud
  autoListen: boolean; // start listening without pressing Space
  wakeWord: boolean;
  sensitivity: number; // 1 (noisy room) .. 5 (quiet room); local Whisper only
  pauseMs: number; // silence that ends your sentence
  bargeIn: boolean; // talking while Ultron speaks interrupts it
  orb: 'neural' | 'classic'; // neural = particle orb (WebGL), classic = filament web
};

export const DEFAULTS: Settings = {
  accent: 'ultron',
  ears: 'browser',
  engine: 'ultron',
  browserVoice: '',
  rate: 1.05,
  replyStyle: 'short',
  callMe: '',
  autoListen: false,
  wakeWord: false,
  sensitivity: 3,
  pauseMs: 1600,
  bargeIn: true,
  orb: 'neural',
};

const KEY = 'ultron.settings';

/** Saved settings on top of the defaults. Values this version no longer has are dropped. */
export function readSettings(raw: string | null): Settings {
  let saved: Record<string, unknown>;
  try {
    saved = JSON.parse(raw || '{}') ?? {};
  } catch {
    return DEFAULTS;
  }
  const out: Record<string, unknown> = { ...DEFAULTS };
  for (const k of Object.keys(DEFAULTS) as (keyof Settings)[]) if (typeof saved[k] === typeof DEFAULTS[k]) out[k] = saved[k];
  const s = out as Settings;
  if (!(s.accent in ACCENTS)) s.accent = DEFAULTS.accent;
  if (s.ears !== 'whisper') s.ears = 'browser';
  if (s.engine !== 'browser') s.engine = 'ultron'; // Kokoro is gone
  if (s.orb !== 'classic') s.orb = 'neural';
  if (/^(sir|signore)$/i.test(s.callMe.trim())) s.callMe = ''; // the old default is not a name
  return s;
}

export const loadSettings = (): Settings => readSettings(localStorage.getItem(KEY));
export const saveSettings = (s: Settings): void => localStorage.setItem(KEY, JSON.stringify(s));
