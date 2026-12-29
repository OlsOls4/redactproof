"""RedactProof — auditable PII redaction subnet (offline prototype).

Validator generates synthetic regulated documents with planted ground
truth; miners compete to redact them; scoring is leak-priced and
deterministic. All documents are synthetic; adversarial miners in the
simulator are labelled as such.
"""
from .generator import generate_task
from .miners import HonestMiner
from .scoring import adjudicate_round, score_response
from .types import DocumentTask, MinerResponse, Span, TaskView

__all__ = ["generate_task", "HonestMiner", "adjudicate_round",
           "score_response", "DocumentTask", "MinerResponse", "Span", "TaskView"]
__version__ = "0.1.0"
