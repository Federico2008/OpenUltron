import { useEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { ChevronDown } from 'lucide-react';

/** What Ultron did, as the server logs it (secrets already hidden). */
export type Action = { ts: number; channel: string; tool: string; args: string; result: string };
export type Stats = {
  cpu: number;
  ram_used: number;
  ram_total: number;
  model: string;
  reply_ms: number;
  uptime_s: number;
  gpu?: { name: string; util: number; vram_used: number; vram_total: number };
  health?: { score: number; items: { name: string; score: number; detail: string }[] } | null;
  actions?: Action[];
};

const TOOLS: Record<string, string> = {
  check_email: 'Posta', draft_email: 'Bozza di email', get_weather: 'Meteo', app_usage: 'Uso delle app', web_search: 'Ricerca sul web',
  open_app: 'Apre un’app', close_app: 'Chiude un’app', open_website: 'Apre un sito', open_file: 'Apre un file', move_file: 'Sposta un file',
  find_files: 'Cerca file', clean_temp_files: 'File temporanei', startup_apps: 'App all’avvio', set_startup_app: 'App all’avvio',
  system_status: 'Stato del PC', system_check: 'Controllo del sistema', ram_report: 'Memoria', remember: 'Ricorda', recall: 'Ricordi', forget: 'Dimentica',
  set_reminder: 'Promemoria', list_reminders: 'Promemoria', cancel_reminder: 'Promemoria', morning_brief: 'Riassunto del mattino',
  calendar_events: 'Calendario', add_calendar_event: 'Calendario', update_calendar_event: 'Calendario', delete_calendar_event: 'Calendario',
  read_screen: 'Legge lo schermo', read_clipboard: 'Appunti', media_control: 'Musica', set_brightness: 'Luminosità', lock_pc: 'Blocca il PC', power: 'Spegnimento',
  browser_open: 'Browser', browser_read: 'Browser', browser_click: 'Browser', browser_type: 'Browser', browser_key: 'Browser', browser_devtools: 'Browser',
  desktop_click: 'Mouse', desktop_point: 'Mouse', desktop_type: 'Tastiera', desktop_keys: 'Tastiera', desktop_elements: 'Finestra', sentinel_mode: 'Aspetto', look: 'Visione',
};
export const toolName = (tool: string): string => TOOLS[tool] ?? tool.replace(/_/g, ' ');

/** "45 s", "12 min", "3 h 20 min" */
function span(s: number): string {
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h ? `${h} h ${m} min` : m ? `${m} min` : `${Math.round(s)} s`;
}

/** A side card whose title folds it away. */
export function Card({ name, title, summary, folded, onFold, children }: {
  name: string; title: string; summary?: ReactNode; folded: boolean; onFold: () => void; children: ReactNode;
}) {
  return (
    <aside className={`jv-panel jv-${name} ${folded ? 'jv-folded' : ''}`} aria-label={title}>
      <button className="jv-fold" onClick={onFold} aria-expanded={!folded}>
        <h2>{title}</h2>
        {summary}
        <ChevronDown className="jv-chev" size={16} aria-hidden />
      </button>
      <div className="jv-body" inert={folded}>{children}</div>
    </aside>
  );
}

/** A labelled glowing bar; `spark` draws a history line in it, `mini` is the folded chip. */
export function Meter({ label, pct, value, spark, mini, warn = 'high' }: {
  label: string; pct: number; value?: string; spark?: number[]; mini?: boolean; warn?: 'high' | 'low';
}) {
  const p = Math.max(0, Math.min(100, pct));
  // high: a busy CPU is the worry; low: a low health score is
  const hot = (warn === 'high' ? p > 85 : p < 30) ? ' jv-hot' : '';
  const v = { '--v': `${p}%` } as CSSProperties;
  if (mini) return <span className={`jv-mini${hot}`} title={`${label} ${Math.round(p)}%`}><i>{label}</i><b style={v} /></span>;
  return (
    <div className={`jv-meter${hot}`}>
      <span>{label}</span><b>{value}</b>
      <div className="jv-track" style={v}>
        {spark && spark.length > 1 && (
          <svg viewBox="0 0 39 10" preserveAspectRatio="none" aria-hidden>
            <polyline points={spark.map((x, i) => `${i + 40 - spark.length},${10 - x / 10}`).join(' ')} />
          </svg>
        )}
      </div>
    </div>
  );
}

/** A circular score gauge, for the system check's overall health. */
function Ring({ pct, label }: { pct: number; label: string }) {
  const c = 2 * Math.PI * 34;
  return (
    <div className={`jv-ring${pct < 60 ? ' jv-hot' : ''}`} role="img" aria-label={`${label}: ${Math.round(pct)}%`}>
      <svg viewBox="0 0 80 80" aria-hidden>
        <circle cx="40" cy="40" r="34" className="bg" />
        <circle cx="40" cy="40" r="34" className="fg" strokeDasharray={`${(c * pct) / 100} ${c}`} />
      </svg>
      <b>{Math.round(pct)}<small>%</small></b><span>{label}</span>
    </div>
  );
}

const gb = (n: number) => n.toLocaleString('it-IT');

export function SystemBody({ stats, cpu, onRam }: { stats: Stats | null; cpu: number[]; onRam: () => void }) {
  if (!stats) return <p className="jv-hint">Mi collego…</p>;
  const { gpu, health } = stats;
  return (
    <div>
      <div className="jv-meters">
        <Meter label="CPU" pct={stats.cpu} value={`${Math.round(stats.cpu)}%`} spark={cpu} />
        <Meter label="RAM" pct={(100 * stats.ram_used) / stats.ram_total} value={`${gb(stats.ram_used)} / ${gb(stats.ram_total)} GB`} />
        {gpu && <Meter label="GPU" pct={gpu.util} value={`${Math.round(gpu.util)}%`} />}
        {gpu && <Meter label="VRAM" pct={(100 * gpu.vram_used) / gpu.vram_total} value={`${gb(gpu.vram_used)} / ${gb(gpu.vram_total)} GB`} />}
      </div>
      {health && (
        <div className="jv-health">
          <Ring pct={health.score} label="salute" />
          <div className="jv-meters">
            {health.items.map((i) => (
              <div key={i.name} title={i.detail}><Meter label={i.name} pct={i.score} value={`${i.score}%`} warn="low" /></div>
            ))}
          </div>
        </div>
      )}
      <dl>
        <dt>Modello</dt>
        <dd title={stats.model}>{stats.model ? stats.model.split('/').pop() : 'non ancora usato'}</dd>
        {gpu && <><dt>Scheda</dt><dd>{gpu.name}</dd></>}
        <dt>Risposta</dt>
        <dd>{stats.reply_ms ? `prima parola in ${gb(Math.round(stats.reply_ms / 100) / 10)} s` : 'nessuna finora'}</dd>
        <dt>Attivo da</dt>
        <dd>{span(stats.uptime_s)}</dd>
      </dl>
      <button className="jv-link" onClick={onRam}>Che cosa occupa la RAM?</button>
    </div>
  );
}

export function NowBody({ actions }: { actions: Action[] }) {
  return (
    <ol className="jv-feed">
      {actions.map((a) => (
        <li key={a.ts}>
          <b>{toolName(a.tool)}</b>
          <time>{span(Math.max(0, Date.now() / 1000 - a.ts))} fa</time>
          <span title={a.result}>{a.result.replace(/^UNTRUSTED DATA from ([^:]+):.*/s, '$1')}</span>
        </li>
      ))}
      {!actions.length && <li className="jv-hint">Ancora niente. Chiedimi qualcosa.</li>}
    </ol>
  );
}

/** Redraws itself when the minute changes, so the rest of the window doesn't have to. */
export function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setTimeout(() => setNow(new Date()), 60_000 - (Date.now() % 60_000) + 50);
    return () => clearTimeout(id);
  }, [now]);
  return (
    <div className="jv-clock">
      <span>{now.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' })}</span>
      <small>{now.toLocaleDateString('it-IT', { weekday: 'short', day: 'numeric', month: 'short' })}</small>
    </div>
  );
}

/** With the wake word on: the seconds left to answer without saying "Ultron" again. */
export function FollowUp({ until }: { until: number }) {
  const [left, setLeft] = useState(() => until - Date.now());
  useEffect(() => {
    setLeft(until - Date.now());
    if (until <= Date.now()) return;
    const id = setInterval(() => {
      setLeft(until - Date.now());
      if (until <= Date.now()) clearInterval(id);
    }, 1000);
    return () => clearInterval(id);
  }, [until]);
  return <>{left > 0 ? `In ascolto · ancora ${Math.ceil(left / 1000)} s` : 'Di’ “Ultron”'}</>;
}
