import { useRef, useState, type PointerEvent } from "react";
import { useMusic } from "../lib/music";
import { Grip, X } from "./icons";
import { Eq } from "./ui";

interface Drag { i: number; to: number; dy: number; h: number }

/** The play queue from `from` on: tap a track to play it, drag its handle (or focus it and press ↑/↓) to move it,
 *  and remove it with the cross. Tracks before `from` stay put: Up next can't move a track above the one playing. */
export default function QueueList({ from = 0, empty }: { from?: number; empty?: string }) {
  const m = useMusic();
  const [drag, setDrag] = useState<Drag | null>(null);
  const startY = useRef(0);
  const last = m.queue.length - 1;
  const items = m.queue.slice(from);

  // Keys that survive a move (so a moved row keeps the focus): the path, and which copy of it this is.
  const seen = new Map<string, number>();
  const keys = items.map((q) => { const n = seen.get(q.path) ?? 0; seen.set(q.path, n + 1); return `${q.path}#${n}`; });

  const down = (i: number) => (e: PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    startY.current = e.clientY;
    setDrag({ i, to: i, dy: 0, h: e.currentTarget.closest("li")?.offsetHeight || 52 });
  };
  const moveTo = (i: number) => (e: PointerEvent<HTMLButtonElement>) => {
    if (!drag || drag.i !== i) return;
    const dy = e.clientY - startY.current;
    setDrag({ ...drag, dy, to: Math.max(from, Math.min(last, i + Math.round(dy / drag.h))) });
  };
  const up = (i: number) => () => {
    if (!drag || drag.i !== i) return;
    if (drag.to !== i) m.move(i, drag.to);
    setDrag(null);
  };
  // Where the other rows slide to make room while one is dragged.
  const shift = (i: number) => {
    if (!drag || i === drag.i) return 0;
    if (drag.i < i && i <= drag.to) return -drag.h;
    if (drag.to <= i && i < drag.i) return drag.h;
    return 0;
  };

  if (!items.length) return empty ? <ol className="list qlist"><li className="muted np-empty">{empty}</li></ol> : null;
  return (
    <ol className={`list qlist ${drag ? "dragging" : ""}`}>
      {items.map((q, j) => {
        const i = from + j, dy = drag?.i === i ? drag.dy : shift(i);
        return (
          <li key={keys[j]} className={`item qitem ${i === m.index ? "now" : ""} ${drag?.i === i ? "lifted" : ""}`}
            style={dy ? { transform: `translateY(${dy}px)` } : undefined}>
            <button className="qgrip" aria-label={`Move ${q.title}`} title="Drag to move, or use the arrow keys"
              onPointerDown={down(i)} onPointerMove={moveTo(i)} onPointerUp={up(i)} onPointerCancel={() => setDrag(null)}
              onKeyDown={(e) => {
                if (e.key === "ArrowUp" && i > from) { e.preventDefault(); m.move(i, i - 1); }
                else if (e.key === "ArrowDown" && i < last) { e.preventDefault(); m.move(i, i + 1); }
              }}>
              <Grip width={16} height={16} />
            </button>
            <span className="ord">{i === m.index ? <Eq playing={m.playing} /> : i - from + 1}</span>
            <button className="qjump" aria-label={`Play ${q.title}`} aria-current={i === m.index ? "true" : undefined} onClick={() => m.jump(i)}>
              <span className="t clamp">{q.title}</span>
              <span className="s clamp">{[q.artist, q.album].filter(Boolean).join(" · ")}</span>
            </button>
            <button className="btn quiet icon sm" aria-label={`Remove ${q.title} from the queue`} onClick={() => m.remove(i)}><X width={14} height={14} /></button>
          </li>
        );
      })}
    </ol>
  );
}
