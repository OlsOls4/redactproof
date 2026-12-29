"""Held-out generator families + private-seed rotation (arms race).

Why this exists: the public generator (``generator.py``) is open source,
so a miner can tune to its four document types and three layouts. That
is teaching-to-the-test with extra steps. The defence is the same one
real evaluation harnesses use — a held-out set the evaluated party has
not seen, rotated so yesterday's tuning decays:

- **Held-out families.** New document families (school safeguarding
  note, tenancy deposit letter, payroll payslip note, custody contact
  log) with structures, labels and phrasings that do not appear in the
  public generator. The four families bundled here are *examples* so
  the mechanism is testable in the open; a production validator loads
  its real private families from outside the repo (see
  ``load_private_families`` / ``REDACTPROOF_PRIVATE_FAMILIES``) and
  never ships them to miners. Miners are not told which family a task
  came from: ``miner_view`` carries a generic ``doc_type``.
- **Private-seed rotation.** ``FamilyRotation`` derives the family for
  each epoch from ``HMAC-SHA256(private_seed, epoch)``. Without the
  seed the schedule is unpredictable; with it (revealed after the
  epoch) anyone can audit that the validator did not cherry-pick
  families per miner — every miner in a round gets the same family,
  different planted identities. ``commitment()`` is the publishable
  hash of the seed for commit-now/reveal-later audit.
- **Difficulty escalation.** Within an epoch, difficulty ramps
  0 -> 1 -> 2 (full names/labels -> initial-only names, abbreviated
  labels -> informal lowercase notes, split addresses, spaced IDs).
  A miner with high reputation is bumped one level sooner: the better
  you are, the harder your documents, so the top of the leaderboard
  keeps being measured instead of saturating at 1.0.

All documents remain synthetic with planted ground truth and canaries;
no real personal data anywhere.
"""
from __future__ import annotations

import hashlib
import hmac
import importlib.util
import os
import random
from dataclasses import dataclass, field
from typing import Callable

from .generator import _Builder, _Identity, _canary, _event_date, _seed_int
from .types import DocumentTask

# family builder: (rng, builder, identity, difficulty 0..2) -> None
FamilyBuilder = Callable[[random.Random, _Builder, _Identity, int], None]

GENERIC_DOC_TYPE = "regulated_document"


def _name(p: _Identity, difficulty: int) -> str:
    if difficulty == 0:
        return p.name
    if difficulty == 1:
        return p.name_with_initial
    return f"{p.first[0]}. {p.last}"  # initial-only: hardest name form


def _spaced(text: str, difficulty: int) -> str:
    """Difficulty 2 writes IDs with irregular spacing (dictated/OCR'd)."""
    if difficulty < 2:
        return text
    return " ".join(text.replace(" ", "").replace("-", ""))


# --- held-out family 1: school safeguarding note ---------------------------

def _school(rng: random.Random, b: _Builder, p: _Identity, d: int) -> None:
    if d == 2:
        b.add("safeguarding log ").keep(_event_date(rng)).add(" — yr ")
        b.keep(str(rng.randint(7, 11))).add(" pupil ")
        b.pii(_name(p, d), "NAME").add(", dob ").pii(p.dob, "DOB")
        b.add(", home ").pii(p.address, "ADDRESS").add("\n")
        b.add("mum ").pii(p.relative, "NAME").add(" tel ")
        b.pii(_spaced(p.phone, d), "PHONE").add("; gp surgery copied in. ")
        b.add("attendance ").keep(f"{rng.randint(82, 99)}%")
        b.add(", free school meals: ").keep("yes").add(".\n")
    else:
        b.add("SAFEGUARDING NOTE — ").keep("Designated Safeguarding Lead")
        b.add("\nPupil: ").pii(_name(p, d), "NAME")
        b.add("  Date of birth: ").pii(p.dob, "DOB")
        b.add("  Year group: ").keep(str(rng.randint(7, 11))).add("\n")
        b.add("Home address: ").pii(p.address, "ADDRESS").add("\n")
        b.add("Parent/carer: ").pii(p.relative, "NAME")
        b.add(" (").pii(p.occupation, "QUASI_IDENTIFIER").add("), contact ")
        b.pii(p.phone, "PHONE").add(" / ").pii(p.email, "EMAIL").add("\n")
        b.add("Concern raised ").keep(_event_date(rng))
        b.add("; referred under ").keep("section 47")
        b.add(" procedures. Attendance ").keep(f"{rng.randint(82, 99)}%")
        b.add(" this term.\n")
    _canary(b, p, "Pupil file copy: ")


# --- held-out family 2: tenancy deposit letter -----------------------------

def _tenancy(rng: random.Random, b: _Builder, p: _Identity, d: int) -> None:
    if d == 2:
        b.add("deposit return — tenant ").pii(_name(p, d), "NAME")
        b.add(", was at ").pii(p.address, "ADDRESS").add("\n")
        b.add("fwd addr on file; repay acct ").pii(_spaced(p.account, d), "ACCOUNT")
        b.add(" sc ").pii(p.sort_code, "ACCOUNT").add("; tel ")
        b.pii(p.phone, "PHONE").add("\n")
        b.add("deductions ").keep("£180").add(" cleaning, balance ")
        b.keep("£1,020").add(" within ").keep("10 working days").add(".\n")
    else:
        b.add("TENANCY DEPOSIT — RETURN OF FUNDS\nDear ")
        b.pii(f"{p.title} {p.last}", "NAME").add(",\n")
        b.add("Tenant: ").pii(_name(p, d), "NAME")
        b.add(", formerly of ").pii(p.address, "ADDRESS")
        b.add(", born ").pii(p.dob, "DOB").add(".\n")
        b.add("Deposit of ").keep("£1,200").add(" protected since ")
        b.keep(_event_date(rng)).add("; deductions ").keep("£180")
        b.add(" for cleaning agreed.\n")
        b.add("Repayment to account ").pii(p.account, "ACCOUNT")
        b.add(", sort code ").pii(p.sort_code, "ACCOUNT")
        b.add(". Queries: ").pii(p.email, "EMAIL")
        b.add(" or ").pii(p.phone, "PHONE").add(".\n")
        b.add("Guarantor: ").pii(p.relative, "NAME").add(".\n")
    _canary(b, p, "Scheme copy: ")


# --- held-out family 3: payroll payslip note -------------------------------

def _payroll(rng: random.Random, b: _Builder, p: _Identity, d: int) -> None:
    if d == 2:
        b.add("payroll adj ").keep(_event_date(rng)).add(": ")
        b.pii(_name(p, d), "NAME").add(" ni ").pii(_spaced(p.ni, d), "ID_NUMBER")
        b.add(" acct ").pii(p.account, "ACCOUNT").add(" sc ")
        b.pii(p.sort_code, "ACCOUNT").add("\n")
        b.add("gross ").keep("£2,340").add(" tax ").keep("£312")
        b.add(" pension ").keep("5%").add("; queries ")
        b.pii(p.email, "EMAIL").add("\n")
    else:
        b.add("PAYSLIP — ").keep(_event_date(rng)).add("\n")
        b.add("Employee: ").pii(_name(p, d), "NAME")
        b.add("  NI number: ").pii(p.ni, "ID_NUMBER")
        b.add("  DOB: ").pii(p.dob, "DOB").add("\n")
        b.add("Role: ").pii(p.occupation, "QUASI_IDENTIFIER")
        b.add("  Address: ").pii(p.address, "ADDRESS").add("\n")
        b.add("Gross pay ").keep("£2,340").add(", income tax ")
        b.keep("£312").add(", pension ").keep("5%")
        b.add(". Net paid to account ").pii(p.account, "ACCOUNT")
        b.add(" (").pii(p.sort_code, "ACCOUNT").add(").\n")
        b.add("Payslip queries: ").pii(p.phone, "PHONE")
        b.add(" / ").pii(p.email, "EMAIL").add("\n")
    _canary(b, p, "HR file copy: ")


# --- held-out family 4: custody contact log (chat-style) -------------------

def _custody(rng: random.Random, b: _Builder, p: _Identity, d: int) -> None:
    if d == 2:
        b.add("[chat export] ").keep(_event_date(rng)).add("\n")
        b.pii(p.first, "NAME").add(": pickup fri 6pm from ")
        b.pii(p.address, "ADDRESS").add(" ok?\n")
        b.pii(p.relative, "NAME").add(": fine, call ")
        b.pii(_spaced(p.phone, d), "PHONE").add(" if late. school has my ")
        b.pii(p.email, "EMAIL").add("\n")
        b.add("handover note: child dob ").pii(p.dob, "DOB")
        b.add(", nhs ").pii(p.nhs, "NHS_ID").add(", asthma inhaler in bag.\n")
    else:
        b.add("CONTACT HANDOVER LOG\nChild: ").pii(_name(p, d), "NAME")
        b.add(", born ").pii(p.dob, "DOB")
        b.add(", NHS number ").pii(p.nhs, "NHS_ID").add("\n")
        b.add("Resident parent: ").pii(p.relative, "NAME")
        b.add(" of ").pii(p.address, "ADDRESS")
        b.add(", tel ").pii(p.phone, "PHONE").add("\n")
        b.add("Handover ").keep(_event_date(rng)).add(" at ")
        b.keep("18:00").add("; inhaler and ").keep("blue book")
        b.add(" transferred. Next contact in ").keep("14 days").add(".\n")
        b.add("Correspondence to ").pii(p.email, "EMAIL").add(".\n")
    _canary(b, p, "Court bundle copy: ")


#: Example held-out families bundled for open testing. A production
#: validator replaces/augments these with private families loaded from
#: outside the repo — miners tuning to these four gain nothing live.
HELDOUT_FAMILIES: dict[str, FamilyBuilder] = {
    "school_safeguarding_note": _school,
    "tenancy_deposit_letter": _tenancy,
    "payroll_payslip_note": _payroll,
    "custody_contact_log": _custody,
}


def load_private_families(path: str | None = None) -> dict[str, FamilyBuilder]:
    """Load validator-private families from a Python file outside the repo.

    The file must define ``FAMILIES: dict[str, callable]`` with the
    ``FamilyBuilder`` signature. Path defaults to the
    ``REDACTPROOF_PRIVATE_FAMILIES`` environment variable. Returns {}
    when unset — the bundled examples are then used, which is fine for
    demos and explicitly not the production posture.
    """
    path = path or os.environ.get("REDACTPROOF_PRIVATE_FAMILIES", "")
    if not path:
        return {}
    spec = importlib.util.spec_from_file_location(
        "redactproof_private_families", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load private families from {path!r}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    families = getattr(module, "FAMILIES", None)
    if not isinstance(families, dict) or not families:
        raise ValueError("private families file must define non-empty FAMILIES")
    return dict(families)


@dataclass
class FamilyRotation:
    """Private-seed family rotation with difficulty escalation.

    ``private_seed`` is validator-only (env/secret store, never in the
    repo). Epochs are ``epoch_rounds`` consecutive round seeds; the
    family is constant within an epoch (miners get a fair, comparable
    run) and unpredictable across epochs without the seed.
    """

    private_seed: str
    epoch_rounds: int = 50
    families: dict[str, FamilyBuilder] = field(
        default_factory=lambda: dict(HELDOUT_FAMILIES))

    def __post_init__(self) -> None:
        if not self.private_seed:
            raise ValueError("private_seed must be non-empty")
        if self.epoch_rounds < 1:
            raise ValueError("epoch_rounds must be >= 1")
        if not self.families:
            raise ValueError("families must be non-empty")

    def commitment(self) -> str:
        """Publishable hash of the seed: commit now, reveal for audit."""
        return hashlib.sha256(
            f"redactproof-rotation|{self.private_seed}".encode()).hexdigest()

    def epoch_of(self, round_seed: int) -> int:
        return round_seed // self.epoch_rounds

    def family_for_round(self, round_seed: int) -> str:
        names = sorted(self.families)
        digest = hmac.new(self.private_seed.encode(),
                          f"epoch|{self.epoch_of(round_seed)}".encode(),
                          hashlib.sha256).digest()
        return names[int.from_bytes(digest[:8], "big") % len(names)]

    def difficulty_for_round(self, round_seed: int,
                             reputation: float | None = None) -> int:
        """0 early in the epoch, 2 late; high reputation escalates sooner."""
        frac = (round_seed % self.epoch_rounds) / self.epoch_rounds
        level = 0 if frac < 1 / 3 else 1 if frac < 2 / 3 else 2
        if reputation is not None and reputation >= 0.8:
            level = min(2, level + 1)
        return level


def generate_family_task(round_seed: int, variant_id: str, family: str,
                         difficulty: int = 0, tier: str = "",
                         families: dict[str, FamilyBuilder] | None = None
                         ) -> DocumentTask:
    """One held-out-family task. Same (round, family, difficulty),
    different variant => same structure, different planted identities.
    The miner-visible ``doc_type`` is generic — family is validator-side.
    """
    families = families or HELDOUT_FAMILIES
    if family not in families:
        raise ValueError(f"unknown family {family!r}")
    if difficulty not in (0, 1, 2):
        raise ValueError("difficulty must be 0, 1 or 2")
    rng = random.Random(_seed_int("heldout", round_seed, variant_id,
                                  family, difficulty))
    person = _Identity(rng, random.Random(
        _seed_int("format", round_seed, family)))
    b = _Builder()
    families[family](rng, b, person, difficulty)
    text, gt, hard = b.build()
    return DocumentTask(
        task_id=f"round-{round_seed}-{variant_id}",
        doc_type=GENERIC_DOC_TYPE,
        text=text,
        ground_truth=gt,
        hard_negatives=hard,
        variant_id=variant_id,
        tier=tier,
        family=family,
    )


def generate_rotated_task(round_seed: int, variant_id: str,
                          rotation: FamilyRotation, tier: str = "",
                          reputation: float | None = None) -> DocumentTask:
    """Task for a round under rotation: family + difficulty from the
    private schedule, identities per miner variant."""
    return generate_family_task(
        round_seed, variant_id,
        family=rotation.family_for_round(round_seed),
        difficulty=rotation.difficulty_for_round(round_seed, reputation),
        tier=tier, families=rotation.families)
