"""Adapter for the FUTURE ambient conversation service, written from the agreed input format only (no code from the
session building that service is imported). Two transports, both read-only:

- command: `--service-cmd "python path/to/service.py"`. For each conversation the command is started, receives the
  conversation JSON on stdin and must print ONE canonical prediction JSON on stdout (docs/ADAPTERS.md). Exit code
  non-zero or invalid JSON = a failed case (scored as an empty prediction and listed under failures, never retried).
- http: `--service-url http://127.0.0.1:8765/ambient`. POST the conversation JSON, the body of a 200 reply is the
  prediction. Only loopback URLs are accepted, so a benchmark run can never send synthetic data to an outside service.

The prediction may include "capabilities" on its first reply; otherwise all categories are assumed expressible."""
import json
import shlex
import subprocess
import time
import urllib.parse
import urllib.request

from .. import schema
from .base import ALL_ACTIONS, ALL_CATEGORIES, Adapter

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class AmbientServiceAdapter(Adapter):
    capabilities = {"categories": ALL_CATEGORIES, "medication_actions": ALL_ACTIONS,
                    "reports": {"speaker": True, "status": True, "certainty": True, "segments": True}}

    def __init__(self, cmd=None, url=None, timeout_s=120):
        if bool(cmd) == bool(url):
            raise ValueError("give exactly one of --service-cmd or --service-url")
        if url:
            host = urllib.parse.urlparse(url).hostname
            if host not in LOOPBACK:
                raise ValueError(f"--service-url must be a loopback address, not {host!r}")
        self.cmd, self.url, self.timeout = (shlex.split(cmd) if cmd else None), url, timeout_s
        self.name = f"ambient service ({'cmd: ' + cmd if cmd else 'url: ' + url})"
        self._caps_seen = False

    def preflight(self, rows):
        import shutil
        problems = []
        if self.cmd and not shutil.which(self.cmd[0]):
            problems.append(f"service command not found: {self.cmd[0]}")
        return {"problems": problems, "notes": [], "comparable": True,
                "dependencies": {"service": self.cmd and " ".join(self.cmd) or self.url}}

    def _call(self, conv):
        body = json.dumps(conv)
        if self.cmd:
            p = subprocess.run(self.cmd, input=body, capture_output=True, text=True, timeout=self.timeout)
            if p.returncode != 0:
                raise RuntimeError(f"service exited {p.returncode}: {p.stderr[-300:]}")
            return json.loads(p.stdout)
        req = urllib.request.Request(self.url, data=body.encode("utf-8"), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:   # noqa: S310 (loopback only, checked above)
            return json.loads(r.read().decode("utf-8"))

    def predict(self, conv):
        t0 = time.perf_counter()
        try:
            p = self._call(conv)
        except Exception as exc:   # a failure is reported, never replaced by a guess
            return {"schema_version": "1.0", "encounter_id": conv["encounter_id"], "facts": [], "warnings": [],
                    "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 3)}
        wall = round((time.perf_counter() - t0) * 1000, 3)
        fail = lambda msg: {"schema_version": "1.0", "encounter_id": conv["encounter_id"], "facts": [],  # noqa: E731
                            "warnings": [], "error": msg, "latency_ms": wall}
        if not isinstance(p, dict):
            return fail("service reply is not a JSON object")
        # Capabilities are fixed by the FIRST reply for the whole run (none given = everything expressible). A later
        # reply that declares different capabilities fails its case: a provider may not shrink what counts as
        # 'expressible' case by case to dodge hard cases (docs/SCORING.md).
        declared = p.pop("capabilities", None)
        if not self._caps_seen:
            if declared is not None:
                bad = schema.check_capabilities(declared)
                if bad:
                    return fail("invalid capabilities: " + "; ".join(bad))
                self.capabilities = declared
            self._caps_seen = True
        elif declared is not None and declared != self.capabilities:
            return fail("capabilities changed during the run")
        p["wall_ms"] = wall
        p.setdefault("latency_ms", wall)
        return p
