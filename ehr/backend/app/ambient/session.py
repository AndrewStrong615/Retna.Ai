"""An ambient session: consent and recording state, the transcript, and incremental drafting.

State machine (every change is logged with a time, never with words):

    awaiting_consent --consent--> recording <--pause/resume--> paused
    recording|paused --stop--> stopped
    any --discard--> discarded          (transcript and cache wiped; no draft)
    any --withdraw_consent--> withdrawn (transcript and cache wiped; no draft)

- Segments are accepted only while recording. While paused or stopped, only REPLACEMENTS of segments already received
  (same id, or `corrects` an existing id) are accepted: those are late corrections of speech recorded with consent.
  Anything else is rejected and not stored (the count is reported).
- No audio is ever accepted. Transcript text lives in memory; snapshot() returns it for an integrator who must
  resume an interrupted session (store it encrypted, delete it on discard/withdraw), and discard()/withdraw wipe it.
- draft() re-extracts only utterances whose words changed since the last draft (cache by utterance key), then
  reconciles everything (cheap, deterministic).

Concurrency (one session may be used from several threads, e.g. FastAPI's thread pool):
- Every state change and every read of the transcript happens under a short lock. The lock is NEVER held while an
  extractor (a network call) runs, so withdraw/discard/pause never wait for the provider.
- discard()/withdraw_consent() bump `generation` and replace the cache. A draft() that started earlier captured the
  old generation: the extractor is asked between batches whether to stop (no further provider request), and whatever
  an already-running request returns is thrown away. Nothing from an old generation is ever written to the cache or
  returned.
- draft() captures the transcript revision with its snapshot. If the transcript changed while the extractor ran, the
  draft is rebuilt from a fresh snapshot (unchanged utterances come from the cache), up to MAX_REGENERATIONS times;
  a returned draft always describes exactly the revision it is labelled with.
"""
import datetime as dt
import hashlib
import inspect
import json
import threading
import time

from .. import deid
from . import events, reconcile
from .contracts import AmbientDraft, EncounterContext, IdentityResolution, Processing, Segment, TranscriptInput
from .extractors import Cancelled, Usage, default_extractor, ensure_allowed
from .privacy import AmbientError, ConsentError, log
from .transcript import TranscriptStore, utterances

STATES = ("awaiting_consent", "recording", "paused", "stopped", "discarded", "withdrawn")
NO_DRAFT = ("discarded", "withdrawn", "awaiting_consent")
MAX_REGENERATIONS = 3
MAX_IDENTITY_HOLDS = 500        # a visit has a handful; past this every further warning joins ONE catch-all hold (never dropped)
OVERFLOW_ID = "idh_overflow"


class DraftInvalidated(ConsentError):
    """The session was discarded or consent withdrawn while this draft was being made: nothing is returned."""


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class AmbientSession:
    def __init__(self, encounter_id: str, extractor=None, context: EncounterContext | None = None):
        self.encounter_id = encounter_id
        # production refuses simulation here too, so no entry point can fall back to it silently
        self.extractor = ensure_allowed(extractor if extractor is not None else default_extractor())
        self.context = context or EncounterContext()
        self._lock = threading.RLock()
        self.generation = 0
        self.state = "awaiting_consent"
        self.consent_log: list[dict] = []
        self.store = TranscriptStore()
        self.cache: dict[str, object] = {}
        self.usage = Usage()
        self.rejected = 0
        self.identity_resolutions: list[dict] = []     # explicit physician identity actions (never spoken words)
        # Identity safety state, kept APART from the transcript: every identity warning ever seen in a final segment (registered
        # when the segment arrives and again when a draft derives one), so revising or deleting its words cannot make it vanish.
        self.identity_holds: dict[str, dict] = {}
        # Bumped by every physician decision and every newly registered warning. A draft made against an older value is never
        # published (it is regenerated), and an action that names an older value is refused.
        self.identity_version = 0
        self._published = None          # (key, draft): the last draft, served again while nothing it depends on has changed

    # ------------------------------------------------------------------ consent / recording status
    def _event(self, event, **extra):
        self.consent_log.append({"event": event, "at": _now(), "state": self.state, **extra})
        log("state", encounter=self.encounter_id, event=event, state=self.state)

    def give_consent(self, given_by: str, method: str):
        """given_by: 'patient' | 'guardian' | 'representative'; method: 'verbal' | 'written' | 'electronic'."""
        with self._lock:
            self._give_consent(given_by, method)

    def _give_consent(self, given_by, method):
        if self.state != "awaiting_consent":
            raise ConsentError(f"consent can only be given before recording starts (state {self.state})")
        if given_by not in ("patient", "guardian", "representative") or method not in ("verbal", "written", "electronic"):
            raise ConsentError("consent needs given_by (patient|guardian|representative) and method (verbal|written|electronic)")
        self.state = "recording"
        self._event("consent_given", given_by=given_by, method=method)

    def pause(self):
        with self._lock:
            self._need("recording"); self.state = "paused"; self._event("paused")

    def resume(self):
        with self._lock:
            self._need("paused"); self.state = "recording"; self._event("resumed")

    def stop(self):
        with self._lock:
            self._need("recording", "paused"); self.state = "stopped"; self._event("stopped")

    def discard(self):
        with self._lock:
            self._wipe(); self.state = "discarded"; self._event("discarded")

    def withdraw_consent(self):
        with self._lock:
            self._wipe(); self.state = "withdrawn"; self._event("consent_withdrawn")

    def _wipe(self):
        # a new generation first: any draft in flight now sees it and stops / discards its results
        self.generation += 1
        self.store.clear()
        self.identity_resolutions = []
        self.identity_holds = {}
        self.identity_version = 0
        self._published = None
        self.cache = {}         # a NEW dict: an in-flight draft holding the old one cannot repopulate this one
        self.usage = Usage()

    def _need(self, *states):
        if self.state not in states:
            raise ConsentError(f"not allowed while {self.state}")

    def status(self) -> dict:
        with self._lock:
            return self._status()

    def _status(self) -> dict:
        return {"encounter_id": self.encounter_id, "state": self.state, "recording": self.state == "recording",
                "consented": any(e["event"] == "consent_given" for e in self.consent_log) and self.state != "withdrawn",
                "segments": len(self.store.segments), "transcript_revision": self.store.revision,
                "rejected_segments": self.rejected, "consent_log": list(self.consent_log),
                "provider": self.extractor.name, "simulated": self.extractor.simulated}

    # ------------------------------------------------------------------ identity
    def resolve_identity(self, res: IdentityResolution) -> dict:
        """Release (or confirm as wrong) a wrong-patient hold. The only way to release one: spoken words never do.

        The caller (a future authenticated router; nothing is mounted) must build `res.resolved_by` from a verified login. This
        method refuses everything that is not exactly an attested physician action for THIS encounter, THIS patient and a hold
        that exists in the current draft: wrong role, other encounter, other or unknown patient (a session with no patient bound
        cannot be resolved), unknown or stale hold (the words changed), a closed session, reversing a confirmed wrong patient.
        A replay (same request id) or an already resolved hold changes nothing."""
        for _ in range(MAX_REGENERATIONS + 3):
            d = self.draft()                                       # raises ConsentError for a closed session; holds come from it
            with self._lock:
                self._need("recording", "paused", "stopped")
                if res.resolved_by.role != "physician":
                    raise AmbientError("not_authorized", "only a physician can resolve a patient-identity hold")
                if res.encounter_id != self.encounter_id:
                    raise AmbientError("bad_input", "the resolution names another encounter")
                if not self.context.patient_id:
                    raise AmbientError("bad_input", "this session is not bound to a patient, so identity cannot be resolved here")
                if res.patient_id != self.context.patient_id:
                    raise AmbientError("bad_input", "the resolution names another patient")
                if d.identity.version != self.identity_version:
                    continue                                       # a decision or a new warning arrived while this draft was read
                hold = next((h for h in d.identity.holds if h.id == res.hold_id), None)
                if hold is None:
                    raise AmbientError("bad_input", "no such identity hold in this draft (its words may have changed): re-read the draft")
                if any(r["request_id"] == res.request_id for r in self.identity_resolutions):
                    return {"status": "already_resolved", "hold_id": hold.id}
                if res.expected_version is not None and res.expected_version != self.identity_version:
                    raise AmbientError("conflict", "an identity decision was made since this draft was read: re-read the draft and decide again", True)
                if hold.status == "wrong_patient_confirmed":
                    if res.action == "confirm_right_patient":
                        raise AmbientError("bad_input", "this hold was confirmed as the wrong patient and cannot be reversed here")
                    return {"status": "already_resolved", "hold_id": hold.id}
                if hold.status == "resolved" and res.action == "confirm_right_patient":
                    return {"status": "already_resolved", "hold_id": hold.id}
                self.identity_resolutions.append({
                    "hold_id": hold.id, "action": res.action, "user_id": res.resolved_by.user_id, "role": res.resolved_by.role,
                    "auth_session_id": res.resolved_by.auth_session_id, "request_id": res.request_id, "patient_id": res.patient_id,
                    "at": _now(), "reason": res.reason})
                self.identity_version += 1                         # check and write happen under one lock: actions are serialized
                self._event("identity_resolved", hold_id=hold.id, action=res.action, user_id=res.resolved_by.user_id)
                return {"status": "released" if res.action == "confirm_right_patient" else "confirmed_wrong", "hold_id": hold.id}
        raise AmbientError("conflict", "identity decisions kept arriving while this one was checked; retry", True)

    # ------------------------------------------------------------------ transcript
    def ingest(self, segments: list[Segment]) -> dict:
        with self._lock:
            return self._ingest(segments)

    def _ingest(self, segments: list[Segment]) -> dict:
        if self.state in ("discarded", "withdrawn", "awaiting_consent"):
            raise ConsentError(f"segments are not accepted while {self.state}")
        counts = {"added": 0, "replaced": 0, "duplicate": 0, "stale": 0, "conflict": 0, "rejected": 0}
        fresh: list[str] = []
        for s in segments:
            if self.state != "recording":
                known = s.id in self.store.segments or (s.corrects and s.corrects in self.store.segments)
                if not known:
                    counts["rejected"] += 1
                    self.rejected += 1
                    continue
            what = self.store.add(s)
            counts[what] += 1
            if what in ("added", "replaced") and s.final:
                fresh.append(s.id)
        self._remember_warnings(fresh)
        log("ingest", encounter=self.encounter_id, **counts)
        return counts

    def _remember_warnings(self, ids: list[str]):
        """Register the identity warnings in the utterances that the segments just ingested belong to, the moment they arrive: same
        joining of fragments, same masking, same detector and same id as a draft. A warning split over several segments ("...the
        wrong—" / "—patient's chart") is therefore remembered as soon as its last piece lands, whatever happens to the pieces later.
        Only the neighbourhood of each new segment is read (a bisect plus a window), never the whole transcript."""
        seen: set[str] = set()
        for sid in ids:
            seg = self.store.segments.get(sid)
            if seg is None or not seg.final:
                continue
            window = [w for w in self.store.neighbours(sid) if self._counts(w)]
            if self.extractor.needs_deid:
                window = [self._masked(w) for w in window]
            for u in utterances(window):
                first = u.pieces[0].segment.id
                if first in seen or not any(p.segment.id == sid for p in u.pieces):
                    continue
                seen.add(first)
                for hid, quote in events.warnings(self.encounter_id, first, u.text):
                    self._register(hid, quote, first)

    def _counts(self, w: Segment) -> bool:
        """Would a draft read this segment? (final, not empty, not hidden by a final correction)"""
        if not w.final or not w.text.strip():
            return False
        hider = self.store.segments.get(self.store.hidden.get(w.id, ""))
        return not (w.id in self.store.hidden and (hider is None or hider.final))

    def _scan_all(self):
        """Register every warning of the transcript as it stands (a restored snapshot that has no registry yet)."""
        segs = [w for w in self.store.ordered() if self._counts(w)]
        if self.extractor.needs_deid:
            segs = [self._masked(w) for w in segs]
        for u in utterances(segs):
            for hid, quote in events.warnings(self.encounter_id, u.pieces[0].segment.id, u.text):
                self._register(hid, quote, u.pieces[0].segment.id)

    def _register(self, hid: str, quote: str, segment_id: str):
        if hid not in self.identity_holds and len(self.identity_holds) >= MAX_IDENTITY_HOLDS:
            hid, quote, segment_id = OVERFLOW_ID, "(more identity warnings than this service tracks one by one)", ""
        if hid not in self.identity_holds:
            self.identity_holds[hid] = {"id": hid, "quote": quote, "segment_id": segment_id, "registered_at": _now()}
            self.identity_version += 1

    # ------------------------------------------------------------------ drafting
    def draft(self) -> AmbientDraft:
        t0 = time.perf_counter()
        regenerations = 0
        while True:
            with self._lock:                                      # 1. atomic snapshot
                if self.state in NO_DRAFT:
                    raise ConsentError(f"no draft while {self.state}")
                gen, rev = self.generation, self.store.revision
                raw, skipped = self.store.usable()
                ignored = list(self.store.ignored) + skipped
                notes = [dict(n) for n in self.store.notes]
                received = self.store.received
                context = self.context.model_copy(deep=True)
                cache = self.cache
                known = dict(cache)
                # "right patient" counts only for the patient the physician named; "wrong patient" is the safe direction and always counts
                resolutions = [dict(r) for r in self.identity_resolutions
                               if r["action"] == "confirm_wrong_patient" or r.get("patient_id") == context.patient_id]
                registry = {k: dict(v) for k, v in self.identity_holds.items()}
                ident = self.identity_version
                ckey = (gen, rev, ident, len(resolutions), context.model_dump_json())
                if self._published is not None and self._published[0] == ckey:
                    log("draft_cached", encounter=self.encounter_id)
                    again = self._published[1].model_copy(deep=True)       # nothing changed: no extraction, no rebuild
                    again.processing.utterances_extracted, again.processing.cache_hits = 0, again.processing.utterances
                    again.processing.regenerations, again.processing.elapsed_ms = 0, round((time.perf_counter() - t0) * 1000, 3)
                    return again
            segs = [self._masked(s, context) for s in raw] if self.extractor.needs_deid else raw
            utts = utterances(segs)
            todo = [u for u in utts if u.key not in known]
            usage = Usage()
            got = {}
            if todo:                                              # 2. extraction, no lock held
                stop = lambda: self.generation != gen or self.state in NO_DRAFT
                try:
                    got = self._extract(todo, utts, usage, stop)
                except Cancelled:
                    raise DraftInvalidated("draft invalidated: the session was discarded or consent withdrawn") from None
                missing = [u for u in todo if u.key not in got]
            with self._lock:                                      # 3. validate, then publish
                if self.generation != gen or self.state in NO_DRAFT or self.cache is not cache:
                    log("draft_invalidated", encounter=self.encounter_id)
                    raise DraftInvalidated("draft invalidated: the session was discarded or consent withdrawn")
                self.usage.calls += usage.calls
                self.usage.input_tokens += usage.input_tokens
                self.usage.output_tokens += usage.output_tokens
                self.usage.dropped += usage.dropped
                self.usage.quarantined += usage.quarantined
                self.usage.eye_removed += usage.eye_removed
                if todo and missing:
                    raise AmbientError("invalid_output", f"extractor returned no result for {len(missing)} utterances", True)
                self.cache.update(got)          # content-keyed: valid for this generation even if the text moved on
                if self.store.revision != rev or self.identity_version != ident:
                    regenerations += 1
                    log("draft_regenerate", encounter=self.encounter_id, regenerations=regenerations)
                    if regenerations > MAX_REGENERATIONS:
                        raise AmbientError("transcript_changed", "the transcript kept changing while the draft was made; retry", True)
                    continue
                pairs = [(u, self.cache[u.key]) for u in utts]
                proc = Processing(provider=self.extractor.name, simulated=self.extractor.simulated, model=self.extractor.model,
                                  extractor_version=self.extractor.version, prompt_version=self.extractor.prompt_version,
                                  transcript_revision=rev, transcript_digest=self.store.digest(segs),
                                  segments_received=received, utterances=len(utts), utterances_extracted=len(todo),
                                  cache_hits=len(utts) - len(todo), provider_calls=self.usage.calls,
                                  input_tokens=self.usage.input_tokens, output_tokens=self.usage.output_tokens,
                                  unverified_facts_dropped=self.usage.dropped, facts_quarantined=self.usage.quarantined,
                                  eye_labels_removed=self.usage.eye_removed, regenerations=regenerations, elapsed_ms=0)
                out = reconcile.build(pairs, context, proc, ignored, self.encounter_id, notes, resolutions, registry, ident)
                for h in out.identity.holds:                       # warnings only this draft derived (a restored or older session)
                    if h.warning_in_transcript:
                        self._register(h.id, h.warning_quote, "")
                out.identity.version = self.identity_version
                self._published = ((gen, rev, self.identity_version, len(resolutions), context.model_dump_json()), out.model_copy(deep=True))
                out.processing.elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)
                log("draft", encounter=self.encounter_id, utterances=len(utts), extracted=len(todo), facts=len(out.facts),
                    ms=out.processing.elapsed_ms)
                return out

    def _extract(self, todo, utts, usage, stop):
        fn = self.extractor.extract_many
        try:
            takes_stop = "should_stop" in inspect.signature(fn).parameters
        except (TypeError, ValueError):
            takes_stop = False
        if takes_stop:
            return fn(todo, utts, usage, should_stop=stop)
        if stop():                       # an extractor without the hook: at least never start after a withdrawal
            raise Cancelled()
        return fn(todo, utts, usage)

    def _masked(self, s: Segment, context: EncounterContext | None = None) -> Segment:
        d = (context or self.context).deid
        dob = dt.date.fromisoformat(d["dob"]) if d.get("dob") else None
        return s.model_copy(update={"text": deid.mask(s.text, d.get("first_name", ""), d.get("last_name", ""), dob)})

    # ------------------------------------------------------------------ interrupted sessions
    def snapshot(self) -> dict:
        """Everything needed to resume (no audio, no cache). Contains transcript text: store it encrypted."""
        with self._lock:
            return self._snapshot()

    def _snapshot(self) -> dict:
        snap = {"schema_version": SNAPSHOT_VERSION, "encounter_id": self.encounter_id, "state": self.state,
                "consent_log": self.consent_log, "context": self.context.model_dump(), "rejected": self.rejected,
                "store": self.store.to_dict(), "identity_resolutions": [dict(r) for r in self.identity_resolutions],
                "identity_holds": {k: dict(v) for k, v in self.identity_holds.items()}, "identity_version": self.identity_version}
        snap["checksum"] = _checksum(snap)
        return snap

    @classmethod
    def restore(cls, snap: dict, extractor=None) -> "AmbientSession":
        """Resume from snapshot(). Restoring must never make a draft look safer than it was:
        - 1.2 snapshots carry the whole transcript store (revision conflicts, history, corrections, ignored segments) and
          a checksum; a checksum that does not match is REFUSED (truncated or edited snapshot);
        - older snapshots (1.0 / 1.1) never saved the revision notes, so what they hid cannot be known: the segments are
          restored, and the draft gets a BLOCKING transcript_revision issue telling the physician to re-check the
          transcript against the source before signing."""
        if snap.get("state") in ("discarded", "withdrawn"):
            raise ConsentError("a discarded or withdrawn session cannot be restored")
        version = snap.get("schema_version", "1.0")
        if version not in RESTORABLE:
            raise AmbientError("bad_input", f"snapshot schema {version!r} is not supported")
        if version == SNAPSHOT_VERSION:
            if snap.get("checksum") != _checksum({k: v for k, v in snap.items() if k != "checksum"}):
                raise AmbientError("bad_input", "snapshot checksum does not match: refusing to restore a changed or truncated snapshot")
            if "store" not in snap or "notes" not in snap["store"]:
                raise AmbientError("bad_input", "snapshot is missing its transcript safety state")
        if not snap.get("consent_log"):
            raise ConsentError("snapshot has no consent record: cannot restore")
        s = cls(snap["encounter_id"], extractor, EncounterContext(**snap.get("context", {})))
        s.consent_log = list(snap["consent_log"])
        s.rejected = snap.get("rejected", 0)
        s.identity_resolutions = [dict(r) for r in snap.get("identity_resolutions", [])
                                  if r.get("action") in ("confirm_right_patient", "confirm_wrong_patient") and r.get("hold_id")]
        s.identity_holds = {k: dict(v) for k, v in (snap.get("identity_holds") or {}).items()
                            if isinstance(v, dict) and v.get("id") == k and isinstance(v.get("quote"), str)}
        try:
            s.identity_version = max(int(snap.get("identity_version", 0) or 0), 0)
        except (TypeError, ValueError) as exc:
            raise AmbientError("bad_input", "snapshot identity version is not a number") from exc
        if version == SNAPSHOT_VERSION:
            try:
                s.store = TranscriptStore.from_dict(snap["store"])
            except (KeyError, TypeError, ValueError) as exc:
                raise AmbientError("bad_input", "snapshot transcript state is incomplete") from exc
        else:
            for d in snap["segments"]:
                s.store.add(Segment(**d))
            s.store.hidden.update(snap.get("hidden", {}))
            s.store.history.update({k: list(v) for k, v in snap.get("history", {}).items()})
            s.store.received = len(snap["segments"])
            s.store.notes.append({"kind": "restored_without_safety_state", "segment_id": "*", "version": version})
        if "identity_holds" not in snap:                      # older snapshot: rebuild the registry from the words it holds
            s._scan_all()
        s.state = "paused" if snap["state"] == "recording" else snap["state"]   # resume needs an explicit resume()
        s._event("restored")
        return s


SNAPSHOT_VERSION = "1.2"
RESTORABLE = ("1.0", "1.1", SNAPSHOT_VERSION)


def _checksum(snap: dict) -> str:
    """sha256 of the canonical JSON: catches truncation or accidental edits. Not a signature (no key): store snapshots
    encrypted and access-controlled; the checksum is not a defence against someone who can rewrite them."""
    return hashlib.sha256(json.dumps(snap, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def process(inp: TranscriptInput, extractor=None, consent_given_by: str = "patient", consent_method: str = "verbal") -> AmbientDraft:
    """Offline one-shot (the evaluation interface): a complete transcript in, a draft out.
    The caller asserts that consent was obtained for the recording the transcript came from."""
    s = AmbientSession(inp.encounter_id, extractor, inp.context)
    s.give_consent(consent_given_by, consent_method)
    s.ingest(inp.segments)
    s.stop()
    return s.draft()
