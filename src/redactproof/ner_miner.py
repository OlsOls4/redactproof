"""Optional stronger honest miner: regex baseline + small open NER model.

Uses spaCy ``en_core_web_sm`` (MIT licence, ~13 MB wheel, CPU-only) when
it is installed; otherwise falls back to exactly the zero-dependency
regex miner in :mod:`redactproof.miners`. The core package therefore
stays zero-dependency and offline-capable: install the optional extra
plus the model wheel to enable this miner::

    pip install 'redactproof[ner]'
    pip install https://github.com/explosion/spacy-models/releases/\
download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl

(The model is not published on PyPI, hence the direct wheel URL; the
``spacy download`` route fetches the same wheel.)

What is generic vs tuned, stated plainly:

- Generic (documented formats, no corpus vocabulary): the regex
  baseline, court/administrative case-reference shapes
  (``40593/04``, ``ABC-12345``, labelled ``Case no. ...``), unicode
  title+name shapes, and name propagation (once a person is found,
  other mentions of the same full name / title+surname in the same
  document are also redacted — standard coreference-by-string-match).
- Model: spaCy PERSON entities only. ORG/GPE/DATE entities are
  deliberately *not* redacted: in regulated documents organisations,
  places and event dates are usually utility text that must survive
  (hard negatives), and redacting them destroyed precision on the
  generator/hand-written corpora. That choice caps the external TAB
  DIRECT+QUASI score (TAB counts dates/orgs as quasi-identifiers);
  it is the right trade for the buyer task and is reported, not hidden.
- Tuned: PERSON false-positive filters (organisation suffix words,
  month names, all-caps headings) were tuned on the generator +
  hand-written corpora and checked against TAB; no TAB text or names
  are baked in.
"""
from __future__ import annotations

import re

from .miners import _MONTH_WORDS, _ORG_WORDS, honest_spans
from .types import MinerResponse, Span, TaskView, apply_redactions

# --- generic code / case-reference patterns ---------------------------------
# Court and administrative application references, e.g. ECHR "40593/04",
# tribunal/claim numbers "123456/26". The 3-6 digit head excludes UK
# dates (14/09/2016) and fractions.
_CODE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("ID_NUMBER", re.compile(r"\b\d{3,6}/\d{2}\b")),
    # Letter-prefixed references beyond the baseline's REF/CASE/POL/CLM.
    ("ID_NUMBER", re.compile(r"\b[A-Z]{2,5}-\d{4,}\b")),
    # Labelled references: "Case no. AB123456", "Application number: 40593/04",
    # "File ref X-9921". Capture only the reference token itself.
    ("ID_NUMBER", re.compile(
        r"(?i)\b(?:case|application|claim|policy|reference|ref|file|matter|"
        r"membership|client|customer|record)\s*(?:no\.?|number|ref\.?|id)?"
        r"\s*[:#]\s*([A-Z0-9][A-Z0-9/-]{3,})\b")),
    ("ID_NUMBER", re.compile(
        r"(?i)\b(?:case|application|claim|policy|reference|file|matter)\s+"
        r"(?:no\.?|number)\s+([A-Z0-9][A-Z0-9/-]{3,})\b")),
]

# Unicode-aware title + name (the baseline is ASCII-only, so names such as
# "Ms Sabriye Akıncıbaşı" or "Mr İbrahim Güler" leaked). Generic shape:
# title, optional initial, 1-3 capitalised tokens.
_U_TOKEN = r"[A-ZÀ-ÖØ-ÞĀ-ſ][\w'’-]*"
_TITLE_NAME = re.compile(
    rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Mx)\.?\s+"
    rf"(?:[A-ZÀ-ÖØ-Þ]\.\s*)?{_U_TOKEN}(?:\s+{_U_TOKEN}){{0,2}}")

_NLP = None
_NLP_TRIED = False


def load_nlp():
    """Load spaCy model once, or return None if unavailable (fallback)."""
    global _NLP, _NLP_TRIED
    if _NLP_TRIED:
        return _NLP
    _NLP_TRIED = True
    try:
        import spacy

        _NLP = spacy.load(
            "en_core_web_sm",
            disable=["parser", "senter", "lemmatizer", "attribute_ruler"],
        )
    except Exception:
        _NLP = None
    return _NLP


def ner_available() -> bool:
    return load_nlp() is not None


# Document field labels a PERSON entity must never swallow ("Harriet
# Matter" in a tabular layout, "Tel", "Email" as one-token entities).
_LABEL_WORDS = {"Matter", "Tel", "Email", "Phone", "Address", "Name",
                "Patient", "Claimant", "Reference", "Date", "Birth",
                "Policy", "Account", "Sort", "Code", "Number", "Contact",
                "Dear", "Reach", "Requester", "Payout", "Summary",
                "Disclosure", "Instruction", "Footer", "File", "Copy"}
_TITLES = {"Mr", "Mrs", "Ms", "Miss", "Dr", "Mx"}


def _person_ok(text: str) -> bool:
    """Precision filters for spaCy PERSON entities.

    Single-token entities are rejected unless they carry a title:
    capitalised single tokens in regulated documents are usually drugs,
    places or field labels ("Apixaban", "Norwich", "Tel"), and genuine
    first-name-only mentions are already caught by the baseline's
    context patterns.
    """
    if len(text) < 3 or any(ch.isdigit() for ch in text):
        return False
    if text.isupper():  # headings / acronyms
        return False
    tokens = re.findall(r"[^\W\d_]+", text, flags=re.UNICODE)
    if not tokens:
        return False
    if any(t in _ORG_WORDS or t in _MONTH_WORDS or t in _LABEL_WORDS
           for t in tokens):
        return False
    if len(tokens) == 1 and tokens[0] not in _TITLES:
        return False
    # A person mention starts capitalised (title or name token).
    if not tokens[0][0].isupper():
        return False
    return True


def _merge(base: list[Span], extra: list[Span], text: str) -> tuple[Span, ...]:
    """Baseline spans are never displaced by an extra span.

    An extra NAME span may *expand* baseline NAME spans it fully
    contains (title/full-name completion), provided it carries no
    field-label token; any other overlap is dropped. This keeps the
    generator/hand-written scores regression-free by construction:
    extra spans can only add coverage or complete a name.
    """
    kept: list[Span] = list(base)
    for s in sorted(extra, key=lambda x: -(x.end - x.start)):
        overlapped = [k for k in kept if s.overlaps(k)]
        if not overlapped:
            kept.append(s)
            continue
        tokens = re.findall(r"[^\W\d_]+", text[s.start:s.end],
                            flags=re.UNICODE)
        if (s.label == "NAME"
                and all(k.label == "NAME" and s.start <= k.start
                        and k.end <= s.end for k in overlapped)
                and len(tokens) <= 4
                and not any(t in _LABEL_WORDS for t in tokens)):
            kept = [k for k in kept if k not in overlapped]
            kept.append(s)
    return tuple(sorted(kept, key=lambda x: x.start))


def _propagate_names(text: str, spans: list[Span]) -> list[Span]:
    """Redact other mentions of persons already found in this document.

    Exact full-name repeats, plus title+surname repeats. Generic
    string-match coreference; no external knowledge.
    """
    extra: list[Span] = []
    names = {text[s.start:s.end] for s in spans if s.label == "NAME"}
    surnames: set[str] = set()
    for name in names:
        clean = re.sub(r"^(?:Mr|Mrs|Ms|Miss|Dr|Mx)\.?\s+", "", name)
        parts = clean.split()
        if len(parts) >= 2 and len(parts[-1]) >= 4:
            surnames.add(parts[-1])
        if len(clean) >= 5:
            for m in re.finditer(re.escape(clean), text):
                extra.append(Span(m.start(), m.end(), "NAME"))
    for surname in surnames:
        pat = re.compile(
            rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Mx)\.?\s+"
            rf"(?:[A-ZÀ-ÖØ-Þ]\.\s*)?{re.escape(surname)}\b")
        for m in pat.finditer(text):
            extra.append(Span(m.start(), m.end(), "NAME"))
    return extra


def ner_spans(text: str, nlp=None) -> tuple[Span, ...]:
    """Regex baseline + generic code patterns + spaCy PERSON + propagation.

    With no model available this is baseline + code/title patterns only
    (still strictly stronger than the baseline on case references).
    """
    base: list[Span] = list(honest_spans(text))
    extra: list[Span] = []
    for label, pat in _CODE_PATTERNS:
        for m in pat.finditer(text):
            if m.lastindex:  # labelled pattern: capture group is the ref
                extra.append(Span(m.start(1), m.end(1), label))
            else:
                token = m.group(0)
                head = token.split("/")[0]
                # Fiscal-year shapes ("2025/26") are utility text, not
                # case references.
                if "/" in token and head.isdigit() and 1900 <= int(head) <= 2099:
                    continue
                extra.append(Span(m.start(), m.end(), label))
    for m in _TITLE_NAME.finditer(text):
        if _person_ok(m.group(0)):
            extra.append(Span(m.start(), m.end(), "NAME"))
    model = load_nlp() if nlp is None else (nlp or None)
    if model is not None:
        for ent in model(text).ents:
            if ent.label_ == "PERSON" and _person_ok(ent.text):
                extra.append(Span(ent.start_char, ent.end_char, "NAME"))
    extra.extend(_propagate_names(text, base + extra))
    return _merge(base, extra, text)


class NerMiner:
    """Second honest miner. Falls back gracefully without the model."""

    def __init__(self, miner_id: str = "ner-1", nlp=None) -> None:
        self.miner_id = miner_id
        self._nlp = nlp  # None -> lazy load / fallback in ner_spans

    def __call__(self, task: TaskView) -> MinerResponse:
        spans = ner_spans(task.text, nlp=self._nlp)
        return MinerResponse(self.miner_id, task.task_id,
                             apply_redactions(task.text, spans), spans)
