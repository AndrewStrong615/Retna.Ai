"""Transcript store: what the speech engine sent, made consistent; then grouped into utterances.

Handles the messy parts of a live stream so the extractors only see clean text:
- the same segment sent twice (retry) -> ignored as a duplicate;
- the same id with new text (the engine re-recognised it) -> the newer text replaces the older one, where "newer" is:
    * by `revision` when both copies carry one (1.1): a lower revision is stale, an equal revision with different
      words is a conflict (the copy already held is kept, and the draft gets a blocking `transcript_revision` issue);
    * without revisions (1.0 senders): by arrival, EXCEPT that a final text this id already had before (a delayed retry
      of an older version) is stale and never overwrites the newer one; every unversioned replacement of a final text
      is reported (non-blocking issue), never silent;
- a provisional segment never replaces a final one (late retry) -> ignored as stale;
- `corrects: <id>` -> the named segment is hidden (also when the correction arrives first);
- out-of-order arrival -> ordered by start_ms, then seq, then arrival;
- a sentence broken by an interruption ("the left lens has some—" ... "—some cortical spokes") -> joined
  when the same speaker picks it up; a fragment nobody finished is marked incomplete.
"""
import bisect
import hashlib
from dataclasses import dataclass, field

from .contracts import Ignored, Segment

CONT_END = ("—", "–", "-", "...", "…")
JOIN_WITHIN_MS = 20000      # a speaker may finish a sentence up to 20 s later, after an interruption


@dataclass
class Piece:
    segment: Segment
    start: int                     # offset of this segment's text inside the utterance text
    end: int


@dataclass
class Utterance:
    speaker: str
    text: str
    pieces: list[Piece]
    incomplete: bool = False
    low_confidence: bool = False
    index: int = 0
    prev_key: str = ""             # key of the previous utterance (context for providers)

    @property
    def start_ms(self):
        return self.pieces[0].segment.start_ms

    @property
    def end_ms(self):
        return self.pieces[-1].segment.end_ms

    @property
    def key(self) -> str:
        """Content key for the extraction cache: same speaker + same words + same flags = same facts."""
        h = hashlib.sha256(f"{self.speaker}\x00{self.text}\x00{self.incomplete}\x00{self.low_confidence}".encode())
        return h.hexdigest()[:24]


@dataclass
class TranscriptStore:
    segments: dict[str, Segment] = field(default_factory=dict)
    arrival: dict[str, int] = field(default_factory=dict)
    hidden: dict[str, str] = field(default_factory=dict)        # segment id -> id of the segment that replaced it
    ignored: list[Ignored] = field(default_factory=list)
    revision: int = 0
    received: int = 0
    _n: int = 0
    history: dict[str, list[str]] = field(default_factory=dict)   # id -> earlier FINAL texts (stale-retry detection)
    notes: list[dict] = field(default_factory=list)               # revision conflicts / unversioned replacements
    # Sorted index of the segments (key, id), kept up to date one segment at a time: finding the neighbours of a new segment is a
    # bisect, not a re-sort of the whole transcript (long visits).
    _sorted: list = field(default_factory=list)
    _timed: int = 0                                                # segments that carry start_ms (decides the order key)

    def add(self, seg: Segment) -> str:
        """Returns what happened: added | replaced | duplicate | stale | conflict."""
        self.received += 1
        old = self.segments.get(seg.id)
        if old is not None:
            if old.model_dump() == seg.model_dump():
                self.ignored.append(Ignored(segment_id=seg.id, reason="duplicate"))
                return "duplicate"
            if old.final and not seg.final:
                self.ignored.append(Ignored(segment_id=seg.id, reason="stale"))
                return "stale"
            if old.revision is not None and seg.revision is not None:
                if seg.revision < old.revision:
                    self.ignored.append(Ignored(segment_id=seg.id, reason="stale"))
                    return "stale"
                if seg.revision == old.revision:
                    self.ignored.append(Ignored(segment_id=seg.id, reason="conflict"))
                    self.notes.append({"kind": "conflict", "segment_id": seg.id, "revision": seg.revision})
                    return "conflict"
            elif old.revision is not None and seg.revision is None and old.final:
                # an unversioned copy cannot be ordered against a versioned one: keep the versioned text
                self.ignored.append(Ignored(segment_id=seg.id, reason="conflict"))
                self.notes.append({"kind": "conflict", "segment_id": seg.id, "revision": old.revision})
                return "conflict"
            elif seg.final and seg.text in self.history.get(seg.id, []):
                self.ignored.append(Ignored(segment_id=seg.id, reason="stale"))   # delayed retry of an older final text
                return "stale"
            elif old.final and seg.final and seg.revision is None:
                self.notes.append({"kind": "unversioned_replacement", "segment_id": seg.id})
            if old.final:
                self.history.setdefault(seg.id, []).append(old.text)
            self.segments[seg.id] = seg
            self._reindex(seg, old)
            self.revision += 1
            self._apply_correction(seg)
            return "replaced"
        self.segments[seg.id] = seg
        self.arrival[seg.id] = self._n
        self._n += 1
        self._reindex(seg, None)
        self.revision += 1
        self._apply_correction(seg)
        return "added"

    def _key(self, s: Segment):
        if self._timed == 0:       # nobody has a timestamp: the sender's numbers, else arrival
            return (s.seq if s.seq is not None else self.arrival[s.id], self.arrival[s.id])
        return (s.start_ms if s.start_ms is not None else float("inf"), s.seq if s.seq is not None else 0, self.arrival[s.id])

    def _rebuild_index(self):
        self._timed = sum(1 for s in self.segments.values() if s.start_ms is not None)
        self._sorted = sorted((self._key(s), s.id) for s in self.segments.values())

    def _reindex(self, seg: Segment, old: Segment | None):
        """Keep the sorted index current: one bisect per change. A change in whether ANY segment is timed changes the key itself, so
        that (rare) case rebuilds."""
        was = self._timed > 0
        oldkey = self._key(old) if old is not None else None
        self._timed += (seg.start_ms is not None) - (old is not None and old.start_ms is not None)
        if (self._timed > 0) != was:
            return self._rebuild_index()
        if old is not None:
            i = bisect.bisect_left(self._sorted, (oldkey, seg.id))
            if i < len(self._sorted) and self._sorted[i][1] == seg.id:
                del self._sorted[i]
        bisect.insort(self._sorted, (self._key(seg), seg.id))

    def neighbours(self, seg_id: str, span_ms: int = 120_000, at_least: int = 8) -> list[Segment]:
        """The segments around one segment in transcript order: everything within `span_ms` of it (the joiner lets one speaker finish a
        sentence up to 20 s later, so six links), and at least `at_least` on each side. Cost: a bisect plus the window."""
        seg = self.segments[seg_id]
        i = bisect.bisect_left(self._sorted, (self._key(seg), seg_id))
        lo = hi = i
        t = seg.start_ms
        def near(j):                                   # without timestamps only the fixed number of neighbours counts
            u = self.segments[self._sorted[j][1]].start_ms
            return t is not None and u is not None and abs(u - t) <= span_ms
        while lo > 0 and (i - lo < at_least or near(lo - 1)):
            lo -= 1
        while hi < len(self._sorted) - 1 and (hi - i < at_least or near(hi + 1)):
            hi += 1
        return [self.segments[k] for _, k in self._sorted[lo:hi + 1]]

    def _apply_correction(self, seg: Segment):
        if seg.corrects and seg.corrects != seg.id:
            self.hidden[seg.corrects] = seg.id

    # --- snapshot / restore: the WHOLE state, including what the draft's safety issues are built from
    def to_dict(self) -> dict:
        return {"segments": [self.segments[k].model_dump() for k in sorted(self.segments, key=self.arrival.get)],
                "arrival": dict(self.arrival), "hidden": dict(self.hidden),
                "ignored": [i.model_dump() for i in self.ignored], "revision": self.revision, "received": self.received,
                "n": self._n, "history": {k: list(v) for k, v in self.history.items()},
                "notes": [dict(n) for n in self.notes]}

    @classmethod
    def from_dict(cls, d: dict) -> "TranscriptStore":
        """Rebuild exactly (no re-adding through add(): that would re-judge segments and could lose a conflict)."""
        st = cls()
        for seg in d["segments"]:
            sg = Segment(**seg)
            st.segments[sg.id] = sg
        st.arrival = {k: int(v) for k, v in d["arrival"].items()}
        if set(st.arrival) != set(st.segments):
            raise ValueError("snapshot arrival order does not match its segments")
        st.hidden = dict(d["hidden"])
        st.ignored = [Ignored(**i) for i in d["ignored"]]
        st.revision, st.received, st._n = int(d["revision"]), int(d["received"]), int(d["n"])
        st.history = {k: list(v) for k, v in d["history"].items()}
        st.notes = [dict(n) for n in d["notes"]]
        st._rebuild_index()
        return st

    def clear(self):
        self.segments.clear(); self.arrival.clear(); self.hidden.clear(); self.ignored.clear()
        self.history.clear(); self.notes.clear()
        self._sorted.clear(); self._timed = 0
        self.revision += 1

    def ordered(self) -> list[Segment]:
        return [self.segments[k] for _, k in self._sorted]

    def usable(self) -> tuple[list[Segment], list[Ignored]]:
        out, skipped = [], []
        for s in self.ordered():
            hider = self.segments.get(self.hidden.get(s.id, ""))
            if s.id in self.hidden and (hider is None or hider.final):   # a PROVISIONAL correction hides nothing yet
                skipped.append(Ignored(segment_id=s.id, reason="replaced"))
            elif not s.final:
                skipped.append(Ignored(segment_id=s.id, reason="provisional"))
            elif s.text.strip():
                out.append(s)
        return out, skipped

    def digest(self, segs: list[Segment]) -> str:
        h = hashlib.sha256()
        for s in segs:
            h.update(f"{s.id}\x00{s.speaker}\x00{s.text}\x01".encode())
        return h.hexdigest()[:16]


def _continues(text: str) -> bool:
    t = text.lstrip()
    return t.startswith(CONT_END) or (t[:1].islower() and not t.lower().startswith(("i ", "i'")))


def utterances(segs: list[Segment], low_conf: float = 0.6) -> list[Utterance]:
    """Group segments into utterances. A segment that ends in a dash or '...' waits for the same speaker's next
    segment (within JOIN_WITHIN_MS, even across another speaker's interruption) when that one starts with a dash,
    '...' or a lower-case word; otherwise it stands alone, marked incomplete."""
    out: list[Utterance] = []
    open_frag: dict[str, Utterance] = {}
    for s in segs:
        text = s.text.strip()
        frag = open_frag.get(s.speaker)
        gap_ok = frag is not None and (s.start_ms is None or frag.end_ms is None or s.start_ms - frag.end_ms <= JOIN_WITHIN_MS)
        if frag is not None and gap_ok and _continues(text):
            joined = text.lstrip("—–-.… ")
            base = frag.text.rstrip("—–-.… ")
            start = len(base) + 1
            frag.text = base + " " + joined
            frag.pieces.append(Piece(s, start, start + len(joined)))
            frag.low_confidence |= (s.confidence is not None and s.confidence < low_conf)
            if not text.endswith(CONT_END):
                frag.incomplete = False
                del open_frag[s.speaker]
            continue
        if frag is not None:            # the old fragment was never finished
            del open_frag[s.speaker]
        u = Utterance(speaker=s.speaker, text=text, pieces=[Piece(s, 0, len(text))],
                      low_confidence=s.confidence is not None and s.confidence < low_conf)
        if text.endswith(CONT_END):
            u.incomplete = True
            open_frag[s.speaker] = u
        out.append(u)
    for i, u in enumerate(out):
        u.index = i
        u.prev_key = out[i - 1].key if i else ""
    return out


def segment_quote(u: Utterance, a: int, b: int) -> list[tuple[Segment, str]]:
    """Map a span of the utterance text back to the segments it came from, with each segment's own words."""
    out = []
    for p in u.pieces:
        lo, hi = max(a, p.start), min(b, p.end)
        if lo < hi:
            q = u.text[lo:hi].strip()   # joined text strips only dashes, so q is this segment's own words
            if q:
                out.append((p.segment, q))
    return out
