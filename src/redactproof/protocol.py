"""Wire protocol shared by miner and validator processes.

Task/response are plain JSON dicts (see types.TaskView / MinerResponse).

Commit-reveal, network-enforced in the live protocol
(``live_validator`` + ``miner_server``):

1. Commit phase. The validator sends each miner its task variant; the
   miner computes its response, keeps it (plus a random salt) locally,
   and returns only a *signed hash commitment*
   ``commitment(response, salt)`` bound to its miner id / hotkey and the
   task id. The validator records the receipt timestamp of every
   commitment against a commit deadline.
2. The commit window closes. Commitments arriving after the deadline
   are recorded as late and scored 0 — a copier that waits to see an
   honest reveal therefore cannot get a commitment in at all, and a
   reveal that does not hash to an on-time commitment is rejected.
3. Reveal phase. Only after the commit window has closed does the
   validator ask for reveals (response + salt); early reveals are
   refused by the coordinator, and each reveal is verified against the
   recorded commitment before scoring.

``CommitRevealCoordinator`` is the single state machine enforcing the
timing. The live validator drives it with ``time.monotonic`` receipt
timestamps from real HTTP; the offline validator/simulator drive it
with a simulated clock and label the timing simulated — offline mode
proves the state machine, not a network guarantee.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Callable

from .types import MinerResponse


def canonical_response(resp: MinerResponse) -> str:
    return json.dumps(resp.to_dict(), sort_keys=True, separators=(",", ":"))


def commitment(resp: MinerResponse, salt: str) -> str:
    payload = f"{resp.miner_id}|{resp.task_id}|{salt}|{canonical_response(resp)}"
    return hashlib.sha256(payload.encode()).hexdigest()


def verify_commitment(resp: MinerResponse, salt: str, expected: str) -> bool:
    return commitment(resp, salt) == expected


def commitment_message(miner_id: str, task_id: str,
                       commitment_hex: str) -> bytes:
    """Canonical bytes a miner signs to bind a commitment to its hotkey.

    The live miner signs this with ``bittensor.http_auth.sign`` (method
    ``POST``, path ``/commit-response``); the validator verifies the
    envelope and that the signer hotkey is the registered miner hotkey.
    """
    return json.dumps(
        {"miner_id": miner_id, "task_id": task_id,
         "commitment": commitment_hex},
        sort_keys=True, separators=(",", ":")).encode()


@dataclass
class CommitmentRecord:
    miner_id: str
    task_id: str
    commitment: str
    committed_at: float          # validator receipt time (its clock)
    signature: object = None     # opaque signed envelope, if supplied
    signature_valid: bool | None = None
    late: bool = False
    revealed_at: float | None = None
    reveal_valid: bool | None = None
    reject_reason: str = ""

    @property
    def accepted(self) -> bool:
        return not self.late and not self.reject_reason

    def to_dict(self) -> dict:
        return {
            "miner_id": self.miner_id, "task_id": self.task_id,
            "commitment": self.commitment,
            "committed_at": round(self.committed_at, 3),
            "late": self.late, "accepted": self.accepted,
            "signature_present": self.signature is not None,
            "signature_valid": self.signature_valid,
            "revealed_at": (round(self.revealed_at, 3)
                            if self.revealed_at is not None else None),
            "reveal_valid": self.reveal_valid,
            "reject_reason": self.reject_reason,
        }


# verify_signature(miner_id, message_bytes, signature) -> bool
SignatureVerifier = Callable[[str, bytes, object], bool]


@dataclass
class CommitRevealCoordinator:
    """Validator-side commit/reveal timing enforcement for one round.

    ``commit_window`` / ``reveal_window`` are seconds on the caller's
    clock (monotonic in live mode, simulated offline). A commitment is
    on time iff its validator receipt time is <= commit_deadline; a
    reveal is accepted iff it arrives after the commit deadline, by the
    reveal deadline, and hashes to the recorded commitment.
    """

    commit_window: float = 5.0
    reveal_window: float = 15.0
    started_at: float = field(default_factory=time.monotonic)
    verify_signature: SignatureVerifier | None = None
    require_signature: bool = False
    records: dict[str, CommitmentRecord] = field(default_factory=dict)
    rejected: list[CommitmentRecord] = field(default_factory=list)

    @property
    def commit_deadline(self) -> float:
        return self.started_at + self.commit_window

    @property
    def reveal_deadline(self) -> float:
        return self.commit_deadline + self.reveal_window

    def commit(self, miner_id: str, task_id: str, commitment_hex: str,
               *, now: float, signature: object = None) -> CommitmentRecord:
        """Record a commitment receipt. Late/duplicate/unsigned (when a
        signature is required) commitments are rejected and score 0."""
        rec = CommitmentRecord(miner_id, task_id, commitment_hex, now,
                               signature=signature)
        if now > self.commit_deadline:
            rec.late = True
            rec.reject_reason = "late_commit_after_window_closed"
        elif miner_id in self.records:
            rec.reject_reason = "duplicate_commitment"
        elif self.require_signature and signature is None:
            rec.reject_reason = "missing_commitment_signature"
        elif signature is not None and self.verify_signature is not None:
            rec.signature_valid = bool(self.verify_signature(
                miner_id,
                commitment_message(miner_id, task_id, commitment_hex),
                signature))
            if not rec.signature_valid:
                rec.reject_reason = "invalid_commitment_signature"
        if rec.accepted:
            self.records[miner_id] = rec
        else:
            self.rejected.append(rec)
            # A rejected first commitment still occupies the slot: the
            # miner cannot retry inside the window with a better answer
            # after seeing anything, and its score for the round is 0.
            self.records.setdefault(miner_id, rec)
        return rec

    def reveal(self, resp: MinerResponse, salt: str, *,
               now: float) -> CommitmentRecord | None:
        """Verify a reveal. Returns the record, or None if the miner
        never committed. Early reveals (commit window still open) and
        late reveals are refused: ``reveal_valid`` stays False and the
        caller must score the miner 0."""
        rec = self.records.get(resp.miner_id)
        if rec is None:
            return None
        rec.revealed_at = now
        if not rec.accepted:
            rec.reveal_valid = False
            return rec
        if now <= self.commit_deadline:
            rec.reveal_valid = False
            rec.reject_reason = "early_reveal_before_commit_close"
            return rec
        if now > self.reveal_deadline:
            rec.reveal_valid = False
            rec.reject_reason = "late_reveal_after_window_closed"
            return rec
        if resp.task_id != rec.task_id:
            rec.reveal_valid = False
            rec.reject_reason = "reveal_task_mismatch"
            return rec
        rec.reveal_valid = verify_commitment(resp, salt, rec.commitment)
        if not rec.reveal_valid:
            rec.reject_reason = "reveal_does_not_match_commitment"
        return rec

    def summary(self) -> dict:
        return {
            "commit_window_s": self.commit_window,
            "reveal_window_s": self.reveal_window,
            "commitments": [r.to_dict() for r in self.records.values()],
            "rejected_commitments": [r.to_dict() for r in self.rejected
                                     if r not in self.records.values()],
        }
