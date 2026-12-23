import { useEffect, useRef, useState } from 'react';
import { Check, Mic, Square } from 'lucide-react';
import { getJson, send } from '../lib/api';

export type TourStart = 'start' | 'voice';
const VOICE = 4; // the step that records the owner's voiceprint
const MAX_MS = 10000;

type Clip = { blob: Blob; secs: number };
type Voice = { lines: string[]; enrolled: boolean } | null;

// What Ultron can do, grouped, with something to say for each (matches its tools).
const SKILLS: Array<[string, string, string]> = [
  ['Ogni giorno', 'Meteo, ricerche sul web, promemoria, il tuo Google Calendar, il riassunto del mattino', '“Ultron, ricordami alle 18 di chiamare mamma”'],
  ['WhatsApp', 'Mi scrivi anche dal telefono. Prima di toccare il PC ti chiedo un sì', '“Che cosa ho in calendario domani?”'],
  ['Posta', 'Leggo le email nuove e preparo le risposte. Non parte niente senza il tuo sì', '“Ultron, ho email nuove?”'],
  ['Il PC', 'Apro e chiudo app e siti, trovo e sposto file, musica, volume, luminosità, blocco e spegnimento', '“Ultron, apri Spotify e alza il volume”'],
  ['Schermo e browser', 'Leggo quello che hai sullo schermo e uso il browser al posto tuo', '“Ultron, che cosa c’è sullo schermo?”'],
  ['Memoria del PC', 'Ti dico quali programmi usano più RAM e controllo la salute del computer', '“Ultron, che cosa occupa la RAM?”'],
  ['Ricordi', 'Tengo a mente quello che mi dici e lo dimentico quando vuoi', '“Ultron, ricorda che la palestra è di martedì”'],
];

/** First-run tour of the window, or only its voice setup. */
export function UltronTour({ start, onClose }: { start: TourStart; onClose: () => void }) {
  const [step, setStep] = useState(start === 'voice' ? VOICE : 0);
  const [voice, setVoice] = useState<Voice>(null);
  useEffect(() => {
    void getJson<Voice>('/v1/ultron/voice').then((d) => d && setVoice(d));
  }, []);
  const steps = ['Benvenuto', 'Parlare con me', 'Che cosa so fare', 'La finestra', 'La tua voce', 'Pronto'];
  const last = step === steps.length - 1;
  // Skipping or finishing without a voiceprint still asks for one (it's what keeps
  // Ultron from obeying its own voice, videos and other people). "Più tardi" there closes.
  const close = () => (voice && !voice.enrolled && step !== VOICE ? setStep(VOICE) : onClose());
  return (
    <div className="jv-scrim jv-tour-scrim">
      <section className="jv-panel jv-tour" role="dialog" aria-modal="true" aria-label={`Guida: ${steps[step]}`}>
        <div className="jv-tour-dots" aria-hidden>
          {steps.map((s, i) => <span key={s} className={i === step ? 'on' : i < step ? 'done' : ''} />)}
        </div>
        <small className="jv-tour-count">Passo {step + 1} di {steps.length} · {steps[step]}</small>
        {step === 0 && (
          <>
            <h2>Sono Ultron</h2>
            <p>Il tuo assistente su questo PC. Rispondo alle domande, uso il computer, leggo la posta e ti ricordo gli impegni, tutto a voce.</p>
            <p>Questa guida dura circa un minuto. Alla fine imparo la tua voce, così prendo ordini solo da te.</p>
          </>
        )}
        {step === 1 && (
          <>
            <h2>Parlare con me</h2>
            <ul>
              <li>Premi <kbd>Spazio</kbd> o tocca il nucleo e parla. Con <b>Mani libere</b> ascolto da subito.</li>
              <li>Parlami sopra, o di’ <b>“basta”</b>, per fermarmi.</li>
              <li>Se preferisci scrivere, usa la casella in basso.</li>
              <li>Prima di inviare, cancellare, pagare o pubblicare aspetto il tuo <b>“sì”</b>.</li>
            </ul>
          </>
        )}
        {step === 2 && (
          <>
            <h2>Che cosa so fare</h2>
            <dl className="jv-skills">
              {SKILLS.map(([name, what, ex]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{what}<small>{ex}</small></dd>
                </div>
              ))}
            </dl>
          </>
        )}
        {step === 3 && (
          <>
            <h2>La finestra</h2>
            <ul>
              <li><b>A sinistra:</b> quello che ci siamo detti.</li>
              <li><b>A destra:</b> come sta il PC e che cosa sto facendo. Tocca il titolo di un riquadro per chiuderlo.</li>
              <li><b>Visione:</b> mi mostri qualcosa con la webcam. <b>Pilota:</b> muovo io mouse e tastiera; premi Esc due volte per fermarmi.</li>
              <li><b>In alto a destra:</b> tutto quello che ho fatto e le impostazioni.</li>
            </ul>
          </>
        )}
        {step === VOICE && <VoiceSetup voice={voice} setVoice={setVoice} />}
        {last && (
          <>
            <h2>Siamo pronti</h2>
            <p>Prova a dire:</p>
            <ul>
              <li>“Ultron, che tempo fa?”</li>
              <li>“Ultron, che cosa occupa la RAM?”</li>
              <li>“Ultron, ricordami tra dieci minuti di bere.”</li>
            </ul>
          </>
        )}
        <footer className="jv-tour-foot">
          {!last && <button className="jv-reset" onClick={step === VOICE ? onClose : close}>{step === VOICE ? 'Più tardi' : 'Salta la guida'}</button>}
          <span />
          {step > 0 && <button className="jv-reset" onClick={() => setStep(step - 1)}>Indietro</button>}
          <button className="jv-reset jv-go" onClick={() => (last ? close() : setStep(step + 1))} autoFocus>
            {last ? 'Fine' : 'Avanti'}
          </button>
        </footer>
      </section>
    </div>
  );
}

function VoiceSetup({ voice, setVoice }: { voice: Voice; setVoice: (v: Voice) => void }) {
  const lines = voice?.lines ?? [];
  const enrolled = !!voice?.enrolled;
  const setEnrolled = (e: boolean) => setVoice({ lines, enrolled: e });
  const [clips, setClips] = useState<(Clip | null)[]>([null, null, null]);
  const [rec, setRec] = useState<number | null>(null); // line being recorded
  const [secs, setSecs] = useState(0);
  const [status, setStatus] = useState('');
  const recRef = useRef<{ r: MediaRecorder; stream: MediaStream; t0: number; timer: number } | null>(null);

  useEffect(() => () => recRef.current?.stream.getTracks().forEach((t) => t.stop()), []);

  const stop = () => recRef.current?.r.state === 'recording' && recRef.current.r.stop();

  const record = async (i: number) => {
    if (rec !== null) return stop();
    setStatus('');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const r = new MediaRecorder(stream);
      const parts: Blob[] = [];
      r.ondataavailable = (e) => e.data.size && parts.push(e.data);
      const t0 = performance.now();
      r.onstop = () => {
        clearInterval(recRef.current?.timer);
        stream.getTracks().forEach((t) => t.stop());
        const s = (performance.now() - t0) / 1000;
        recRef.current = null;
        setRec(null);
        if (s < 1.5) return setStatus('Troppo breve. Premi il microfono, leggi tutta la frase, poi ferma.');
        setClips((c) => c.map((x, j) => (j === i ? { blob: new Blob(parts, { type: r.mimeType }), secs: s } : x)));
      };
      r.start();
      const timer = window.setInterval(() => {
        const ms = performance.now() - t0;
        setSecs(ms / 1000);
        if (ms > MAX_MS) r.stop();
      }, 100);
      recRef.current = { r, stream, t0, timer };
      setSecs(0);
      setRec(i);
    } catch (e) {
      setStatus(`Microfono non disponibile: ${(e as Error).message}`);
    }
  };

  const save = async () => {
    const form = new FormData();
    clips.forEach((c, i) => c && form.append(`clip${i}`, c.blob, `clip${i}.webm`));
    setStatus('Imparo la tua voce…');
    try {
      const r = await fetch('/v1/ultron/voice', { method: 'POST', body: form });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `errore ${r.status}`);
      setEnrolled(true);
      setClips([null, null, null]);
      setStatus('Fatto. Da ora prendo ordini solo dalla tua voce.');
    } catch (e) {
      setStatus(`Non sono riuscito a salvarla: ${(e as Error).message}`);
    }
  };

  const forget = async () => {
    await send('/v1/ultron/voice', 'DELETE');
    setEnrolled(false);
    setStatus('Dimenticata. Rispondo a chiunque finché non la registri di nuovo.');
  };

  const next = clips.findIndex((c) => !c);
  return (
    <>
      <h2>La tua voce</h2>
      <p>
        {enrolled
          ? 'Conosco già la tua voce. Registrala di nuovo per sostituirla.'
          : 'Leggi le frasi ad alta voce, con il tuo tono normale. Mi servono per distinguerti dalla mia voce, dai video e dalle altre persone. Restano su questo PC.'}
      </p>
      <ol className="jv-voice">
        {(lines.length ? lines : ['…', '…', '…']).map((line, i) => (
          <li key={i} className={rec === i ? 'rec' : clips[i] ? 'ok' : i === next ? 'next' : ''}>
            <span className="jv-voice-line">“{line}”</span>
            <button
              className="jv-icon"
              onClick={() => void record(i)}
              disabled={!lines.length || (rec !== null && rec !== i)}
              aria-label={rec === i ? 'Ferma' : clips[i] ? 'Registra di nuovo' : 'Registra'}
            >
              {rec === i ? <Square size={16} /> : clips[i] ? <Check size={16} /> : <Mic size={16} />}
            </button>
            {rec === i && <small className="jv-voice-rec">● Registro {secs.toFixed(1)} s · tocca per fermare</small>}
          </li>
        ))}
      </ol>
      <div className="jv-voice-actions">
        <button className="jv-reset jv-go" onClick={() => void save()} disabled={next !== -1 || rec !== null}>
          Salva la mia voce
        </button>
        {enrolled && <button className="jv-reset" onClick={() => void forget()}>Dimentica la mia voce</button>}
      </div>
      <p className="jv-voice-status" role="status">{status}</p>
    </>
  );
}
