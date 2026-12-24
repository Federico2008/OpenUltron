import { useCallback, useEffect, useRef, useState, type PointerEvent as RPointerEvent, type RefObject } from 'react';
import { IN_APP, visionFrame } from '../lib/vision';

// Vision mode: the webcam fills the HUD like a camera viewfinder. Asking a question
// sends that moment's frame (never a video, never saved). While Ultron drives the PC
// the desktop app shrinks the whole window to a small camera that stays on top; in a
// normal browser tab the camera floats inside the page.
//
// On the video, only what helps: Lens-style brackets around the object you hold up,
// your fingertips, and a hold-to-confirm ring for the two gestures. Hand tracking and
// object detection run in a sandboxed frame (MediaPipe), never with Ultron's API.

type Pt = [number, number];
type Hand = { pts: Pt[]; gesture: string; score: number };
type Obj = { label: string; score: number; box: [number, number, number, number] };
export type Float = 'none' | 'page' | 'app';
export type VisionGesture = 'stop' | 'ask';

// The two gestures. A gesture counts once it is seen in 4 of the last 6 frames with
// score >= 0.6 from a hand close to the camera, then held for `hold` ms.
const GESTURES: Record<string, { action: VisionGesture; label: string; done: string; hold: number; whenBusy: boolean }> = {
  Open_Palm: { action: 'stop', label: '✋ Tieni ferma: mi fermo', done: 'Fermo', hold: 600, whenBusy: true },
  Pointing_Up: { action: 'ask', label: '☝ Tieni: guardo', done: 'Guardo…', hold: 900, whenBusy: false },
};
const TIPS = [4, 8, 12, 16, 20];

const isPt = (p: unknown): p is Pt => Array.isArray(p) && typeof p[0] === 'number' && typeof p[1] === 'number';
const isHands = (a: unknown): a is Hand[] =>
  Array.isArray(a) && a.every((h) => h && Array.isArray(h.pts) && h.pts.length === 21 && h.pts.every(isPt) && typeof h.gesture === 'string' && typeof h.score === 'number');
const isObjs = (a: unknown): a is Obj[] =>
  Array.isArray(a) && a.every((o) => o && typeof o.label === 'string' && typeof o.score === 'number' && Array.isArray(o.box) && o.box.length === 4 && o.box.every((v: unknown) => typeof v === 'number'));

export function VisionMode({
  onExit,
  onGesture,
  onFloat,
  miniRef,
  busy,
}: {
  onExit: () => void;
  onGesture: (g: VisionGesture) => void;
  onFloat: (f: Float) => void;
  miniRef: RefObject<(() => void) | null>;
  /** Ultron is thinking or speaking: the open palm stops it. */
  busy: boolean;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [error, setError] = useState('');
  const [float, setFloatState] = useState<Float>('none');
  const [track, setTrack] = useState(true);
  const [trackState, setTrackState] = useState<'loading' | 'on' | 'failed'>('loading');
  const [pos, setPos] = useState({ x: 0, y: 0 });
  const gestureRef = useRef(onGesture);
  gestureRef.current = onGesture;
  const busyRef = useRef(busy);
  busyRef.current = busy;

  const setFloat = useCallback(
    (f: Float) => {
      setFloatState(f);
      onFloat(f);
    },
    [onFloat],
  );

  // Camera on while vision mode is open; off (light goes out) the moment it closes.
  useEffect(() => {
    let mine: MediaStream | null = null;
    let dead = false;
    navigator.mediaDevices
      .getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false })
      .then((s) => {
        if (dead) s.getTracks().forEach((t) => t.stop());
        else setStream((mine = s));
      })
      .catch((e: Error) => setError(`Fotocamera non disponibile: ${e.message}`));
    return () => {
      dead = true;
      mine?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const attach = useCallback(
    (v: HTMLVideoElement | null) => {
      if (v && stream && v.srcObject !== stream) {
        v.srcObject = stream;
        void v.play().catch(() => undefined);
      }
    },
    [stream],
  );

  useEffect(() => {
    visionFrame.grab = () => {
      const v = videoRef.current;
      if (!v?.videoWidth) return null;
      const w = Math.min(960, v.videoWidth);
      const c = document.createElement('canvas');
      c.width = w;
      c.height = Math.round((v.videoHeight * w) / v.videoWidth);
      c.getContext('2d')?.drawImage(v, 0, 0, c.width, c.height);
      return c.toDataURL('image/jpeg', 0.8); // unmirrored, so text on labels reads right
    };
    return () => {
      visionFrame.grab = () => null;
    };
  }, []);

  // ---------------------------------------------------------------- floating mini
  const mini = useCallback(() => {
    if (!IN_APP) setPos({ x: window.innerWidth - 340, y: window.innerHeight - 250 });
    setFloat(IN_APP ? 'app' : 'page');
  }, [setFloat]);

  useEffect(() => {
    miniRef.current = mini;
    return () => {
      miniRef.current = null;
    };
  }, [mini, miniRef]);

  useEffect(() => () => onFloat('none'), [onFloat]);

  const drag = (e: RPointerEvent<HTMLDivElement>) => {
    if (float !== 'page' || (e.target as HTMLElement).closest('button')) return;
    const start = { x: e.clientX - pos.x, y: e.clientY - pos.y };
    const move = (ev: PointerEvent) =>
      setPos({
        x: Math.max(0, Math.min(window.innerWidth - 320, ev.clientX - start.x)),
        y: Math.max(0, Math.min(window.innerHeight - 200, ev.clientY - start.y)),
      });
    const up = () => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', up);
    };
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
  };

  // ------------------------------------------------- tracking, gestures, objects
  useEffect(() => {
    if (!track || !stream) return;
    let ready = false;
    let waiting = false;
    let hands: Hand[] = [];
    let seenAt = 0;
    const hist: string[] = [];
    let hold: { g: string; t: number } | null = null;
    let flash: { text: string; until: number } | null = null;
    let cooldown = 0;
    const objHist: string[] = [];
    let obj: Obj | null = null;
    const sm: Record<string, number[]> = {}; // smoothed screen points and box
    const ease = (key: string, v: number[], a = 0.45) => {
      const o = sm[key];
      sm[key] = o && o.length === v.length ? o.map((x, i) => x + (v[i] - x) * a) : v;
      return sm[key];
    };

    const onMsg = (e: MessageEvent) => {
      if (e.source !== frameRef.current?.contentWindow) return; // only our tracker frame
      const d = e.data;
      if (d?.type === 'ready') {
        ready = true;
      } else if (d?.type === 'marks' && isHands(d.hands)) {
        waiting = false;
        setTrackState('on');
        // Only hands near the camera count (not someone in the background).
        const all: Hand[] = d.hands;
        hands = all.filter((h) => Math.max(...h.pts.map((p) => p[1])) - Math.min(...h.pts.map((p) => p[1])) > 0.16);
        seenAt = performance.now();
        const best = hands.reduce<Hand | null>((a, h) => (!a || h.score > a.score ? h : a), null);
        hist.push(best && best.score >= 0.6 ? best.gesture : 'None');
        if (hist.length > 6) hist.shift();
        if (d.objects !== undefined && isObjs(d.objects)) {
          const objs: Obj[] = d.objects;
          // the most prominent thing in front of you: big, confident, not the whole frame
          const top = objs
            .filter((o) => o.score >= 0.5 && o.box[2] * o.box[3] < 0.6)
            .sort((a, b) => b.score * b.box[2] * b.box[3] - a.score * a.box[2] * a.box[3])[0];
          objHist.push(top?.label ?? '');
          if (objHist.length > 3) objHist.shift();
          obj = top && objHist.filter((l) => l === top.label).length >= 2 ? top : null;
        }
      } else if (d?.type === 'error') {
        setTrackState('failed');
      }
    };
    addEventListener('message', onMsg);

    const send = setInterval(() => {
      const v = videoRef.current;
      const w = frameRef.current?.contentWindow;
      if (!v?.videoWidth || !w || waiting || !ready) return;
      waiting = true;
      createImageBitmap(v, { resizeWidth: 640, resizeHeight: Math.round((640 * v.videoHeight) / v.videoWidth) })
        .then((bm) => w.postMessage({ frame: bm }, '*', [bm]))
        .catch(() => (waiting = false));
      setTimeout(() => (waiting = false), 1000); // a lost reply never stalls tracking
    }, 66);

    let raf = 0;
    let blank = true;
    let acc = '';
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const c = canvasRef.current;
      const v = videoRef.current;
      if (!c || !v?.videoWidth) return;
      const now = performance.now();
      const fresh = now - seenAt < 400;
      // nothing to mark: leave the empty canvas alone
      const empty = !(fresh && (obj || hands.length)) && !(flash && now < flash.until);
      if (empty && blank) return;
      if (blank) acc = getComputedStyle(c).getPropertyValue('--acc').trim() || '#ff2a2a';
      blank = empty;
      const dpr = window.devicePixelRatio || 1;
      const cw = c.clientWidth;
      const ch = c.clientHeight;
      if (c.width !== Math.round(cw * dpr)) c.width = Math.round(cw * dpr);
      if (c.height !== Math.round(ch * dpr)) c.height = Math.round(ch * dpr);
      const g = c.getContext('2d');
      if (!g) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, cw, ch);
      // The video is object-fit: cover and mirrored (selfie view): map points the same way.
      const k = Math.max(cw / v.videoWidth, ch / v.videoHeight);
      const ox = (cw - v.videoWidth * k) / 2;
      const oy = (ch - v.videoHeight * k) / 2;
      const X = (x: number) => cw - (ox + x * v.videoWidth * k);
      const Y = (y: number) => oy + y * v.videoHeight * k;

      // Object: Lens-style corner brackets.
      if (obj && fresh) {
        const [bx, by, bw, bh] = obj.box;
        const [x1, y1, x2, y2] = ease('obj', [X(bx + bw), Y(by), X(bx), Y(by + bh)], 0.3);
        const L = Math.min(26, (x2 - x1) / 4, (y2 - y1) / 4);
        g.save();
        g.strokeStyle = '#fff';
        g.lineWidth = 3;
        g.lineCap = 'round';
        g.shadowColor = 'rgba(0,0,0,.6)';
        g.shadowBlur = 6;
        g.beginPath();
        for (const [cx, cy, sx, sy] of [[x1, y1, 1, 1], [x2, y1, -1, 1], [x1, y2, 1, -1], [x2, y2, -1, -1]]) {
          g.moveTo(cx, cy + sy * L);
          g.lineTo(cx, cy);
          g.lineTo(cx + sx * L, cy);
        }
        g.stroke();
        g.restore();
      } else delete sm.obj;

      // Fingertips: small soft dots, smoothed so they don't jitter.
      if (fresh) {
        g.save();
        g.fillStyle = '#fff';
        g.shadowColor = acc;
        g.shadowBlur = 12;
        hands.forEach((h, hi) => {
          for (const t of TIPS) {
            const [x, y] = ease(`h${hi}t${t}`, [X(h.pts[t][0]), Y(h.pts[t][1])]);
            g.beginPath();
            g.arc(x, y, 4.5, 0, Math.PI * 2);
            g.fill();
          }
        });
        g.restore();
      }

      // Gestures: hold-to-confirm ring around the palm, then the action.
      const stable = Object.keys(GESTURES).find((n) => hist.filter((x) => x === n).length >= 4) ?? null;
      const spec = stable ? GESTURES[stable] : null;
      const usable = spec && fresh && now > cooldown && spec.whenBusy === busyRef.current;
      if (!usable) hold = null;
      else if (!hold || hold.g !== stable) hold = { g: stable!, t: now };
      const palm = hands[0] && fresh ? ease('palm', [X(hands[0].pts[9][0]), Y(hands[0].pts[9][1])], 0.35) : null;
      if (hold && spec && palm) {
        const p = Math.min(1, (now - hold.t) / spec.hold);
        g.save();
        g.lineWidth = 5;
        g.lineCap = 'round';
        g.strokeStyle = 'rgba(255,255,255,.28)';
        g.beginPath();
        g.arc(palm[0], palm[1], 42, 0, Math.PI * 2);
        g.stroke();
        g.strokeStyle = acc;
        g.shadowColor = acc;
        g.shadowBlur = 14;
        g.beginPath();
        g.arc(palm[0], palm[1], 42, -Math.PI / 2, -Math.PI / 2 + p * Math.PI * 2);
        g.stroke();
        g.restore();
        chip(g, spec.label, palm[0], palm[1] - 60);
        if (p >= 1) {
          gestureRef.current(spec.action);
          flash = { text: spec.done, until: now + 1200 };
          cooldown = now + 2500;
          hold = null;
          hist.length = 0;
        }
      }
      if (flash && now < flash.until && palm) chip(g, `✓ ${flash.text}`, palm[0], palm[1] - 60, acc);
    };
    draw();
    return () => {
      removeEventListener('message', onMsg);
      clearInterval(send);
      cancelAnimationFrame(raf);
    };
  }, [track, stream]);

  const trackLabel = !track ? 'Gesti spenti' : trackState === 'on' ? 'Gesti attivi' : trackState === 'failed' ? 'Gesti non disponibili' : 'Carico i gesti…';

  return (
    <>
      <style>{CSS}</style>
      <div
        className={`jv-vis jv-vis-${float}`}
        style={float === 'page' ? { left: pos.x, top: pos.y } : undefined}
        onPointerDown={drag}
        role="region"
        aria-label="Fotocamera della modalità visione"
      >
        <video
          ref={(v) => {
            videoRef.current = v;
            attach(v);
          }}
          autoPlay
          muted
          playsInline
        />
        <canvas ref={canvasRef} className="jv-vis-marks" aria-hidden />
        <div className="jv-vis-badge">
          <span /> VISIONE · {stream ? 'fotocamera accesa' : error ? 'nessuna fotocamera' : 'accendo la fotocamera'}
        </div>
        <div className="jv-vis-bar">
          {float === 'none' ? (
            <button onClick={mini} title="La fotocamera resta piccola sopra le altre finestre">
              ⧉ Riduci
            </button>
          ) : (
            <button onClick={() => setFloat('none')}>⤢ Ingrandisci</button>
          )}
          {float === 'none' && (
            <button onClick={() => setTrack((t) => !t)} aria-pressed={track} title="Gesti della mano e riquadro sugli oggetti">
              {trackLabel}
            </button>
          )}
          <button onClick={onExit}>✕ Esci</button>
        </div>
        {float === 'none' && track && trackState === 'on' && (
          <div className="jv-vis-help" aria-hidden>
            <span>✋ mentre parlo: mi fermo</span>
            <span>☝ tieni il dito alzato: “che cos’è?”</span>
          </div>
        )}
        {error && <p className="jv-vis-err">{error}</p>}
      </div>
      {track && <iframe ref={frameRef} src="/vision-tracker/index.html" sandbox="allow-scripts" title="Riconoscimento dei gesti" hidden />}
    </>
  );
}

/** A small rounded label drawn on the canvas (never mirrored, so text reads right). */
function chip(g: CanvasRenderingContext2D, text: string, x: number, y: number, bg = 'rgba(8,8,12,.78)') {
  g.save();
  g.font = '600 14px system-ui, sans-serif';
  const w = g.measureText(text).width + 22;
  const left = x - w / 2;
  g.fillStyle = bg;
  g.beginPath();
  g.roundRect(left, y - 15, w, 28, 14);
  g.fill();
  g.fillStyle = '#fff';
  g.textBaseline = 'middle';
  g.fillText(text, left + 11, y - 1);
  g.restore();
}

const CSS = `
.jv-vis{position:fixed;inset:0;z-index:0;background:#000;overflow:hidden}
.jv-vis video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transform:scaleX(-1)}
.jv-vis-marks{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.jv-vis::after{content:"";position:absolute;inset:0;pointer-events:none;transition:box-shadow .4s;
  background:radial-gradient(ellipse at center,transparent 62%,rgba(0,0,0,.45))}
.jv-listening .jv-vis::after{box-shadow:inset 0 0 0 2px var(--acc),inset 0 0 70px rgba(255,42,42,.35)}
.jv-thinking .jv-vis::after{animation:jvVisThink 1.6s ease-in-out infinite}
.jv-speaking .jv-vis::after{animation:jvVisSpeak .9s ease-in-out infinite}
@keyframes jvVisThink{50%{box-shadow:inset 0 0 0 3px var(--acc),inset 0 0 110px rgba(255,42,42,.45)}}
@keyframes jvVisSpeak{0%,100%{box-shadow:inset 0 0 0 2px var(--acc),inset 0 0 60px rgba(255,42,42,.3)}50%{box-shadow:inset 0 0 0 4px var(--acc),inset 0 0 120px rgba(255,42,42,.5)}}
.jv-vis-badge{position:absolute;left:50%;top:78px;transform:translateX(-50%);z-index:3;display:flex;align-items:center;gap:8px;
  padding:6px 12px;border-radius:999px;background:rgba(0,0,0,.55);color:#fff;font:600 11px/1 system-ui;letter-spacing:.14em}
.jv-vis-badge span{width:8px;height:8px;border-radius:50%;background:#ff2a2a;box-shadow:0 0 10px #ff2a2a;animation:jvVisBlink 1.4s infinite}
@keyframes jvVisBlink{50%{opacity:.35}}
.jv-vis-bar{position:absolute;left:50%;top:112px;transform:translateX(-50%);z-index:3;display:flex;gap:8px}
.jv-vis-bar button{padding:8px 14px;border-radius:999px;border:1px solid rgba(255,255,255,.25);background:rgba(10,10,14,.7);
  color:#fff;font:600 13px system-ui;cursor:pointer;backdrop-filter:blur(6px)}
.jv-vis-bar button:hover{border-color:var(--acc,#ff2a2a)}
.jv-vis-help{position:absolute;left:24px;bottom:24px;z-index:3;display:flex;flex-direction:column;gap:6px;animation:jvVisFade 10s forwards}
.jv-vis-help span{padding:6px 12px;border-radius:999px;background:rgba(0,0,0,.5);color:#fff;font:500 12px system-ui;width:max-content}
@keyframes jvVisFade{0%,80%{opacity:1}100%{opacity:0}}
.jv-vis-err{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);z-index:3;color:#fff;background:rgba(0,0,0,.7);padding:14px 18px;border-radius:12px}
.jv-vis-app::after{display:none}
.jv-vis-app .jv-vis-badge{top:8px;font-size:9px}
.jv-vis-app .jv-vis-bar{top:auto;bottom:8px}
.jv-vis-app .jv-vis-bar button{padding:5px 10px;font-size:11px}
.jv-vis-page{inset:auto;width:320px;height:200px;z-index:50;border-radius:14px;border:1px solid var(--acc,#ff2a2a);
  box-shadow:0 10px 40px rgba(0,0,0,.6);cursor:grab;touch-action:none}
.jv-vis-page::after{display:none}
.jv-vis-page .jv-vis-badge{top:8px;font-size:9px}
.jv-vis-page .jv-vis-bar{top:auto;bottom:8px}
.jv-vis-page .jv-vis-bar button{padding:5px 10px;font-size:11px}
`;
