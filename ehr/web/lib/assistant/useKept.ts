// What the assistant keeps for an open visit: the doctor's reminders and which of its lines were seen (backend/app/assistant_kept.py). It is there again after the
// doctor has left the visit, and on another computer.
//  - One request at a time. What was pressed here counts at once on the page and is sent behind it, again and again until the server has it: every save can come twice.
//  - What the server says is taken over, except where something of this window is still on its way.
//  - After the signature the server has forgotten all of it. What stands on the page stays there until "Done" or until the page is left.
import { useCallback, useEffect, useRef, useState } from "react";
import { keepThing, keptThings, type Thing } from "@/lib/encounter/adapter";
import { whenFree } from "@/lib/urgent";
import { useReturn } from "@/lib/useReturn";

/** Words of the doctor, to be seen again before the patient leaves. `saved`: the server has them, so that this page may be left. */
export type Reminder = { item: string; text: string; saved: boolean };
const AGAIN_MS = [1500, 3000, 6000, 12000, 30000], WAIT_MS = 3000;      // WAIT_MS: so long nothing is shown that may have been put away already
const NONE = { reminders: [] as Reminder[], seen: new Set<string>(), ready: false, closed: false };

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
/** `id`: the visit, undefined where there is none. `on`: open, and this doctor's own. */
export function useKept(id: string | undefined, on: boolean) {
  const [shown, setShown] = useState(NONE);
  const st = useRef({ ...NONE }), box = useRef<Thing[]>([]), put = useRef(new Set<string>()), off = useRef(false), misses = useRef(0), alive = useRef(true), looked = useRef(false);
  const running = useRef<Promise<void> | null>(null), timer = useRef<ReturnType<typeof setTimeout>>(undefined), now = useRef({ id, on }); now.current = { id, on };
  /** `soon`: a press of the doctor changes the page at once; what comes from the server waits until no finger is down. */
  const show = (next: Partial<typeof NONE>, soon = false) => { st.current = { ...st.current, ...next }; const f = () => { if (alive.current) setShown(st.current); }; if (soon) f(); else whenFree(f); };

  const look = async () => {
    const got = await keptThings(now.current.id!), mine = st.current.reminders.filter((r) => !r.saved);
    looked.current = true;
    // two windows asked for the same words at the same moment: one reminder, the older one, and both windows choose the same
    got.reminders.forEach((r, i) => { if (!put.current.has(r.item) && got.reminders.slice(0, i).some((x) => !put.current.has(x.item) && same(x.text, r.text))) { put.current.add(r.item); box.current.push({ kind: "reminder", item: r.item, done: true }); } });
    show({ ready: true, reminders: [...got.reminders.filter((r) => !put.current.has(r.item) && !mine.some((m) => m.item === r.item)).map((r) => ({ ...r, saved: true })), ...mine], seen: new Set([...st.current.seen, ...got.seen]) });
  };
  const send = async (t: Thing) => {
    try { await keepThing(now.current.id!, t); } catch (x: any) { if (![400, 413, 422].includes(x?.status)) throw x; box.current.shift(); return; }      // it can never be kept: it stays on this page, and leaving asks
    box.current.shift();
    if (t.kind === "reminder" && !t.done) show({ reminders: st.current.reminders.map((r) => (r.item === t.item ? { ...r, saved: true } : r)) });
  };
  /** Asks once what is kept, then sends what is waiting. Two rounds never overlap. */
  const round = useCallback((ask = false): Promise<void> => {
    clearTimeout(timer.current);
    return running.current ??= (async () => {
      let again = ask;
      try {
        while (now.current.id && now.current.on && !off.current && (again || !looked.current || box.current.length)) {
          if (again || !looked.current) { again = false; await look(); } else await send(box.current[0]);
          misses.current = 0;
        }
      } catch (x: any) {
        if ([403, 404, 409].includes(x?.status)) { off.current = true; if (x.status === 409) show({ closed: true }); }      // signed or cancelled in another window: nothing is kept for it any more. What the server never had stays unsaved here, and leaving says so
        else if (alive.current) timer.current = setTimeout(() => void round(), AGAIN_MS[Math.min(misses.current++, AGAIN_MS.length - 1)]);
        if (!st.current.ready) show({ ready: true });
      }
    })().finally(() => { running.current = null; });
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const queue = (t: Thing) => { if (off.current) return; box.current.push(t); void round(); };

  useEffect(() => { alive.current = true; return () => { alive.current = false; clearTimeout(timer.current); }; }, []);
  useEffect(() => {
    if (!id || !on) return;
    void round(); const t = setTimeout(() => { if (!st.current.ready) show({ ready: true }); }, WAIT_MS);
    return () => clearTimeout(t);
  }, [id, on, round]);
  useReturn(() => { if (id && on) void round(true); });
  return { ...shown,
    /** The same words again: one that the server had may be done meanwhile in another window, or over after a day, so it is replaced by a new one instead of being taken for it. */
    add: (text: string) => {
      const was = st.current.reminders.filter((r) => same(r.text, text)); if (was.some((r) => !r.saved)) { void round(); return; }
      const item = crypto.randomUUID(); was.forEach((r) => put.current.add(r.item));
      show({ reminders: [...st.current.reminders.filter((r) => !was.includes(r)), { item, text, saved: false }] }, true); queue({ kind: "reminder", item, text }); was.forEach((r) => queue({ kind: "reminder", item: r.item, done: true }));
    },
    done: (item: string) => { put.current.add(item); show({ reminders: st.current.reminders.filter((r) => r.item !== item) }, true); queue({ kind: "reminder", item, done: true }); },
    see: (item: string) => { show({ seen: new Set(st.current.seen).add(item) }, true); queue({ kind: "seen", item }); },
    now: () => st.current,
    /** For the signing window: as the server has it at this moment, or as it stands here after `ms`. */
    fresh: (ms: number) => Promise.race([(async () => { await running.current; await round(true); })(), new Promise<void>((ok) => { setTimeout(ok, ms); })]) };
}
