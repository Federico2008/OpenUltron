import { lazy, Suspense, useCallback, useEffect, useRef, useState, type CSSProperties, type FormEvent } from 'react';
import { Crosshair, Eye, History, Mic, MicOff, Send, Settings2, Square } from 'lucide-react';
import { ActivityDrawer, RamDrawer, SettingsDrawer, type Look } from '../components/Drawers';
import { Card, Clock, FollowUp, Meter, NowBody, SystemBody, type Stats } from '../components/Panels';
import type { TourStart } from '../components/UltronTour';
import type { Float } from '../components/VisionMode';
import { getJson, send, transcribe, ultronSpeech, type Heard } from '../lib/api';
import { Ears, wav } from '../lib/ears';
import { cutEcho, isBargeIn, isLiveEcho, isPastEcho, isShortAnswer } from '../lib/echo';
import { shouldAutoStartMic, standbyHint } from '../lib/handsFree';
import { Mouth, type Sound } from '../lib/mouth';
import { NeuralOrb } from '../lib/neuralOrb';
import { drawSphere, fire, makeMesh } from '../lib/neuralSphere';
import { OrbParams, resolveOrbState, splitStatusFrames, type Effort, type HudPhase, type OrbEvent, type OrbState } from '../lib/orbStates';
import { ACCENTS, loadSettings, saveSettings, type Settings } from '../lib/settings';
import {
  afterWakeWord, cleanForSpeech, fillName, FRESH, hidePartialPlaceholder, isHallucination, isStopWord, isUnfinished, maskNames, NEW_CHAT,
  nextSentence, pickVoice, systemPrompt, WAKE_REPLY, WHO_AM_I, WHO_ARE_YOU, type HudLang,
} from '../lib/ultron-lang';
import { IN_APP, visionFrame } from '../lib/vision';
import { checkNoAudio, checkOwnerPcm, ignoredNote, verdict, type Verdict } from '../lib/voiceCheck';

/**
 * Ultron's window: a holographic HUD around a reactive core.
 * Loop: listen -> text -> the server streams the answer -> speak it sentence by sentence -> listen.
 * Everything that costs memory or work is asked for only while it is on screen or in use.
 */

const VisionMode = lazy(() => import('../components/VisionMode').then((m) => ({ default: m.VisionMode })));
const UltronTour = lazy(() => import('../components/UltronTour').then((m) => ({ default: m.UltronTour })));

type Line = { role: 'user' | 'ultron' | 'system'; text: string };
type Events = {
  tag: string; // names this state: the next answer comes when it is no longer this one
  events: { text: string }[];
  look: Look;
  state: string; // what the desktop app is doing
  voice_setup_at: number;
  vision_at: number;
  vision_on: boolean;
  pilot_on: boolean;
  pilot_status: string;
};
/** What the browser has understood of the sentence being said, and where that is in the microphone's sound. */
type Words = { final: string; interim: string; from: number; to: number; owner: Promise<Verdict> | null };
const nothing = (): Words => ({ final: '', interim: '', from: -1, to: 0, owner: null });
const spaced = (t: string) => t.replace(/\s+/g, ' ').trim();
/** Whisper: the sentence being recorded. Places are samples of the microphone, -1 = not yet. */
type Take = { floor: number; after: number; loud: number; start: number; quiet: number; guess: Guess | null };
/** A sentence sent to Whisper at the first pause: used if it was the end, thrown away if you go on. */
type Guess = { stop: AbortController; heard?: Heard; error?: Error };

const FIRST_PAUSE_S = 0.35;
const END_S = 0.6; // the silence that ends a sentence that sounds finished
const MAX_UTTERANCE_S = 20;
const HISTORY_LIMIT = 12;
const FOLLOW_UP_MS = 30000; // wake word needed again after 30 s of quiet
const WAIT_S = 20; // the server answers sooner if anything happens
const RETRY_MS = 2000;
const DRAW_MS = 40; // an answer is redrawn at most this often
const THRESHOLDS = [0.035, 0.026, 0.018, 0.012, 0.008];

const PILOT: Record<string, string> = {
  ready: 'pronto', looking: 'guardo', done: 'fatto', stopped: 'fermato', error: 'errore', waiting: 'aspetto il tuo sì',
  open: 'apro', click: 'clic', type: 'scrivo', press: 'premo', scroll: 'scorro', wait: 'aspetto',
};
const pilotLabel = (status: string) => PILOT[status.split(' ')[0]] ?? status.slice(0, 28);

const scratch = new Float32Array(1024);
function loudness(a: AnalyserNode): number {
  a.getFloatTimeDomainData(scratch);
  let s = 0;
  for (const x of scratch) s += x * x;
  return Math.sqrt(s / scratch.length);
}

const readJson = <T,>(key: string, or: T): T => {
  try {
    return JSON.parse(localStorage.getItem(key) || '') as T;
  } catch {
    return or;
  }
};

/** Is the window on screen? Minimised or fully covered by a game, Edge reports it hidden. */
function useVisible(): boolean {
  const [visible, setVisible] = useState(!document.hidden);
  useEffect(() => {
    const on = () => setVisible(!document.hidden);
    document.addEventListener('visibilitychange', on);
    return () => document.removeEventListener('visibilitychange', on);
  }, []);
  return visible;
}

export function UltronPage() {
  const visible = useVisible();
  const [settings, setSettings] = useState(loadSettings);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const update = useCallback((patch: Partial<Settings>) => {
    const next = { ...settingsRef.current, ...patch };
    settingsRef.current = next;
    saveSettings(next);
    setSettings(next);
  }, []);

  // The server decides the language and knows the user's name; the name never leaves this PC.
  const [lang, setLang] = useState<HudLang>(() => (localStorage.getItem('ultron.lang') === 'en-GB' ? 'en-GB' : 'it-IT'));
  const langRef = useRef(lang);
  langRef.current = lang;
  const nameRef = useRef('');
  useEffect(() => {
    void getJson<{ language: string; user_name: string }>('/v1/speech/health').then((d) => {
      if (!d) return;
      nameRef.current = d.user_name || '';
      const l: HudLang = d.language === 'en' ? 'en-GB' : 'it-IT';
      localStorage.setItem('ultron.lang', l);
      setLang(l);
    });
  }, []);
  /** Text as shown and spoken: with the user's name in place of the placeholder. */
  const shown = (text: string) => fillName(text, settingsRef.current.callMe.trim() || nameRef.current);
  /** Text bound for the cloud: without the name. */
  const masked = (text: string) => maskNames(text, [settingsRef.current.callMe, nameRef.current]);

  const [phase, setPhase] = useState<HudPhase>('idle');
  const phaseRef = useRef<HudPhase>('idle');
  const go = useCallback((p: HudPhase) => {
    phaseRef.current = p;
    setPhase(p);
  }, []);
  const [log, setLog] = useState<Line[]>([]);
  const say = useCallback((line: Line) => setLog((l) => [...l.slice(-60), line]), []);
  const [draft, setDraft] = useState('');
  const [heardLive, setHeardLive] = useState('');
  const [awakeUntil, setAwakeUntil] = useState(0);
  const [micOn, setMicOn] = useState(false);
  const [online, setOnline] = useState(true);
  const [drawer, setDrawer] = useState<null | 'settings' | 'actions' | 'ram'>(null);
  // First run: the setup tour. null = closed.
  const [tour, setTour] = useState<TourStart | null>(() => (localStorage.getItem('ultron.toured') ? null : 'start'));
  const tourRef = useRef(tour);
  tourRef.current = tour;
  const closeTour = useCallback(() => {
    localStorage.setItem('ultron.toured', '1');
    setTour(null);
  }, []);

  // What the orb reacts to beyond the phase: effort and tools from the answer's status
  // frames, and one-off beats (performance.now() times).
  const orbRef = useRef({ effort: 'easy' as Effort, tools: 0, wakeAt: -Infinity, doneAt: -Infinity, errorAt: -Infinity });
  const beat = (b: 'wakeAt' | 'doneAt' | 'errorAt') => {
    orbRef.current[b] = performance.now();
  };

  // One audio context for the voice and the microphone, at the rate of Ultron's voice: nothing to convert.
  const ctxRef = useRef<AudioContext | null>(null);
  const mouthRef = useRef<Mouth | null>(null);
  const earsRef = useRef<Ears | null>(null); // null: the microphone is off
  const sound = useCallback(() => {
    const ctx = (ctxRef.current ??= new AudioContext({ sampleRate: 24000 }));
    return { ctx, mouth: (mouthRef.current ??= new Mouth(ctx)) };
  }, []);
  const wordsRef = useRef(nothing());
  const takeRef = useRef<Take>({ floor: 0.01, after: 0, loud: -1, start: -1, quiet: -1, guess: null });
  const recogRef = useRef<any>(null);
  const netErrRef = useRef(0); // consecutive "network" errors from the recognizer

  const runRef = useRef(0); // moves on when an answer is cut off: older ones stop by themselves
  const abortRef = useRef<AbortController | null>(null);
  const historyRef = useRef<{ role: string; content: string }[]>([]);
  const replyRef = useRef(''); // the reply so far, kept if a new question cuts it off
  const awakeRef = useRef(0); // follow-ups skip the wake word until this time
  const spokenRef = useRef(''); // reply currently being spoken (echo filter)
  const spokeAtRef = useRef(0); // when Ultron last finished speaking
  const saidRef = useRef<{ at: number; text: string }[]>([]); // everything said in the last 20 s
  // The latest version of callbacks that are used before they are defined.
  const heardRef = useRef<(said: string) => void>(() => undefined);
  const bargeRef = useRef<() => void>(() => undefined);
  const statsRef = useRef<() => void>(() => undefined);

  const lately = () => saidRef.current.filter((x) => Date.now() - x.at < 20000);
  /** Ultron just finished (or was cut off): remember the words, like the desktop app does. */
  const markSpoke = () => {
    spokeAtRef.current = Date.now();
    saidRef.current = [...lately(), { at: Date.now(), text: spokenRef.current }];
  };
  const stayAwake = () => {
    awakeRef.current = Date.now() + FOLLOW_UP_MS;
    setAwakeUntil(awakeRef.current);
  };

  // ---------------------------------------------------------------- hearing
  /** Forget the sentence being said; Whisper listens from now on. */
  const dropWords = useCallback(() => {
    wordsRef.current = nothing();
    dueRef.current = null;
    takeRef.current.guess?.stop.abort();
    Object.assign(takeRef.current, { after: earsRef.current?.now ?? 0, loud: -1, start: -1, quiet: -1, guess: null });
    setHeardLive('');
  }, []);

  // When the sentence is over. A timer keeps the time, and so does the microphone: the browser slows
  // the timers of a hidden window down.
  const dueRef = useRef<{ at: number; run: () => void } | null>(null);
  const checkDue = useCallback(() => {
    const due = dueRef.current;
    if (!due || performance.now() < due.at) return;
    dueRef.current = null;
    due.run();
  }, []);
  const after = useCallback(
    (ms: number, run: () => void) => {
      dueRef.current = { at: performance.now() + ms, run };
      window.setTimeout(checkDue, ms + 1);
    },
    [checkDue],
  );

  /** With the wake word on, talk that doesn't say it isn't for Ultron (a follow-up is). */
  const isForMe = (said: string): boolean => !settingsRef.current.wakeWord || Date.now() < awakeRef.current || afterWakeWord(said) !== null;
  const isBusy = () => phaseRef.current === 'speaking' || phaseRef.current === 'thinking';

  /** Most likely Ultron's own voice coming back through the microphone (headphones avoid it entirely). */
  const isEcho = (heard: string): boolean => {
    if (!isBusy() && Date.now() - spokeAtRef.current >= 1500) return isPastEcho(heard, lately().map((x) => x.text));
    if (phaseRef.current === 'listening' && isShortAnswer(heard)) return false;
    return isLiveEcho(heard, spokenRef.current);
  };

  /**
   * Always-on browser speech recognition (Edge: Azure, Chrome: Google): one continuous session for
   * as long as the mic is on, also while Ultron talks. The sentence is over soon after the recognizer
   * says so; if it stops halfway ("ricordami di..."), after `pauseMs`. False when unsupported (then: Whisper).
   */
  const startRecognition = useCallback((): boolean => {
    if (recogRef.current) return true; // already listening
    const w = window as any;
    const Recognition = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Recognition) return false;
    const r = new Recognition();
    r.lang = langRef.current;
    r.interimResults = true;
    r.continuous = true;
    let failed = false;
    let retryMs = 0;
    /** Is it the owner? The server says so in ~0.3 s: asked while the pause is still running. */
    const whose = ({ from, to }: Words): Promise<Verdict> => {
      const ears = earsRef.current;
      return ears && from >= 0 ? checkOwnerPcm(ears.clip(from, to), ears.rate) : checkNoAudio();
    };
    const commit = () => {
      const heard = wordsRef.current;
      let said = spaced(`${heard.final} ${heard.interim}`);
      if (isBusy() || Date.now() - spokeAtRef.current < 4000) said = cutEcho(said, spokenRef.current);
      wordsRef.current = nothing();
      setHeardLive('');
      if (!said || isEcho(said)) return;
      // Only stop words skip the voice check (stopping is harmless). Clips the server can't
      // judge pass there, except while a yes is pending.
      if (isStopWord(said, langRef.current)) return heardRef.current(said);
      if (!isBusy() && !isForMe(said)) return;
      void (heard.owner ?? whose(heard)).then((v) => (v.owner ? heardRef.current(said) : say({ role: 'system', text: ignoredNote(said, v) })));
    };
    r.onresult = (e: any) => {
      const heard = wordsRef.current;
      const ears = earsRef.current;
      const first = !heard.final && !heard.interim;
      // results arrive ~1 s after you start talking: start the clip that much earlier
      if (first && ears) heard.from = Math.max(0, ears.now - ears.rate);
      heard.to = ears?.now ?? 0;
      heard.owner = null;
      heard.interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) heard.final += ` ${t}`;
        else heard.interim += t;
      }
      const live = spaced(`${heard.final} ${heard.interim}`);
      if (isEcho(live)) {
        wordsRef.current = nothing();
        return;
      }
      netErrRef.current = 0;
      setHeardLive(live);
      // Stop Ultron as you talk over it, not when your sentence ends.
      if (isBusy() && settingsRef.current.bargeIn && (isStopWord(live, langRef.current) || isBargeIn(live, spokenRef.current))) bargeRef.current();
      const forMe = isForMe(live);
      if (first && forMe) void send('/v1/ultron/warm'); // a question is coming: open the way to the model
      const closed = !heard.interim.trim(); // the recognizer has already waited for more
      if (closed && forMe) heard.owner = whose(heard);
      const longest = settingsRef.current.pauseMs;
      after(isUnfinished(live) ? longest : Math.min(longest, closed ? 300 : 1000), commit);
    };
    r.onerror = (e: any) => {
      console.warn('[ultron] speech recognition error:', e.error, e.message);
      if (e.error === 'network' && ++netErrRef.current < 3) {
        retryMs = 1000; // internet blip: retry the browser recognizer first
        return;
      }
      if (['not-allowed', 'service-not-allowed', 'network', 'language-not-supported'].includes(e.error)) {
        failed = true;
        whisperRef.current('Il riconoscimento vocale del browser non risponde: ascolto con Whisper, sul tuo PC.');
      }
    };
    r.onend = () => {
      if (recogRef.current === r) recogRef.current = null;
      if (!earsRef.current) return dropWords();
      if (failed) return;
      // Browsers end even "continuous" sessions now and then: restart right away.
      // Words already heard stay pending; the end of the pause still comes.
      const heard = wordsRef.current;
      heard.final += ` ${heard.interim}`;
      heard.interim = '';
      const again = () => earsRef.current && settingsRef.current.ears === 'browser' && startRecognitionRef.current();
      if (retryMs) window.setTimeout(again, retryMs);
      else again();
    };
    try {
      r.start();
    } catch (e) {
      console.warn('[ultron] speech recognition failed to start:', e);
      return false;
    }
    recogRef.current = r;
    return true;
  }, [after, dropWords, say]);
  const startRecognitionRef = useRef(startRecognition);
  startRecognitionRef.current = startRecognition;
  /** For this session only: the choice in the settings stays. */
  const whisperRef = useRef<(why: string) => void>(() => undefined);
  whisperRef.current = (why) => {
    say({ role: 'system', text: why });
    settingsRef.current = { ...settingsRef.current, ears: 'whisper' };
    setSettings(settingsRef.current);
  };

  /** Back to listening if the microphone is on, else standby. */
  const resume = useCallback(() => {
    if (!earsRef.current) {
      void ctxRef.current?.suspend(); // nothing to play or hear: let the sound card sleep
      return go('idle');
    }
    go('listening');
    if (settingsRef.current.ears === 'whisper') dropWords();
    else if (!startRecognition()) whisperRef.current('Questo browser non riconosce la voce: ascolto con Whisper, sul tuo PC.');
  }, [dropWords, go, startRecognition]);

  // ----------------------------------------------------------------- speaking
  const playBrowser = useCallback(
    (text: string, run: number) =>
      new Promise<void>((resolve) => {
        if (run !== runRef.current) return resolve();
        const u = new SpeechSynthesisUtterance(text);
        const v = pickVoice(speechSynthesis.getVoices(), settingsRef.current.browserVoice, langRef.current);
        if (v) u.voice = v;
        u.lang = langRef.current;
        u.rate = settingsRef.current.rate;
        u.onend = u.onerror = () => resolve();
        speechSynthesis.speak(u);
      }),
    [],
  );

  /** Speaks sentences in order. Each is heard while it is still being made, and the next one is
   * already on its way: at most two at a time, the server and the voice service don't like more. */
  const speaker = useCallback(
    (run: number, signal?: AbortSignal) => {
      const { mouth } = sound();
      let own = settingsRef.current.engine === 'ultron';
      if (own) void mouth.ready(); // wakes the sound card up meanwhile
      let before: Promise<void> = Promise.resolve();
      let last: Promise<void> = before;
      const speak = async (text: string, coming: Promise<Sound | null>, turn: Promise<void>) => {
        await turn;
        const clip = own ? await coming : null;
        let some = false;
        try {
          for (let pcm = await clip?.next(); pcm && run === runRef.current; pcm = await clip?.next()) {
            if (!some && !(await mouth.ready())) break;
            if (run !== runRef.current) return;
            some = true;
            if (phaseRef.current !== 'speaking') go('speaking');
            mouth.push(pcm, clip!.rate);
          }
        } catch {
          /* it broke off: what came is heard, or the browser says it all */
        }
        if (some || run !== runRef.current) return;
        own = false; // no voice from the server: the browser's, to the end of this answer
        await mouth.finished();
        if (run !== runRef.current) return;
        go('speaking');
        await playBrowser(text, run);
      };
      return {
        add(text: string) {
          if (!/[\p{L}\p{N}]/u.test(text)) return;
          const coming = before.then(() => (own && run === runRef.current ? ultronSpeech(text, signal).catch(() => null) : null));
          before = last;
          last = speak(text, coming, last);
        },
        done: () => last.then(() => mouth.finished()),
      };
    },
    [go, playBrowser, sound],
  );

  const interrupt = useCallback(() => {
    runRef.current++;
    orbRef.current.tools = 0;
    orbRef.current.effort = 'easy';
    markSpoke(); // keep filtering echo of the cut-off reply
    abortRef.current?.abort();
    abortRef.current = null;
    speechSynthesis.cancel();
    mouthRef.current?.stop();
  }, []);

  /** Say something that isn't an answer: a reminder, "yes?". */
  const announce = useCallback(
    async (text: string) => {
      const run = ++runRef.current;
      const line = shown(cleanForSpeech(text));
      say({ role: 'ultron', text: line });
      spokenRef.current = line;
      go('speaking');
      const voice = speaker(run);
      for (const part of line.match(/[^.!?…]+[.!?…]*\s*/g) || [line]) voice.add(part);
      await voice.done();
      if (run !== runRef.current) return;
      markSpoke();
      resume();
    },
    [go, resume, say, speaker],
  );

  // ------------------------------------------------------------- conversation
  const [vision, setVision] = useState(false);
  const visionRef = useRef(false);
  visionRef.current = vision;
  const [visionFloat, setVisionFloat] = useState<Float>('none');
  const visionMini = useRef<(() => void) | null>(null);

  const respond = useCallback(
    async (text: string, typed = false) => {
      const run = ++runRef.current;
      const abort = new AbortController();
      abortRef.current = abort;
      orbRef.current.effort = 'easy';
      orbRef.current.tools = 0;
      go('thinking');
      say({ role: 'user', text });
      const history = historyRef.current;
      if (NEW_CHAT.test(text)) {
        history.length = 0;
        replyRef.current = '';
        return announce(FRESH[langRef.current]);
      }
      // The last reply was cut off by this question: keep what it said, so the model knows
      // that turn happened (otherwise it redoes old requests).
      if (history.at(-1)?.role === 'user') history.push({ role: 'assistant', content: `${replyRef.current} (interrotto: l'utente ha parlato di nuovo)`.trim() });
      replyRef.current = '';
      history.push({ role: 'user', content: masked(text) });
      history.splice(0, history.length - HISTORY_LIMIT);
      const messages = [
        { role: 'system', content: systemPrompt(langRef.current, settingsRef.current.replyStyle) },
        { role: 'user', content: WHO_ARE_YOU[langRef.current] },
        { role: 'assistant', content: WHO_AM_I[langRef.current] },
        ...history,
      ];

      const voice = speaker(run, abort.signal);
      let full = '';
      let pending = '';
      let first = true;
      let failed = false;
      say({ role: 'ultron', text: '' });
      const show = (line: string) => setLog((l) => [...l.slice(0, -1), { role: 'ultron', text: line }]);
      let drawnAt = -Infinity;
      let timer: number | undefined;
      const draw = () => {
        window.clearTimeout(timer);
        timer = undefined;
        if (run !== runRef.current) return;
        drawnAt = performance.now();
        replyRef.current = cleanForSpeech(full);
        spokenRef.current = shown(hidePartialPlaceholder(replyRef.current));
        show(spokenRef.current);
      };
      // Show and voice text as it arrives, one finished sentence at a time.
      const feed = (delta: string) => {
        full += delta;
        pending += delta;
        for (;;) {
          const [ready, rest] = nextSentence(pending, first);
          if (!ready) break;
          pending = rest;
          first = false;
          voice.add(shown(cleanForSpeech(ready)));
          drawnAt = -Infinity; // the echo filter must know these words before they are heard
        }
        if (performance.now() - drawnAt >= DRAW_MS) draw();
        else timer ??= window.setTimeout(draw, DRAW_MS);
      };
      const onEvent = (ev: OrbEvent) => {
        const o = orbRef.current;
        if (ev.type === 'effort') o.effort = ev.level;
        else if (ev.type === 'error') beat('errorAt');
        else {
          o.tools = Math.max(0, o.tools + (ev.phase === 'start' ? 1 : -1));
          // Ultron is about to use the PC: shrink the camera to a floating window.
          if (ev.phase === 'start' && visionRef.current && /^(browser_|desktop_|open_app|open_website)/.test(ev.name)) visionMini.current?.();
        }
      };
      try {
        const r = await fetch('/v1/ultron/reply/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          // events: status frames (effort, tool use) for the orb, mixed into the text
          body: JSON.stringify({ conversation_id: 'voice', messages, events: true, typed, image: (visionRef.current && visionFrame.grab()) || undefined }),
          signal: abort.signal,
        });
        if (!r.ok || !r.body) throw new Error(`server ${r.status}`);
        const reader = r.body.getReader();
        const decoder = new TextDecoder();
        let partial = '';
        for (;;) {
          const { done, value } = await reader.read();
          if (done || run !== runRef.current) break;
          const { text: chunk, events, rest } = splitStatusFrames(partial + decoder.decode(value, { stream: true }));
          partial = rest;
          events.forEach(onEvent);
          if (chunk) feed(chunk);
        }
      } catch (e) {
        if (run === runRef.current) console.warn('[ultron] no answer:', e);
        failed = true;
      }
      if (run !== runRef.current) return;
      orbRef.current.tools = 0;
      window.clearTimeout(timer);
      statsRef.current(); // what Ultron just did shows at once

      if (!full) {
        history.pop();
        if (failed) {
          beat('errorAt');
          setLog((l) => [...l.slice(0, -1), { role: 'system', text: 'Non riesco a raggiungere il mio server. Chiudi Ultron dall’icona vicino all’orologio e riaprilo.' }]);
        } else {
          // An empty answer means the server heard Ultron's own voice (from this window or the
          // desktop app) and dropped it: take the misheard line back out, quietly.
          setLog((l) => l.slice(0, -2));
        }
      } else {
        // The stream may have ended on what looked like half a placeholder: show it whole.
        spokenRef.current = shown(cleanForSpeech(full));
        show(spokenRef.current);
        voice.add(shown(cleanForSpeech(pending)));
        history.push({ role: 'assistant', content: cleanForSpeech(full) }); // without the name
        await voice.done();
        if (run !== runRef.current) return;
        beat('doneAt');
      }
      orbRef.current.effort = 'easy';
      abortRef.current = null;
      stayAwake();
      markSpoke();
      resume();
    },
    [announce, go, resume, say, speaker],
  );

  /** Shared by both ears: filter noise, apply the wake word, then answer. */
  const handleHeard = useCallback(
    (raw: string) => {
      const said = raw.trim();
      const stop = isStopWord(said, langRef.current);
      if (phaseRef.current === 'thinking' || phaseRef.current === 'speaking') {
        // Only you stop it: a stop word, or words that are mostly not its own.
        if (!settingsRef.current.bargeIn || (!stop && !isBargeIn(said, spokenRef.current))) return;
        interrupt();
      }
      if (stop || said.length < 2 || isHallucination(said)) return resume();
      const asked = afterWakeWord(said);
      // Follow-ups within FOLLOW_UP_MS of an answer don't need the wake word.
      if (settingsRef.current.wakeWord && Date.now() >= awakeRef.current) {
        if (asked === null) return resume();
        beat('wakeAt');
      }
      if (asked === '') {
        stayAwake();
        return void announce(WAKE_REPLY[langRef.current]);
      }
      void respond(asked ?? said);
    },
    [announce, interrupt, respond, resume],
  );
  heardRef.current = handleHeard;
  bargeRef.current = () => {
    interrupt();
    resume();
  };

  /** Local Whisper: a sentence, with who said it. */
  const finishTake = useCallback(
    (heard: Heard) => {
      dropWords();
      const said = heard.text;
      if (!said || (!isStopWord(said, langRef.current) && !isForMe(said))) return;
      const v = verdict(heard);
      if (v.owner || isStopWord(said, langRef.current)) handleHeard(said);
      else say({ role: 'system', text: ignoredNote(said, v) });
    },
    [dropWords, handleHeard, say],
  );

  /** Local Whisper: has the sentence started, or ended? Runs at every block of the microphone. The
   * sentence is written down at the first short pause, so when it turns out to be over the words are there. */
  const listenStep = useCallback(() => {
    const ears = earsRef.current;
    if (!ears || phaseRef.current !== 'listening' || settingsRef.current.ears !== 'whisper') return;
    const t = takeRef.current;
    const { now, rate, level } = ears;
    if (t.start < 0) t.floor = t.floor * 0.97 + Math.min(level, 0.05) * 0.03;
    if (level > Math.max(THRESHOLDS[settingsRef.current.sensitivity - 1] ?? 0.018, t.floor * 3)) {
      if (t.loud < 0) t.loud = now;
      else if (t.start < 0) {
        // two loud blocks in a row: a voice, not a click
        t.start = Math.max(t.after, t.loud - 0.4 * rate); // the first sound comes before the loud one
        void send('/v1/ultron/warm'); // a question is coming: open the way to the model
      }
      t.quiet = -1;
      if (t.guess && now - t.start < MAX_UTTERANCE_S * rate) {
        t.guess.stop.abort(); // it goes on
        t.guess = null;
        setHeardLive('');
      }
    } else {
      t.loud = -1;
      if (t.quiet < 0) t.quiet = now;
    }
    if (t.start < 0) return;
    const tooLong = now - t.start >= MAX_UTTERANCE_S * rate;
    const silence = t.quiet < 0 ? 0 : (now - t.quiet) / rate;
    if (!t.guess && (tooLong || silence >= FIRST_PAUSE_S)) {
      const guess: Guess = { stop: new AbortController() };
      t.guess = guess;
      setHeardLive('…');
      transcribe(wav(ears.clip(t.start), rate), langRef.current.slice(0, 2), guess.stop.signal).then(
        (heard) => {
          guess.heard = heard;
          if (takeRef.current.guess === guess) setHeardLive(heard.text);
        },
        (e) => (guess.error = e as Error),
      );
    }
    const error = t.guess?.error;
    if (error) {
      dropWords();
      beat('errorAt');
      say({ role: 'system', text: `Non ho capito: ${error.message}` });
    } else if (t.guess?.heard) {
      const longest = settingsRef.current.pauseMs / 1000;
      const said = t.guess.heard.text;
      if (tooLong || silence >= (isUnfinished(said) ? longest : Math.min(longest, END_S))) finishTake(t.guess.heard);
    }
  }, [dropWords, finishTake, say]);
  const beatRef = useRef<() => void>(() => undefined);
  beatRef.current = () => {
    checkDue();
    listenStep();
  };

  // ---------------------------------------------------------------- microphone
  const startMic = useCallback(async () => {
    if (earsRef.current) return;
    try {
      const { ctx, mouth } = sound();
      const [stream] = await Promise.all([
        navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }),
        mouth.ready(),
      ]);
      if (earsRef.current) return stream.getTracks().forEach((t) => t.stop()); // asked twice
      earsRef.current = new Ears(ctx, stream, () => beatRef.current());
      takeRef.current.floor = 0.01;
      setMicOn(true);
      if (phaseRef.current === 'idle') resume();
    } catch (e) {
      beat('errorAt');
      say({ role: 'system', text: `Microfono non disponibile: ${(e as Error).message}` });
    }
  }, [resume, say, sound]);

  const stopMic = useCallback(() => {
    earsRef.current?.close();
    earsRef.current = null;
    recogRef.current?.abort();
    dropWords();
    setMicOn(false);
    if (phaseRef.current === 'listening') resume(); // standby
  }, [dropWords, resume]);

  /** Core / Space: start listening, stop listening, or interrupt an answer. */
  const onCore = useCallback(() => {
    if (phaseRef.current === 'thinking' || phaseRef.current === 'speaking') bargeRef.current();
    else if (earsRef.current) stopMic();
    else void startMic();
  }, [startMic, stopMic]);

  const sendTyped = (e: FormEvent) => {
    e.preventDefault();
    const t = draft.trim();
    if (!t) return;
    setDraft('');
    interrupt();
    dropWords();
    recogRef.current?.abort(); // it starts again by itself, without the words it was hearing
    void respond(t, true); // written: the server must not take it for an echo
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.closest('input, textarea, select');
      if (e.code === 'Space' && !typing && tourRef.current === null) {
        e.preventDefault();
        onCore();
      } else if (e.key === 'Escape') {
        if (drawer) return setDrawer(null);
        interrupt();
        stopMic();
        resume();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [drawer, interrupt, onCore, resume, stopMic]);

  // The setup's sentences start with "Ultron": don't answer them.
  useEffect(() => {
    if (tour === null) return;
    interrupt();
    stopMic();
  }, [tour, interrupt, stopMic]);

  // Hands-free: start listening once per session (and after the tour), without overriding a manual stop.
  const autoTried = useRef(false);
  useEffect(() => {
    if (!settings.autoListen) autoTried.current = false;
    else if (shouldAutoStartMic({ autoListen: true, tourOpen: tour !== null, alreadyAttempted: autoTried.current, micActive: !!earsRef.current })) {
      autoTried.current = true;
      void startMic();
    }
  }, [settings.autoListen, tour, startMic]);
  // Another way of listening, chosen in the settings or forced by the browser: change over now.
  useEffect(() => {
    if (settings.ears === 'whisper') recogRef.current?.abort();
    if (phaseRef.current === 'listening') resume();
  }, [settings.ears, resume]);
  const setHandsFree = (on: boolean) => {
    update({ autoListen: on });
    if (!on) stopMic();
  };

  // ---------------------------------------------------------------- the server
  const [look, setLookState] = useState<Look>('orb');
  /** Orb or humanoid is saved on the server, so a voice command and this window agree. */
  const setLook = (v: Look) => {
    setLookState(v);
    void send(`/v1/ultron/sentinel?on=${v === 'humanoid'}`);
  };
  const [pilot, setPilot] = useState('');
  const togglePilot = async () => {
    const d = await send<{ on: boolean; say: string }>(`/v1/ultron/pilot?on=${!pilot}`);
    if (!d) return;
    setPilot(d.on ? 'ready' : '');
    void announce(d.say);
  };
  useEffect(() => {
    // the desktop app floats its window small and on top while vision is minimised
    if (IN_APP) void send(`/v1/ultron/vision?on=${vision}&mini=${vision && visionFloat === 'app'}`);
  }, [vision, visionFloat]);

  const seen = useRef({ voice: -1, vision: -1 }); // -1: not asked yet
  /** What the desktop app is doing: the humanoid follows it while this window is idle. */
  const [desktop, setDesktop] = useState('idle');
  const follow = useCallback(
    (d: Events) => {
      setLookState(d.look === 'humanoid' ? 'humanoid' : 'orb');
      setDesktop(d.state);
      setPilot(d.pilot_on ? d.pilot_status || 'ready' : '');
      if (seen.current.voice >= 0 && d.voice_setup_at > seen.current.voice) setTour('voice');
      if (seen.current.vision >= 0 && d.vision_at > seen.current.vision) setVision(d.vision_on);
      seen.current = { voice: d.voice_setup_at, vision: d.vision_at };
      for (const ev of d.events) {
        if (phaseRef.current === 'idle' || phaseRef.current === 'listening') void announce(ev.text);
        else say({ role: 'system', text: ev.text });
      }
    },
    [announce, say],
  );
  // Reminders, the look, and commands said to the desktop app: one question to the server that is
  // answered when something happens. While this window listens it speaks the reminders, and the desktop
  // app keeps its own microphone off (no double answers). Hidden with the microphone off: nothing runs.
  const listens = micOn || tour !== null;
  useEffect(() => {
    if (!visible && !listens) return;
    const over = new AbortController();
    void (async () => {
      for (let tag = ''; !over.signal.aborted; ) {
        const d = await getJson<Events>(`/v1/ultron/events?client=hud&listening=${listens ? 1 : 0}&wait=${WAIT_S}&seen=${tag}`, over.signal);
        if (d) follow(d);
        if (over.signal.aborted) return;
        setOnline(!!d);
        if (d) tag = d.tag;
        else await new Promise((r) => setTimeout(r, RETRY_MS));
      }
    })();
    return () => over.abort();
  }, [follow, listens, visible]);

  const [folded, setFolded] = useState(() => readJson<Record<string, boolean>>('ultron.folded', {}));
  const fold = (k: string) => {
    const next = { ...folded, [k]: !folded[k] };
    localStorage.setItem('ultron.folded', JSON.stringify(next));
    setFolded(next);
  };
  const [stats, setStats] = useState<Stats | null>(null);
  const [cpu, setCpu] = useState<number[]>([]);
  const fullVision = vision && visionFloat === 'none';
  const cardsShown = visible && !vision;
  const cardsOpen = !folded.sys || !folded.now;
  statsRef.current = () => {
    if (!cardsShown) return;
    void getJson<Stats>('/v1/ultron/stats').then((d) => {
      if (!d) return;
      setStats(d);
      setCpu((h) => [...h, d.cpu].slice(-40));
    });
  };
  useEffect(() => {
    if (!cardsShown) return;
    statsRef.current();
    const id = setInterval(() => statsRef.current(), cardsOpen ? 5000 : 20000);
    return () => clearInterval(id);
  }, [cardsOpen, cardsShown]);

  // The humanoid follows this window's voice, or the desktop app's when this window is idle. It runs
  // from the other local host name, so the browser gives it its own process and it never stalls this one.
  const humanoidRef = useRef<HTMLIFrameElement>(null);
  const humanoidOrigin = `${location.protocol}//${location.hostname === 'localhost' ? '127.0.0.1' : 'localhost'}:${location.port}`;
  const pose = phase !== 'idle' ? phase : (({ hearing: 'listening', follow: 'listening', thinking: 'thinking', speaking: 'speaking' }) as Record<string, string>)[desktop] ?? 'idle';
  // sandboxed: no origin to name; it only carries a state
  const strike = useCallback(() => humanoidRef.current?.contentWindow?.postMessage({ state: pose }, '*'), [pose]);
  useEffect(() => strike(), [strike]);

  // ------------------------------------------------------------------- the orb
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const showOrb = look === 'orb' && !fullVision && visionFloat !== 'app';
  // The neural orb needs WebGL2. If the graphics driver drops it, start again on a new canvas; if that
  // happens twice, or it can't run at all, the classic web is drawn.
  const [fallen, setFallen] = useState(0);
  const neural = settings.orb === 'neural' && fallen < 2;
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!showOrb || !canvas) return;
    const orb = neural ? NeuralOrb.create(canvas) : null;
    if (neural && !orb) return setFallen(2);
    const g = orb ? null : canvas.getContext('2d');
    const mesh = orb ? null : makeMesh();
    const params = new OrbParams();
    let state: OrbState = 'idle';
    let since = 0;
    let last = 0;
    let level = 0;
    let lastPhase = '';
    let raf = 0;
    let late = 0; // frames that came late, less the ones on time
    let sharp = 2; // canvas pixels per screen pixel, at most
    const frame = (t: number) => {
      raf = requestAnimationFrame(frame);
      const p = phaseRef.current;
      // Full speed only while Ultron thinks or talks; standing by behind another window, 10 a second.
      const front = document.hasFocus();
      const gap = p === 'thinking' || p === 'speaking' ? (front ? 14 : 33) : front || p !== 'idle' ? 33 : 100;
      if (t - last < gap - 4) return;
      const dt = last ? (t - last) / 1000 : 0;
      // The graphics card can't keep up (an old one, or a game is using it): draw less.
      late = Math.max(0, late + (dt < 1 && dt * 1000 > gap + 20 ? 1 : -1));
      if (late > 25) {
        late = 0;
        if (!orb?.lighten()) sharp = 1;
      }
      last = t;
      // Browser voices expose no audio stream, so animate a synthetic level.
      const mouth = mouthRef.current;
      const speaking = mouth?.speaking ? loudness(mouth.out) * 4 : 0.35 + 0.25 * Math.sin(t / 90) * Math.sin(t / 233);
      const target = p === 'speaking' ? speaking : p === 'listening' ? (earsRef.current?.level ?? 0) * 6 : 0;
      level += (Math.min(target, 1) - level) * (1 - Math.exp(-dt * 17));

      const dpr = Math.min(window.devicePixelRatio || 1, sharp);
      const side = canvas.clientWidth;
      if (canvas.width !== Math.round(side * dpr)) canvas.width = canvas.height = Math.round(side * dpr);
      const accent = ACCENTS[settingsRef.current.accent].c;
      if (orb?.contextLost) return setFallen((n) => n + 1);
      if (orb) {
        const o = orbRef.current;
        const now = resolveOrbState({ phase: p, effort: o.effort, tools: o.tools, wakeAt: o.wakeAt, doneAt: o.doneAt, errorAt: o.errorAt, now: t });
        if (now !== state) {
          state = now;
          since = t;
        }
        try {
          orb.render({
            t: t / 1000,
            dt,
            params: params.step(state, dt),
            stateAge: (t - since) / 1000,
            amp: p === 'speaking' ? level : 0,
            listen: p === 'listening' ? level : 0,
            sinceWake: (t - o.wakeAt) / 1000,
            sinceDone: (t - o.doneAt) / 1000,
            accent,
          });
        } catch (e) {
          console.warn('[ultron] neural orb unavailable:', e);
          setFallen(2);
        }
        return;
      }
      if (!g || !mesh) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, side, side);
      // synapses fire on each change of state, with the voice, and nonstop while thinking
      if (p !== lastPhase) {
        fire(mesh, p === 'thinking' ? 14 : p === 'idle' ? 2 : 8, 6);
        lastPhase = p;
      }
      if (Math.random() < (p === 'thinking' ? 0.45 : p === 'idle' ? 0.012 : 0.03 + level * 0.9)) fire(mesh, 1 + Math.floor(level * 3), 4);
      drawSphere(g, mesh, side / 2, side * 0.26, t, level, accent);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      orb?.dispose();
    };
  }, [fallen, neural, showOrb]);

  const logRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [log]);

  // ------------------------------------------------------------------- view
  const status = {
    idle: 'In attesa',
    listening: settings.wakeWord ? <FollowUp until={awakeUntil} /> : 'In ascolto',
    thinking: 'Ci penso',
    speaking: 'Parlo',
  }[phase];
  const lastLine = log.findLast((l) => l.role !== 'system' && l.text)?.text;

  return (
    <div
      className={`jv jv-${phase} jv-look-${look} ${fullVision ? 'jv-vision-full' : ''} ${vision && visionFloat === 'app' ? 'jv-vision-mini' : ''}`}
      style={{ '--acc': ACCENTS[settings.accent].c } as CSSProperties}
    >
      {vision && (
        <Suspense>
          <VisionMode
            onExit={() => setVision(false)}
            onFloat={setVisionFloat}
            miniRef={visionMini}
            busy={phase === 'thinking' || phase === 'speaking'}
            onGesture={(g) => (g === 'stop' ? bargeRef.current() : void respond(lang === 'it-IT' ? 'Che cos’è questo?' : 'What is this?'))}
          />
        </Suspense>
      )}
      {fullVision && (
        <div className="jv-captions" aria-live="polite">
          {log.filter((l) => l.role !== 'system').slice(-2).map((l, i) => (
            <p key={i} className={`jv-cap jv-cap-${l.role}`}>{l.text || '···'}</p>
          ))}
        </div>
      )}
      {look === 'humanoid' && !fullVision && (
        <div className="jv-humanoid" aria-hidden>
          {/* its own opaque origin: code it loads from the CDN can never call Ultron's API */}
          <iframe ref={humanoidRef} onLoad={strike} src={`${humanoidOrigin}/sentinel/index.html`} title="Figura di Ultron" tabIndex={-1} sandbox="allow-scripts" />
        </div>
      )}
      <div className="jv-grid" aria-hidden />

      <header className="jv-top">
        <div>
          <div className="jv-brand">U·L·T·R·O·N</div>
          <div className="jv-sub">{online ? 'Attivo' : 'Non collegato: riavvia Ultron'}</div>
        </div>
        <div className="jv-top-right">
          <Clock />
          <button className="jv-icon" onClick={() => setDrawer('actions')} aria-label="Attività" title="Tutto quello che ho fatto"><History size={18} /></button>
          <button className="jv-icon" onClick={() => setDrawer('settings')} aria-label="Impostazioni" title="Impostazioni"><Settings2 size={18} /></button>
        </div>
      </header>

      <main className="jv-stage">
        <Card name="log" title="Conversazione" folded={!!folded.log} onFold={() => fold('log')}
          summary={folded.log && <span className="jv-sum">{lastLine ?? 'Ancora niente'}</span>}>
          <div ref={logRef} className="jv-log-body" aria-live="polite">
            {!log.length && <p className="jv-hint">{standbyHint(settings.autoListen, settings.wakeWord)}</p>}
            {log.map((l, i) => (
              <p key={i} className={`jv-line jv-${l.role}`}>
                {l.role !== 'system' && <b>{l.role === 'user' ? 'Tu' : 'Ultron'}</b>}
                {l.text || <span className="jv-dots" aria-label="ci penso">···</span>}
              </p>
            ))}
          </div>
        </Card>

        <div className="jv-core-wrap">
          {showOrb && (
            <button className="jv-core" onClick={onCore} aria-label={phase === 'idle' ? 'Ascolta' : phase === 'listening' ? 'Smetti di ascoltare' : 'Interrompi'}>
              <svg viewBox="0 0 400 400" className="jv-rings" aria-hidden>
                <g className="r1"><circle cx="200" cy="200" r="192" strokeWidth="9" strokeDasharray="1.4 5.3" opacity=".55" /></g>
                <g className="r1"><circle cx="200" cy="200" r="192" strokeWidth="16" strokeDasharray="2.5 98" /></g>
                <g className="r2"><circle cx="200" cy="200" r="172" strokeWidth="2.5" strokeDasharray="290 70" /></g>
                <g className="r3"><circle cx="200" cy="200" r="156" strokeWidth="7" strokeDasharray="38 13" opacity=".3" /></g>
                <g className="r4"><circle cx="200" cy="200" r="140" strokeWidth="1.5" strokeDasharray="210 230" /></g>
                <g className="r5"><circle cx="200" cy="200" r="124" strokeWidth="3" strokeDasharray="60 120" opacity=".8" /></g>
                <circle cx="200" cy="200" r="112" strokeWidth="1" opacity=".5" />
                <g className="jv-spin"><circle cx="200" cy="200" r="132" strokeWidth="4" strokeDasharray="90 740" /></g>
              </svg>
              {/* a new canvas for each orb: it keeps its first context type */}
              <canvas key={`${neural}${fallen}`} ref={canvasRef} className="jv-canvas" />
            </button>
          )}
          <div className="jv-status" role="status"><span className="jv-dot" />{status}</div>
          <div className="jv-mode-pills">
            <button className={`jv-vis-pill ${settings.autoListen ? 'jv-on' : ''}`} onClick={() => setHandsFree(!settings.autoListen)} aria-pressed={settings.autoListen}
              title="Ascolto da subito, senza premere Spazio">
              <Mic size={16} aria-hidden /> Mani libere
            </button>
            <button className={`jv-vis-pill ${vision ? 'jv-on' : ''}`} onClick={() => setVision(!vision)} aria-pressed={vision} title="Mostrami qualcosa con la webcam">
              <Eye size={16} aria-hidden /> Visione
            </button>
            <button className={`jv-vis-pill ${pilot ? 'jv-on' : ''}`} onClick={() => void togglePilot()} aria-pressed={!!pilot}
              title="Dimmi che cosa fare e muovo io mouse e tastiera. Esc due volte mi ferma.">
              <Crosshair size={16} aria-hidden /> Pilota{pilot && ` · ${pilotLabel(pilot)}`}
            </button>
          </div>
          <p className="jv-live" aria-live="polite">{heardLive && `“${heardLive}”`}</p>
        </div>

        <div className="jv-right">
          <Card name="sys" title="Sistema" folded={!!folded.sys} onFold={() => fold('sys')}
            summary={folded.sys && stats && (
              <span className="jv-sum jv-sum-meters">
                <Meter mini label="CPU" pct={stats.cpu} />
                <Meter mini label="RAM" pct={(100 * stats.ram_used) / stats.ram_total} />
                {stats.gpu && <Meter mini label="GPU" pct={stats.gpu.util} />}
              </span>
            )}>
            <SystemBody stats={stats} cpu={cpu} onRam={() => setDrawer('ram')} />
          </Card>
          <Card name="now" title="Adesso" folded={!!folded.now} onFold={() => fold('now')}
            summary={<span className="jv-sum"><span className={`jv-pulse jv-pulse-${phase}`} />{status}</span>}>
            <NowBody actions={stats?.actions ?? []} />
          </Card>
        </div>
      </main>

      <form className="jv-bar" onSubmit={sendTyped}>
        <button type="button" className={`jv-mic ${micOn ? 'on' : ''}`} onClick={onCore} aria-label={micOn ? 'Smetti di ascoltare' : 'Ascolta'}>
          {phase === 'speaking' || phase === 'thinking' ? <Square size={18} /> : micOn ? <Mic size={20} /> : <MicOff size={20} />}
        </button>
        <input value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Scrivi a Ultron" placeholder="Scrivi a Ultron…" autoComplete="off" />
        <button type="submit" className="jv-icon" aria-label="Invia" disabled={!draft.trim()}><Send size={18} /></button>
      </form>

      {tour !== null && <Suspense><UltronTour key={tour} start={tour} onClose={closeTour} /></Suspense>}
      {drawer === 'actions' && <ActivityDrawer onClose={() => setDrawer(null)} />}
      {drawer === 'ram' && <RamDrawer onClose={() => setDrawer(null)} />}
      {drawer === 'settings' && (
        <SettingsDrawer
          settings={settings} update={update} lang={lang} look={look} setLook={setLook} setHandsFree={setHandsFree}
          openTour={() => (setDrawer(null), setTour('start'))}
          recordVoice={() => (setDrawer(null), setTour('voice'))}
          onClose={() => setDrawer(null)}
        />
      )}
    </div>
  );
}
