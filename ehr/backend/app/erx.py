"""Electronic prescribing: one small interface, NOT LIVE.

Sending a prescription to a pharmacy needs a certified network connection (Surescripts, usually through a
certified eRx vendor), the prescriber's identity proofing and, for controlled drugs, EPCS two-factor signing.
None of that exists here, so the default client refuses, and the medication stays erx_status 'not-sent' with a
task for staff. A real client goes behind send(); nothing ever reports 'sent' without the network's answer.
"""
import os


class NotConfigured(Exception):
    pass


class NoErx:
    def send(self, med: dict, prescriber: dict, pharmacy: str | None) -> str:
        raise NotConfigured("eRx is not configured (needs a certified eRx vendor contract); print or call it in")


class FakeNetwork:
    """Test harness only: answers like a network would, so the 'sent'/'failed' paths can be tested."""
    def __init__(self, fail=False):
        self.fail, self.sent = fail, []

    def send(self, med, prescriber, pharmacy):
        if self.fail:
            raise RuntimeError("test network: pharmacy rejected the message")
        self.sent.append(med["name"])
        return "TEST-RX-" + str(len(self.sent))


def get():
    return {"none": NoErx}[os.environ.get("ERX", "none")]()
