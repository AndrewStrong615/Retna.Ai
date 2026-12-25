// The assistant beside the doctor, step 2: what was said, against this patient's chart, while the patient is still in the chair.
// A moment after the text or the note has changed the server compares it (backend/app/listen.py; it reads only, without any paid AI) and answers with facts,
// mostly none: what was said, what is on file, its day. They stand as quiet lines, hold nothing up, and go when the words are corrected or with "Seen".
// Nobody hears what they say: the patient is in the room. Aloud there is only "please look at the screen", once, in a pause.
import { useCallback, useEffect, useRef, useState } from "react";
import { listen, type Fact } from "@/lib/encounter/adapter";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import { whenFree } from "@/lib/urgent";

const SETTLE_MS = 1200;       // a sentence is not compared while its next words arrive
const PAUSE_MS = 2500;        // nobody has said anything for so long: then the voice may
const GIVE_UP_MS = 30000;     // no such pause: the line on the screen has to do

/** `on`: chosen by this person. `quiet`: the microphone is on and nobody speaks. `look`: says "please look at the screen", where that is wanted. */
export function useListening(w: ReturnType<typeof useEncounter>, on: boolean, quiet: () => boolean, look: () => void) {
  const [all, setAll] = useState<Fact[]>([]), [seen, setSeen] = useState<Set<string>>(new Set());
  const said = useRef(new Set<string>()), busy = useRef(false), done = useRef(""), stands = useRef<Fact[]>([]);
  const { findings, billing, orders, medications } = w.note ?? {}, id = w.enc?.encounter_id;
  const body = on && id && (w.note || w.transcript.trim()) ? JSON.stringify({ transcript: w.transcript, ...(w.note && { findings, billing, orders, medications }) }) : "";
  const now = useRef(body); now.current = body;
  const compare = useCallback(async () => {
    const mine = now.current;
    if (busy.current || !mine || mine === done.current || !id) return;
    busy.current = true;
    const facts = await listen(id, mine).then((x) => x.facts, () => null);      // no answer: nothing is said about it, and the next words ask again
    busy.current = false;
    if (now.current !== mine) { if (now.current) setTimeout(compare, SETTLE_MS); return; }      // compared with words that have changed meanwhile
    if (facts) { done.current = mine; whenFree(() => { if (now.current === mine) setAll(facts); }); }
  }, [id]);
  useEffect(() => { if (!body) { setAll([]); done.current = ""; return; } const t = setTimeout(compare, SETTLE_MS); return () => clearTimeout(t); }, [body, compare]);
  const facts = all.filter((f) => !seen.has(f.id));
  stands.current = facts;
  const fresh = facts.filter((f) => !said.current.has(f.id)).map((f) => f.id).join(" ");
  useEffect(() => {
    if (!fresh) return;
    const start = performance.now(); let since = 0;
    const t = setInterval(() => {
      const at = performance.now();
      if (at - start > GIVE_UP_MS) { clearInterval(t); return; }
      if (!quiet()) { since = 0; return; }
      since ||= at;
      if (at - since < PAUSE_MS) return;
      clearInterval(t); for (const f of stands.current) said.current.add(f.id);
      look();
    }, 100);
    return () => clearInterval(t);
  }, [fresh]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { facts, dismiss: (f: Fact) => setSeen((s) => new Set(s).add(f.id)) };
}
