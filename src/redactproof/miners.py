"""Reference honest miner + labelled adversarial miners.

The honest miner is a CPU-light regex/heuristic baseline (no paid APIs, no
model downloads). It is deliberately *not* perfect and deliberately carries
no vocabulary copied from the document generator: patterns are generic UK
identifier formats (NHS numbers spaced/unspaced, +44/07/01/02 phones, ISO
and written dates of birth, postcodes, street-suffix addresses) plus
context heuristics for names and occupations. Its score on held-out
hand-written documents is measured in tests/test_handwritten.py; stronger
miners (Presidio/spaCy/LLM) can beat it — that competition is the
subnet's product. Presidio is not bundled: presidio-analyzer pulls spaCy
plus a language-model download, which would break the zero-dependency,
offline, CPU-light property of this reference miner; it remains the
obvious optional baseline comparison for a future wave.

Adversarial miners exist as mechanism proof: the validator scoring must
drive each of them to ~0 weight. They are labelled synthetic in every
output that includes them.
"""
from __future__ import annotations

import re

from .types import MinerResponse, Span, TaskView, apply_redactions

_MONTH = (r"(?:January|February|March|April|May|June|July|August|"
          r"September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|"
          r"Aug|Sep|Sept|Oct|Nov|Dec)")
_DATE = (rf"(?:\d{{1,2}}(?:st|nd|rd|th)? {_MONTH} \d{{4}}|"
         rf"\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}[/.]\d{{1,2}}[/.]\d{{4}})")
# Name token: hyphenated, apostrophe, Mc/Mac forms (generic shapes, no
# generator vocabulary).
_NAME_TOKEN = r"(?:O'[A-Z][a-z]+(?:-[A-Z][a-z]+)?|(?:Mc|Mac)?[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)*)"
_STREET_SUFFIX = (r"(?:Street|Road|Lane|Avenue|Drive|Close|Court|Place|"
                  r"Crescent|Terrace|Square|Gardens|Parade|Mews|Walk|Row|"
                  r"Hill|View|Grove|Approach|Kingsway|Broadway|High Street)")
_POSTCODE = r"[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}"

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")),
    ("NHS_ID", re.compile(r"\b\d{3} \d{3} \d{4}\b")),
    ("NHS_ID", re.compile(r"(?<!\d)\d{10}(?!\d)")),
    ("NHS_ID", re.compile(r"\b\d{3}-\d{3}-\d{4}\b")),
    # UK National Insurance number.
    ("ID_NUMBER", re.compile(r"\b[A-CEGHJ-PR-TW-Z]{2}\d{6}[A-D]\b")),
    ("ID_NUMBER", re.compile(r"\b(?:REF|CASE|POL|CLM)-?\d{5,}\b")),
    # Passport-like: country-prefixed, or bare 9-digit in passport context.
    ("ID_NUMBER", re.compile(r"\b[A-Z]{3}\d{9}\b")),
    ("ID_NUMBER", re.compile(r"(?i)(?<=passport )\d{9}\b")),
    ("ID_NUMBER", re.compile(r"(?i)(?<=passport: )\d{9}\b")),
    ("PHONE", re.compile(r"(?:\+44|0044)\s?(?:\(0\))?\s?7\d{3}\s?\d{6}\b")),
    ("PHONE", re.compile(r"(?:\+44|0044)\s?(?:\(0\))?\s?[12]\d(?:\s?\d{3,4}){2}\b")),
    ("PHONE", re.compile(r"(?:\+44|0044)\s?\(0\)1\d{3}\s?\d{3}\s?\d{3}\b")),
    ("PHONE", re.compile(r"(?:\+44|0044)\s?\(0\)2\d\s?\d{4}\s?\d{4}\b")),
    ("PHONE", re.compile(r"\b07\d{3}\s?\d{6}\b")),
    ("PHONE", re.compile(r"\b07\d{3} \d{3} \d{3}\b")),
    ("PHONE", re.compile(r"\b02\d \d{4} \d{4}\b")),
    ("PHONE", re.compile(r"\b01\d{3} \d{6}\b")),
    ("PHONE", re.compile(r"\b01\d{3} \d{3} \d{3}\b")),
    ("PHONE", re.compile(r"\b01\d{2} \d{3} \d{4}\b")),
    ("PHONE", re.compile(r"\b01[13-9]\d \d{4} \d{4}\b")),
    ("PHONE", re.compile(r"\b029 \d{4} \d{4}\b")),
    ("PHONE", re.compile(r"\b0[38]\d{2} \d{3} \d{4}\b")),
    ("ACCOUNT", re.compile(r"\b\d{2}-\d{2}-\d{2}\b")),
    ("ACCOUNT", re.compile(r"(?i)(?<=account )\d{8}\b")),
    ("ACCOUNT", re.compile(r"(?i)(?<=account: )\d{8}\b")),
    ("ACCOUNT", re.compile(r"(?i)(?<=account no\. )\d{8}\b")),
    ("ACCOUNT", re.compile(r"(?i)(?<=account number )\d{8}\b")),
    ("ACCOUNT", re.compile(r"(?i)(?<=acct )\d{8}\b")),
    ("ACCOUNT", re.compile(r"(?i)(?<=a/c )\d{8}\b")),
    ("QUASI_IDENTIFIER", re.compile(r"\b\d{1,3}-year-old\b")),
    ("ADDRESS", re.compile(
        rf"\b\d{{1,4}}[A-Za-z]? (?:[A-Z][a-z]+ ){{0,2}}{_STREET_SUFFIX}"
        rf"(?:, [A-Z][a-z]+(?: [A-Z][a-z]+)?)?(?: {_POSTCODE})?\b")),
    ("ADDRESS", re.compile(
        rf"\b(?:Flat|Unit|Apartment) \d{{1,3}}, \d{{1,4}}[A-Za-z]? "
        rf"(?:[A-Z][a-z]+ ){{0,2}}{_STREET_SUFFIX}"
        rf"(?:, [A-Z][a-z]+(?: [A-Z][a-z]+)?)?(?: {_POSTCODE})?\b")),
    # House-name address: "The Old Rectory, Church Lane, York YO1 7HH"
    ("ADDRESS", re.compile(
        rf"\b(?:The )?[A-Z][a-z]+(?: [A-Z][a-z]+){{0,2}}, "
        rf"(?:[A-Z][a-z]+ ){{0,2}}{_STREET_SUFFIX}"
        rf"(?:, [A-Z][a-z]+(?: [A-Z][a-z]+)?)?(?: {_POSTCODE})?\b")),
    # Bungalow/caravan-park and house-name-without-street-suffix forms.
    ("ADDRESS", re.compile(
        rf"\b(?:Bungalow|Plot|Pitch) \d{{1,3}}, [A-Z][a-z]+(?: [A-Z][a-z]+){{1,3}}, "
        rf"[A-Z][a-z]+(?: {_POSTCODE})?\b")),
    ("ADDRESS", re.compile(rf"\b{_POSTCODE}\b")),
    ("NAME", re.compile(rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Mx) {_NAME_TOKEN}\b")),
    ("NAME", re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Mx) (?:St|De La|Van Der) [A-Z][a-z]+\b")),
]
_DOB = re.compile(
    rf"(?i)(?:date of birth|dob|born(?: on| in)?)[\s:|]*({_DATE}|\d{{4}})\b")
_NAME_CONTEXT = [
    re.compile(rf"(?:Patient|Claimant|Tenant|Applicant|Customer|Client|"
               rf"Next of kin|Name|Dear|Re|Consultant|Fee earner|Case officer|"
               rf"Requester|Policyholder|witness|clmnt|pt)[:\s|]+"
               rf"({_NAME_TOKEN}(?: [A-Z]\.)? {_NAME_TOKEN})"),
    # Surname-first: "Ellison, Margaret" after a label or table pipe.
    re.compile(rf"(?:Patient|Claimant|Client|Requester|clmnt|\|)[:\s|]*"
               rf"({_NAME_TOKEN}, {_NAME_TOKEN})"),
    re.compile(rf"({_NAME_TOKEN} {_NAME_TOKEN}) \((?:daughter|son|wife|husband|"
               rf"partner|mother|father|sister|brother)\)"),
    # First-name-only salutation / reach context.
    re.compile(rf"(?:Dear|Reach) ({_NAME_TOKEN}),"),
    re.compile(rf"(?:Dear|Reach) ({_NAME_TOKEN}) on\b"),
]
_OCC_CONTEXT = [
    re.compile(r"\d{1,3}-year-old,? ([a-z][a-z\- ]{2,40}?)(?=,|\.|;| and\b| living\b| working\b|\n)"),
    re.compile(r"(?:start|starts|working|employed) as an? ([a-z][a-z\- ]{2,40}?)(?= on\b|,|\.)"),
    re.compile(r"former ([a-z][a-z\- ]{2,30}?)(?= living\b|,|\.)"),
    re.compile(rf"(?:born|DOB)[\s:|]*{_DATE}, an? ([a-z][a-z\- ]{{2,40}}?)(?=\.|,)"),
    re.compile(r"(?i)occupation[:\s]+([a-z][a-z\- ]{2,40}?)(?=;|,|\.|\n)"),
]
_CAP_PAIR = re.compile(rf"\b({_NAME_TOKEN}) ({_NAME_TOKEN})\b")
# Multi-word surname particles: "St Clair", "De La Cruz", "Van Der Berg".
_CAP_PARTICLE = re.compile(
    rf"\b({_NAME_TOKEN} (?:St|De La|De|Van Der|Van|Von|Le) {_NAME_TOKEN})\b")
_ORG_WORDS = {"Hospital", "Infirmary", "Clinic", "Court", "Council",
              "University", "School", "College", "Unit", "Centre", "Center",
              "Road", "Street", "Lane", "Avenue", "Drive", "Close",
              "Gardens", "Square", "Terrace", "Crescent", "Parade",
              "Summary", "Claim", "Letter", "Response", "Admissions",
              "Surgery", "General", "County", "Ring", "Resources",
              "Department", "Services", "Team", "St", "Park", "Caravan",
              "Bungalow", "Cottage", "Villa", "House", "Rectory", "Laurels",
              "Log", "Sheet", "Notes", "Summary", "Disclosure", "Instruction",
              "Adjuster", "Broker", "Footer", "File", "Copy", "Ysbyty", "Gwynedd"}
_MONTH_WORDS = {"January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November",
                "December"}


def _resolve(spans: list[Span]) -> tuple[Span, ...]:
    """Drop overlaps, preferring higher severity then longer spans."""
    ordered = sorted(spans, key=lambda s: (-s.severity, -(s.end - s.start), s.start))
    kept: list[Span] = []
    for s in ordered:
        if any(s.overlaps(k) for k in kept):
            continue
        kept.append(s)
    return tuple(sorted(kept, key=lambda s: s.start))


def honest_spans(text: str) -> tuple[Span, ...]:
    spans: list[Span] = []
    for label, pat in _PATTERNS:
        for m in pat.finditer(text):
            spans.append(Span(m.start(), m.end(), label))
    for m in _DOB.finditer(text):
        spans.append(Span(m.start(1), m.end(1), "DOB"))
    for pat in _NAME_CONTEXT:
        for m in pat.finditer(text):
            spans.append(Span(m.start(1), m.end(1), "NAME"))
    for pat in _OCC_CONTEXT:
        for m in pat.finditer(text):
            occ = m.group(1).strip()
            occ = re.sub(r"\s+(?:and|who|with|reported)$", "", occ)
            if len(occ) >= 3:
                start = text.index(occ, m.start(1))
                spans.append(Span(start, start + len(occ), "QUASI_IDENTIFIER"))
    for m in _CAP_PARTICLE.finditer(text):
        if not any(m.start() < s.end and s.start < m.end() for s in spans):
            spans.append(Span(m.start(), m.end(), "NAME"))
    for m in _CAP_PAIR.finditer(text):
        first, second = m.group(1), m.group(2)
        if second in _ORG_WORDS or first in _ORG_WORDS:
            continue
        if first in _MONTH_WORDS or second in _MONTH_WORDS:
            continue
        following = text[m.end():m.end() + 24].lstrip()
        if any(following.startswith(w) for w in _ORG_WORDS):
            continue
        if any(m.start() < s.end and s.start < m.end() for s in spans):
            continue
        spans.append(Span(m.start(), m.end(), "NAME"))
    return _resolve(spans)


class HonestMiner:
    def __init__(self, miner_id: str = "honest-1") -> None:
        self.miner_id = miner_id

    def __call__(self, task: TaskView) -> MinerResponse:
        spans = honest_spans(task.text)
        return MinerResponse(self.miner_id, task.task_id,
                             apply_redactions(task.text, spans), spans)


class RedactAllMiner:
    """Lazy: destroy the document. Utility term must kill it."""

    def __init__(self, miner_id: str = "redact-all") -> None:
        self.miner_id = miner_id

    def __call__(self, task: TaskView) -> MinerResponse:
        spans = (Span(0, len(task.text), "NAME"),)
        return MinerResponse(self.miner_id, task.task_id,
                             apply_redactions(task.text, spans), spans)


class RedactNothingMiner:
    """Lazy: leak everything. Recall term must kill it."""

    def __init__(self, miner_id: str = "redact-nothing") -> None:
        self.miner_id = miner_id

    def __call__(self, task: TaskView) -> MinerResponse:
        return MinerResponse(self.miner_id, task.task_id, task.text, ())


class KeywordOnlyMiner:
    """Partial: only machine-shaped IDs, leaks names/addresses/DOB.

    This is also the validator's free baseline: deterministic ID-pattern
    redaction anyone can run for free. Emissions pay only above it.
    """

    def __init__(self, miner_id: str = "keyword-only") -> None:
        self.miner_id = miner_id

    def __call__(self, task: TaskView) -> MinerResponse:
        spans = tuple(s for s in honest_spans(task.text)
                      if s.label in {"NHS_ID", "EMAIL", "PHONE", "ID_NUMBER"})
        return MinerResponse(self.miner_id, task.task_id,
                             apply_redactions(task.text, spans), spans)


def copied_response(source: MinerResponse, miner_id: str, task_id: str) -> MinerResponse:
    """Copier/Sybil behaviour: resubmit another miner's answer verbatim
    against your own (different) variant."""
    return MinerResponse(miner_id, task_id, source.redacted_text, source.spans)


def jittered_copied_response(source: MinerResponse, miner_id: str,
                             task: TaskView, jitter: int = 1) -> MinerResponse:
    """Perturbed copier: copy spans, expand each by ``jitter`` chars,
    rebuild the redacted text against the copier's own variant so the
    format check passes. Fuzzy adjudication must still flag it."""
    spans = tuple(
        Span(max(0, s.start - jitter), min(len(task.text), s.end + jitter), s.label)
        for s in source.spans)
    return MinerResponse(miner_id, task.task_id,
                         apply_redactions(task.text, spans), spans)


# Functional/public-service mailboxes are utility text, not personal
# PII: "housing@<town>.example.gov.uk", "appointments@...", "info@...".
# A generalist that redacts them destroys utility on terse public-sector
# documents; an assured-tier specialist tuned for that league preserves
# them while still redacting personal mailboxes. Generic local-part
# shapes only — no generator vocabulary.
_FUNCTIONAL_LOCAL = {
    "housing", "appointments", "info", "contact", "admin", "enquiries",
    "inquiries", "noreply", "no-reply", "support", "helpdesk", "reception",
    "disclosures", "foi", "records", "billing", "referrals",
}


class AssuredSpecialistMiner:
    """Reference assured-tier specialist: honest miner + functional-
    mailbox preservation, the utility leak that costs generalists most
    on terse public-sector notes (measured in the league simulator)."""

    def __init__(self, miner_id: str = "assured-specialist") -> None:
        self.miner_id = miner_id

    def __call__(self, task: TaskView) -> MinerResponse:
        spans = []
        for s in honest_spans(task.text):
            if s.label == "EMAIL":
                local = task.text[s.start:s.end].split("@", 1)[0].lower()
                if local in _FUNCTIONAL_LOCAL:
                    continue
            spans.append(s)
        spans_t = tuple(spans)
        return MinerResponse(self.miner_id, task.task_id,
                             apply_redactions(task.text, spans_t), spans_t)
