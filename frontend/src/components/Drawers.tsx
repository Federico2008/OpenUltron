import { useEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { getJson, send } from '../lib/api';
import { ACCENTS, DEFAULTS, type Accent, type Settings } from '../lib/settings';
import type { HudLang } from '../lib/ultron-lang';
import { toolName, type Action } from './Panels';

export type Look = 'orb' | 'humanoid';

/** The sheet that slides in from the right: settings, what Ultron did, who uses the memory. */
function Drawer({ title, wide, onClose, children }: { title: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  return (
    <div className="jv-scrim" onClick={onClose}>
      <aside className={`jv-drawer ${wide ? 'jv-actions' : ''}`} role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="jv-drawer-head">
          <h2>{title}</h2>
          <button className="jv-icon" onClick={onClose} aria-label="Chiudi" autoFocus><X size={18} /></button>
        </div>
        {children}
      </aside>
    </div>
  );
}

export function ActivityDrawer({ onClose }: { onClose: () => void }) {
  const [actions, setActions] = useState<Action[] | null>(null);
  useEffect(() => {
    void getJson<{ actions: Action[] }>('/v1/ultron/actions?limit=150').then((d) => setActions(d?.actions ?? []));
  }, []);
  return (
    <Drawer title="Attività" wide onClose={onClose}>
      <p className="jv-hint">Tutto quello che ho fatto, dal più recente. Password e codici sono nascosti.</p>
      {!actions?.length && <p className="jv-hint">{actions ? 'Ancora niente.' : 'Carico…'}</p>}
      <ol>
        {(actions ?? []).map((a, i) => (
          <li key={i}>
            <div>
              <b>{toolName(a.tool)}</b>
              <time>{new Date(a.ts * 1000).toLocaleString('it-IT', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} · {a.channel}</time>
            </div>
            {a.args !== '{}' && <code>{a.args}</code>}
            <span>{a.result}</span>
          </li>
        ))}
      </ol>
    </Drawer>
  );
}

type Ram = { used: number; total: number; apps: { name: string; bytes: number; processes: number }[]; advice: string[] };
const size = (n: number) =>
  n >= 2 ** 30 ? `${(n / 2 ** 30).toLocaleString('it-IT', { maximumFractionDigits: 1 })} GB` : `${Math.round(n / 2 ** 20)} MB`;

export function RamDrawer({ onClose }: { onClose: () => void }) {
  const [ram, setRam] = useState<Ram | null | 'failed'>(null);
  useEffect(() => {
    void getJson<Ram>('/v1/ultron/ram').then((d) => setRam(d ?? 'failed'));
  }, []);
  return (
    <Drawer title="Memoria" onClose={onClose}>
      {ram === null && <p className="jv-hint">Conto i programmi aperti…</p>}
      {ram === 'failed' && <p className="jv-hint">Non riesco a leggere la memoria. Riprova tra poco.</p>}
      {ram && ram !== 'failed' && (
        <>
          <p className="jv-hint">In uso {size(ram.used)} su {size(ram.total)}. I programmi più pesanti:</p>
          <ol className="jv-ram">
            {ram.apps.map((a) => (
              <li key={a.name} className={a.name === 'Ultron' ? 'me' : ''} style={{ '--v': `${(100 * a.bytes) / Math.max(ram.apps[0].bytes, 1)}%` } as CSSProperties}>
                <span>{a.name}</span><b>{size(a.bytes)}</b>
              </li>
            ))}
          </ol>
          {ram.advice.map((t) => <p key={t} className="jv-advice">{t}</p>)}
        </>
      )}
    </Drawer>
  );
}

const ROOM = ['Stanza rumorosa', 'Bassa', 'Normale', 'Alta', 'Stanza silenziosa'];

export function SettingsDrawer({ settings: s, update, lang, look, setLook, setHandsFree, openTour, recordVoice, onClose }: {
  settings: Settings;
  update: (patch: Partial<Settings>) => void;
  lang: HudLang;
  look: Look;
  setLook: (v: Look) => void;
  setHandsFree: (on: boolean) => void;
  openTour: () => void;
  recordVoice: () => void;
  onClose: () => void;
}) {
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  useEffect(() => {
    if (s.engine !== 'browser') return;
    const load = () => setVoices(speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(lang.slice(0, 2))));
    load();
    speechSynthesis.addEventListener('voiceschanged', load);
    return () => speechSynthesis.removeEventListener('voiceschanged', load);
  }, [s.engine, lang]);
  return (
    <Drawer title="Impostazioni" onClose={onClose}>
      <fieldset>
        <legend>Colore</legend>
        <div className="jv-swatches">
          {(Object.keys(ACCENTS) as Accent[]).map((k) => (
            <button key={k} className={s.accent === k ? 'on' : ''} style={{ '--sw': ACCENTS[k].c } as CSSProperties}
              onClick={() => update({ accent: k })} aria-label={ACCENTS[k].label} title={ACCENTS[k].label} aria-pressed={s.accent === k} />
          ))}
        </div>
      </fieldset>
      <label>
        Aspetto
        <select value={look} onChange={(e) => setLook(e.target.value as Look)}>
          <option value="orb">Sfera</option>
          <option value="humanoid">Figura umana (più pesante)</option>
        </select>
      </label>
      <label>
        Nucleo
        <select value={s.orb} onChange={(e) => update({ orb: e.target.value as Settings['orb'] })}>
          <option value="neural">Neurale (reagisce a quello che faccio)</option>
          <option value="classic">Classico (senza scheda video)</option>
        </select>
      </label>
      <label>
        Come ti ascolto
        <select value={s.ears} onChange={(e) => update({ ears: e.target.value as Settings['ears'] })}>
          <option value="browser">Browser: veloce, passa da internet</option>
          <option value="whisper">Whisper: resta sul PC, usa più memoria</option>
        </select>
      </label>
      <label>
        Voce
        <select value={s.engine} onChange={(e) => update({ engine: e.target.value as Settings['engine'] })}>
          <option value="ultron">Ultron (profonda, metallica)</option>
          <option value="browser">Voce del browser</option>
        </select>
      </label>
      {s.engine === 'browser' && (
        <>
          <label>
            Quale voce
            <select value={s.browserVoice} onChange={(e) => update({ browserVoice: e.target.value })}>
              <option value="">Automatica</option>
              {voices.map((v) => <option key={v.name} value={v.name}>{v.name.replace(/^Microsoft /, '')}</option>)}
            </select>
          </label>
          <label>
            Velocità <output>{s.rate.toFixed(2)}×</output>
            <input type="range" min="0.7" max="1.5" step="0.05" value={s.rate} onChange={(e) => update({ rate: Number(e.target.value) })} />
          </label>
        </>
      )}
      <label>
        Risposte
        <select value={s.replyStyle} onChange={(e) => update({ replyStyle: e.target.value as Settings['replyStyle'] })}>
          <option value="short">Brevi</option>
          <option value="detailed">Complete</option>
        </select>
      </label>
      <label>
        Come ti chiamo (resta su questo PC)
        <input value={s.callMe} onChange={(e) => update({ callMe: e.target.value })} placeholder="Il nome scelto all’installazione" />
      </label>
      <label>
        Quanto aspetto se ti fermi a metà frase <output>{(s.pauseMs / 1000).toLocaleString('it-IT', { minimumFractionDigits: 1 })} s</output>
        <input type="range" min="800" max="3000" step="100" value={s.pauseMs} onChange={(e) => update({ pauseMs: Number(e.target.value) })} />
      </label>
      {s.ears === 'whisper' && (
        <label>
          Sensibilità del microfono <output>{ROOM[s.sensitivity - 1]}</output>
          <input type="range" min="1" max="5" step="1" value={s.sensitivity} onChange={(e) => update({ sensitivity: Number(e.target.value) })} />
        </label>
      )}
      <label className="jv-check">
        <input type="checkbox" checked={s.bargeIn} onChange={(e) => update({ bargeIn: e.target.checked })} />
        Puoi interrompermi parlandomi sopra (meglio con le cuffie)
      </label>
      <label className="jv-check">
        <input type="checkbox" checked={s.autoListen} onChange={(e) => setHandsFree(e.target.checked)} />
        Mani libere: ascolto appena apri la finestra
      </label>
      <label className="jv-check">
        <input type="checkbox" checked={s.wakeWord} onChange={(e) => update({ wakeWord: e.target.checked })} />
        Rispondo solo se dici “Ultron” (nei 30 secondi dopo una risposta non serve)
      </label>
      <fieldset>
        <legend>La tua voce</legend>
        <button className="jv-reset" onClick={recordVoice}>Registra la mia voce</button>
        <button className="jv-reset" onClick={() => void send('/v1/ultron/voice', 'DELETE').then(recordVoice)}>Dimenticala e ricomincia</button>
      </fieldset>
      <button className="jv-reset" onClick={openTour}>Rivedi la guida</button>
      <button className="jv-reset" onClick={() => update(DEFAULTS)}>Ripristina le impostazioni</button>
      <p className="jv-hint jv-credit">
        Basato su <a href="https://github.com/codeWithNitish01/OpenUltron" target="_blank" rel="noopener noreferrer">Open Ultron</a> di Nitish, licenza Apache 2.0.
      </p>
    </Drawer>
  );
}
