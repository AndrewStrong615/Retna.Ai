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
"""
import datetime as dt
import time

from .. import deid
from . import reconcile
from .contracts import AmbientDraft, EncounterContext, Processing, Segment, TranscriptInput
from .extractors import RuleExtractor, Usage
from .privacy import AmbientError, ConsentError, log
from .transcript import TranscriptStore, utterances

STATES = ("awaiting_consent", "recording", "paused", "stopped", "discarded", "withdrawn")


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class AmbientSession:
    def __init__(self, encounter_id: str, extractor=None, context: EncounterContext | None = None):
        self.encounter_id = encounter_id
        self.extractor = extractor or RuleExtractor()
        self.context = context or EncounterContext()
        self.state = "awaiting_consent"
        self.consent_log: list[dict] = []
        self.store = TranscriptStore()
        self.cache: dict[str, object] = {}
        self.usage = Usage()
        self.rejected = 0

    # ------------------------------------------------------------------ consent / recording status
    def _event(self, event, **extra):
        self.consent_log.append({"event": event, "at": _now(), "state": self.state, **extra})
        log("state", encounter=self.encounter_id, event=event, state=self.state)

    def give_consent(self, given_by: str, method: str):
        """given_by: 'patient' | 'guardian' | 'representative'; method: 'verbal' | 'written' | 'electronic'."""
        if self.state != "awaiting_consent":
            raise ConsentError(f"consent can only be given before recording starts (state {self.state})")
        if given_by not in ("patient", "guardian", "representative") or method not in ("verbal", "written", "electronic"):
            raise ConsentError("consent needs given_by (patient|guardian|representative) and method (verbal|written|electronic)")
        self.state = "recording"
        self._event("consent_given", given_by=given_by, method=method)

    def pause(self):
        self._need("recording"); self.state = "paused"; self._event("paused")

    def resume(self):
        self._need("paused"); self.state = "recording"; self._event("resumed")

    def stop(self):
        self._need("recording", "paused"); self.state = "stopped"; self._event("stopped")

    def discard(self):
        self._wipe(); self.state = "discarded"; self._event("discarded")

    def withdraw_consent(self):
        self._wipe(); self.state = "withdrawn"; self._event("consent_withdrawn")

    def _wipe(self):
        self.store.clear(); self.cache.clear()

    def _need(self, *states):
        if self.state not in states:
            raise ConsentError(f"not allowed while {self.state}")

    def status(self) -> dict:
        return {"encounter_id": self.encounter_id, "state": self.state, "recording": self.state == "recording",
                "consented": any(e["event"] == "consent_given" for e in self.consent_log) and self.state != "withdrawn",
                "segments": len(self.store.segments), "transcript_revision": self.store.revision,
                "rejected_segments": self.rejected, "consent_log": list(self.consent_log),
                "provider": self.extractor.name, "simulated": self.extractor.simulated}

    # ------------------------------------------------------------------ transcript
    def ingest(self, segments: list[Segment]) -> dict:
        if self.state in ("discarded", "withdrawn", "awaiting_consent"):
            raise ConsentError(f"segments are not accepted while {self.state}")
        counts = {"added": 0, "replaced": 0, "duplicate": 0, "stale": 0, "rejected": 0}
        for s in segments:
            if self.state != "recording":
                known = s.id in self.store.segments or (s.corrects and s.corrects in self.store.segments)
                if not known:
                    counts["rejected"] += 1
                    self.rejected += 1
                    continue
            counts[self.store.add(s)] += 1
        log("ingest", encounter=self.encounter_id, **counts)
        return counts

    # ------------------------------------------------------------------ drafting
    def draft(self) -> AmbientDraft:
        if self.state in ("discarded", "withdrawn", "awaiting_consent"):
            raise ConsentError(f"no draft while {self.state}")
        t0 = time.perf_counter()
        segs, skipped = self.store.usable()
        if self.extractor.needs_deid:
            segs = [self._masked(s) for s in segs]
        utts = utterances(segs)
        todo = [u for u in utts if u.key not in self.cache]
        hits = len(utts) - len(todo)
        if todo:
            got = self.extractor.extract_many(todo, utts, self.usage)
            missing = [u for u in todo if u.key not in got]
            if missing:
                raise AmbientError("invalid_output", f"extractor returned no result for {len(missing)} utterances", True)
            self.cache.update(got)
        pairs = [(u, self.cache[u.key]) for u in utts]
        proc = Processing(provider=self.extractor.name, simulated=self.extractor.simulated, model=self.extractor.model,
                          extractor_version=self.extractor.version, prompt_version=self.extractor.prompt_version,
                          transcript_revision=self.store.revision, transcript_digest=self.store.digest(segs),
                          segments_received=self.store.received, utterances=len(utts), utterances_extracted=len(todo),
                          cache_hits=hits, provider_calls=self.usage.calls, input_tokens=self.usage.input_tokens,
                          output_tokens=self.usage.output_tokens, unverified_facts_dropped=self.usage.dropped, elapsed_ms=0)
        out = reconcile.build(pairs, self.context, proc, self.store.ignored + skipped, self.encounter_id)
        out.processing.elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)
        log("draft", encounter=self.encounter_id, utterances=len(utts), extracted=len(todo), facts=len(out.facts),
            ms=out.processing.elapsed_ms)
        return out

    def _masked(self, s: Segment) -> Segment:
        d = self.context.deid
        dob = dt.date.fromisoformat(d["dob"]) if d.get("dob") else None
        return s.model_copy(update={"text": deid.mask(s.text, d.get("first_name", ""), d.get("last_name", ""), dob)})

    # ------------------------------------------------------------------ interrupted sessions
    def snapshot(self) -> dict:
        """Everything needed to resume (no audio, no cache). Contains transcript text: store it encrypted."""
        return {"schema_version": "1.0", "encounter_id": self.encounter_id, "state": self.state,
                "consent_log": self.consent_log, "context": self.context.model_dump(), "rejected": self.rejected,
                "segments": [self.store.segments[k].model_dump() for k in sorted(self.store.segments, key=self.store.arrival.get)],
                "hidden": dict(self.store.hidden)}

    @classmethod
    def restore(cls, snap: dict, extractor=None) -> "AmbientSession":
        s = cls(snap["encounter_id"], extractor, EncounterContext(**snap.get("context", {})))
        if snap["state"] in ("discarded", "withdrawn"):
            raise ConsentError("a discarded or withdrawn session cannot be restored")
        s.consent_log = list(snap["consent_log"])
        s.rejected = snap.get("rejected", 0)
        for d in snap["segments"]:
            s.store.add(Segment(**d))
        s.store.hidden.update(snap.get("hidden", {}))
        s.store.received = len(snap["segments"])
        s.state = "paused" if snap["state"] == "recording" else snap["state"]   # resume needs an explicit resume()
        s._event("restored")
        return s


def process(inp: TranscriptInput, extractor=None, consent_given_by: str = "patient", consent_method: str = "verbal") -> AmbientDraft:
    """Offline one-shot (the evaluation interface): a complete transcript in, a draft out.
    The caller asserts that consent was obtained for the recording the transcript came from."""
    s = AmbientSession(inp.encounter_id, extractor, inp.context)
    s.give_consent(consent_given_by, consent_method)
    s.ingest(inp.segments)
    s.stop()
    return s.draft()
