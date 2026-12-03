"""Exercise real NER cold initialization in a fresh process; synthetic notes, no network."""

from __future__ import annotations

import subprocess
import sys


def test_real_ner_cold_start_handles_parallel_patient_notes():
    script = '''
import socket
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from core.ai.masking import mask_text

def blocked(*args, **kwargs):
    raise AssertionError("No network allowed")
socket.socket.connect = blocked
barrier = Barrier(8)
def process(i):
    if i < 8:
        barrier.wait(timeout=10)
    result = mask_text("thai 31w, SA 4D", ner=True)
    return result.ok, result.leftovers
with ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(process, range(32)))
assert all(ok for ok, _ in results), results
print("32/32 real NER cold-start masks verified")
'''
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "32/32" in result.stdout


def test_ner_failure_still_blocks_ai_and_explains_model_failure(rules):
    from test_oh_ingest import D
    from test_privacy_masking import _appt

    from core.ai.llm_client import MockClient
    from core.pipeline import plan_appointment

    calls = []

    class Spy(MockClient):
        def generate_json(self, *args, **kwargs):
            calls.append(True)
            raise AssertionError("Must not send unverifiable data")

    def unavailable(text):
        raise AttributeError("Synthetic uninitialized model")

    appointment = _appt("thai 31w, SA 4D")
    appointment.appt_date = D
    result = plan_appointment(appointment, rules, Spy(), [], ner=unavailable)
    assert not calls
    assert not result.mask.ok and "NER_UNAVAILABLE" in result.mask.leftovers
    assert result.ai_status == "ner_unavailable"
    assert "PII_LEFT" in result.decision.reasons
