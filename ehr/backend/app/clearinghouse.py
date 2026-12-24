"""Where 837 files go. One small interface so a real clearinghouse can replace the stub.

CLEARINGHOUSE=stub (default): writes the file to OUTBOX_DIR and answers "accepted", nothing leaves
the machine; eligibility (270/271), prior auth and remittance (835) answer from simple
made-up rules. A real client (e.g. Waystar) needs a signed contract and BAA, enrolment with each payer,
API credentials and the vendor's API spec; it then also has to read 999 / 277CA acknowledgements.
"""
import datetime as dt
import os
import pathlib
from dataclasses import dataclass, field

from .x12 import medicare


class NotSent(Exception):
    """The submission certainly did not reach the clearinghouse (e.g. connection refused, HTTP 503 before upload).
    An adapter raises it only when it KNOWS nothing was received: the worker then retries later by itself.
    Any other exception from submit() is treated as "may have been received", so a person checks before resending."""


@dataclass
class Result:
    status: str          # submitted | accepted | rejected
    reference: str
    detail: str = ""
    ack_999: str | None = None     # syntax acknowledgement of the file (A accepted, R rejected)
    ack_277ca: str | None = None   # claim-level acknowledgement from the payer side


@dataclass
class Eligibility:            # what a 271 response boils down to for the front desk
    active: bool
    plan_name: str = ""
    copay: float | None = None
    deductible_remaining: float | None = None
    detail: str = ""


@dataclass
class Remittance:             # one claim's line in an 835: paid, or denied with a CARC reason code
    status: str               # paid | denied
    paid_amount: float = 0.0
    patient_responsibility: float = 0.0
    adjustment: float = 0.0
    denial_code: str | None = None
    payer_claim_number: str | None = None   # CLP07: how the payer knows this claim (a correction must name it)
    detail: str = ""
    forwarded_to: str | None = None   # the payer passed the claim on to this insurer itself (CLP02 = 19, remark MA18 or N89): sending it again would be a duplicate


class StubClearinghouse:
    def __init__(self, outbox=None):
        self.outbox = pathlib.Path(outbox or os.environ.get("OUTBOX_DIR", "outbox"))

    def submit(self, claim_id: str, edi: str) -> Result:
        self.outbox.mkdir(parents=True, exist_ok=True)
        path = self.outbox / f"{claim_id}.837"
        path.write_text(edi)
        ref = f"STUB-{claim_id[:8]}"
        nm1 = next((seg.split("*") for seg in edi.split("~") if seg.startswith("NM1*IL*")), [])
        member = nm1[9] if len(nm1) > 9 else ""
        if not member.strip():   # what a real 277CA does with a claim that names no subscriber ID
            return Result("rejected", ref, "stub 277CA: A7:164 entity's contract/member number missing",
                          ack_999="A (stub)", ack_277ca="A7:164 rejected (stub)")
        return Result("accepted", ref, f"stub: written to {path}, not sent anywhere",
                      ack_999="A (stub)", ack_277ca="A1:20 accepted for processing (stub)")

    def eligibility(self, patient_id: str, edi270: str, member_id: str | None) -> Eligibility:
        """Pretend payer: coverage is active unless the member ID is missing or starts with X."""
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / f"elig-{patient_id}.270").write_text(edi270)
        if not member_id or member_id.upper().startswith("X"):
            return Eligibility(False, detail="stub 271: no active coverage found for this member ID")
        return Eligibility(True, "DEMO PPO (stub)", 40.0, 250.0, "stub 271: not a real payer response")

    def prior_auth(self, cpt_code: str, drug: str | None) -> tuple[str, str | None]:
        """Pretend payer portal: approves everything except 'step therapy' brand drugs tried first."""
        if drug and drug.lower() in {"eylea hd", "vabysmo"}:
            return "denied", None   # many plans want bevacizumab (Avastin) tried first
        return "approved", f"PA-STUB-{cpt_code}-{dt.date.today():%m%d}"

    def remit(self, claim: dict) -> Remittance:
        """Pretend 835: injections (67028) without an approved prior auth are denied CO-197
        (precertification absent); everything else pays 80% of charges minus the copay. Medicare forwards to the second
        insurer (`second`), as it does in real life. A second insurer (`share` = what the first one left) pays 80% of that; a member ID with X is not covered."""
        codes = {c["code"] for c in claim["cpt_codes"]}
        number = f"STUB-PCN-{str(claim['claim_id'])[:8].upper()}"
        if "share" in claim:
            if (claim["member_id"] or "").upper().startswith("X"):
                return Remittance("denied", denial_code="CO-27", payer_claim_number=number, detail="stub 835: no coverage on that day")
            paid = round(float(claim["share"]) * 0.8, 2)
            return Remittance("paid", paid, round(float(claim["share"]) - paid, 2), payer_claim_number=number, detail="stub 835: not a real payment")
        if claim["frequency_code"] == "8":   # everything it paid is taken back, and the patient owes nothing for the visit
            return Remittance("paid", payer_claim_number=number, detail="stub 835: claim taken back, the earlier payment is reversed")
        if "67028" in codes and "67028" not in claim["authorized_cpts"]:
            return Remittance("denied", denial_code="CO-197", payer_claim_number=number,
                              detail="stub 835: precertification/authorization absent for 67028")
        total = float(claim["total_charges"])
        pr = min(float(claim.get("copay") or 0), total)
        paid = round(total * 0.8 - pr, 2) if total * 0.8 > pr else 0.0
        return Remittance("paid", paid, pr, round(total - paid - pr, 2), payer_claim_number=number,
                          detail="stub 835: not a real payment", forwarded_to=claim["second"]["payer"] if claim.get("second") and medicare(claim["member_id"]) else None)


class WaystarClient:
    def submit(self, claim_id: str, edi: str) -> Result:
        raise NotImplementedError("Waystar needs a contract, BAA, payer enrolment and API credentials first")

    eligibility = prior_auth = remit = submit


ADAPTERS = {"stub": StubClearinghouse, "waystar": WaystarClient}


def name():
    n = os.environ.get("CLEARINGHOUSE", "stub")
    if n not in ADAPTERS:
        raise ValueError(f"CLEARINGHOUSE={n!r}: use one of {sorted(ADAPTERS)}")
    return n


def environment():
    """'test' for the stub: its claims are files in an outbox, never a submission to a payer."""
    return "test" if name() == "stub" else "production"


def get():
    from . import config
    if name() == "stub" and config.mode() == "production":   # second lock behind config.problems
        raise RuntimeError("the stub clearinghouse is refused in production")
    return ADAPTERS[name()]()
