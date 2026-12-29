"""Core data types for RedactProof.

All documents in this prototype are synthetic. Ground-truth spans are held by
the validator only; miners receive ``TaskView`` (text, no labels).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Leak severity by label: direct identifiers >> quasi-identifiers.
SEVERITY: dict[str, float] = {
    "NHS_ID": 10.0,
    "ACCOUNT": 10.0,
    "ID_NUMBER": 9.0,
    "NAME": 8.0,
    "ADDRESS": 8.0,
    "PHONE": 8.0,
    "DOB": 7.0,
    "EMAIL": 7.0,
    "QUASI_IDENTIFIER": 3.0,
}

REPLACEMENT = {
    "NHS_ID": "[NHS_ID]",
    "ACCOUNT": "[ACCOUNT]",
    "ID_NUMBER": "[ID_NUMBER]",
    "NAME": "[NAME]",
    "ADDRESS": "[ADDRESS]",
    "PHONE": "[PHONE]",
    "DOB": "[DOB]",
    "EMAIL": "[EMAIL]",
    "QUASI_IDENTIFIER": "[QUASI_IDENTIFIER]",
}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    label: str
    canary: bool = False

    @property
    def severity(self) -> float:
        return SEVERITY.get(self.label, 5.0)

    def text_in(self, doc: str) -> str:
        return doc[self.start : self.end]

    def overlaps(self, other: "Span") -> int:
        return max(0, min(self.end, other.end) - max(self.start, other.start))


@dataclass(frozen=True)
class DocumentTask:
    """Validator-side task: text plus hidden ground truth."""

    task_id: str
    doc_type: str
    text: str
    ground_truth: tuple[Span, ...]
    hard_negatives: tuple[Span, ...] = ()
    variant_id: str = ""
    tier: str = ""  # difficulty league: structured|narrative|assured
    family: str = ""  # held-out generator family (validator-side only;
    # never in miner_view — miners must not learn the rotation)
    synthetic: bool = True

    def miner_view(self) -> "TaskView":
        return TaskView(task_id=self.task_id, doc_type=self.doc_type, text=self.text, tier=self.tier)

    def canary_strings(self) -> tuple[str, ...]:
        return tuple(s.text_in(self.text) for s in self.ground_truth if s.canary)


@dataclass(frozen=True)
class TaskView:
    """What a miner sees. No ground truth, no canary markers."""

    task_id: str
    doc_type: str
    text: str
    tier: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TaskView":
        return cls(task_id=d["task_id"], doc_type=d["doc_type"], text=d["text"], tier=d.get("tier", ""))


@dataclass(frozen=True)
class MinerResponse:
    miner_id: str
    task_id: str
    redacted_text: str
    spans: tuple[Span, ...] = ()

    def to_dict(self) -> dict:
        return {
            "miner_id": self.miner_id,
            "task_id": self.task_id,
            "redacted_text": self.redacted_text,
            "spans": [asdict(s) for s in self.spans],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "MinerResponse":
        return cls(
            miner_id=d["miner_id"],
            task_id=d["task_id"],
            redacted_text=d["redacted_text"],
            spans=tuple(
                Span(int(s["start"]), int(s["end"]), str(s["label"]))
                for s in d.get("spans", [])
            ),
        )


@dataclass
class ScoreBreakdown:
    miner_id: str
    score: float
    weighted_recall: float = 0.0
    char_precision: float = 0.0
    weighted_f1: float = 0.0
    utility_loss: float = 0.0
    format_penalty: float = 0.0
    leaked: tuple[str, ...] = ()  # labels of substantially leaked GT spans
    canary_leaked: bool = False
    flags: tuple[str, ...] = ()
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def apply_redactions(text: str, spans: tuple[Span, ...] | list[Span]) -> str:
    """Replace spans with typed tokens, preserving all other text exactly."""
    ordered = sorted(spans, key=lambda s: s.start)
    out: list[str] = []
    pos = 0
    for s in ordered:
        if s.start < pos:  # overlapping span: skip the overlapped part
            continue
        out.append(text[pos : s.start])
        out.append(REPLACEMENT.get(s.label, "[REDACTED]"))
        pos = s.end
    out.append(text[pos:])
    return "".join(out)
