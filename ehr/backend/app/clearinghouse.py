"""Where 837 files go. One small interface so a real clearinghouse can replace the stub.

CLEARINGHOUSE=stub (default): writes the file to OUTBOX_DIR and answers "accepted", nothing leaves
the machine. A real client (e.g. Waystar) needs a signed contract and BAA, enrolment with each payer,
API credentials and the vendor's API spec; it then also has to read 999 / 277CA acknowledgements.
"""
import os
import pathlib
from dataclasses import dataclass


@dataclass
class Result:
    status: str          # submitted | accepted | rejected
    reference: str
    detail: str = ""


class StubClearinghouse:
    def __init__(self, outbox=None):
        self.outbox = pathlib.Path(outbox or os.environ.get("OUTBOX_DIR", "outbox"))

    def submit(self, claim_id: str, edi: str) -> Result:
        self.outbox.mkdir(parents=True, exist_ok=True)
        path = self.outbox / f"{claim_id}.837"
        path.write_text(edi)
        return Result("accepted", f"STUB-{claim_id[:8]}", f"stub: written to {path}, not sent anywhere")


class WaystarClient:
    def submit(self, claim_id: str, edi: str) -> Result:
        raise NotImplementedError("Waystar needs a contract, BAA, payer enrolment and API credentials first")


def get():
    return {"stub": StubClearinghouse, "waystar": WaystarClient}[os.environ.get("CLEARINGHOUSE", "stub")]()
