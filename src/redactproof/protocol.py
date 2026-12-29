"""Wire protocol shared by miner and validator processes.

Task/response are plain JSON dicts (see types.TaskView / MinerResponse).
Commit-reveal: a miner first sends ``commitment(response, salt)``; after
the commit window closes it reveals the response + salt and the validator
checks the hash. A copier therefore cannot wait for the honest reveal and
then submit the same answer as its own commitment.
"""
from __future__ import annotations

import hashlib
import json

from .types import MinerResponse


def canonical_response(resp: MinerResponse) -> str:
    return json.dumps(resp.to_dict(), sort_keys=True, separators=(",", ":"))


def commitment(resp: MinerResponse, salt: str) -> str:
    payload = f"{resp.miner_id}|{resp.task_id}|{salt}|{canonical_response(resp)}"
    return hashlib.sha256(payload.encode()).hexdigest()


def verify_commitment(resp: MinerResponse, salt: str, expected: str) -> bool:
    return commitment(resp, salt) == expected
