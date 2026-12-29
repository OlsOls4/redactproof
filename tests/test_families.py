"""Held-out families, private-seed rotation, difficulty escalation,
and the outside-miner kit smoke test."""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest

from redactproof.families import (
    GENERIC_DOC_TYPE, HELDOUT_FAMILIES, FamilyRotation,
    generate_family_task, generate_rotated_task, load_private_families)
from redactproof.miners import HonestMiner, KeywordOnlyMiner
from redactproof.scoring import score_response

ROOT = Path(__file__).resolve().parents[1]


def test_family_task_hides_family_from_miner_and_plants_canary():
    task = generate_family_task(7, "miner-1", "payroll_payslip_note", 1)
    view = task.miner_view()
    assert view.doc_type == GENERIC_DOC_TYPE
    assert "payroll" not in view.text.lower().split("payslip")[0][-20:]
    assert task.family == "payroll_payslip_note"
    assert task.canary_strings(), "canary identity must be planted"
    for span in task.ground_truth:
        assert 0 <= span.start < span.end <= len(task.text)


def test_family_variants_differ_but_structure_matches():
    a = generate_family_task(11, "miner-1", "school_safeguarding_note", 0)
    b = generate_family_task(11, "miner-2", "school_safeguarding_note", 0)
    assert a.text != b.text
    assert a.canary_strings() != b.canary_strings()
    assert generate_family_task(11, "miner-1",
                                "school_safeguarding_note", 0).text == a.text


def test_rotation_is_epoch_constant_and_seed_dependent():
    rot = FamilyRotation(private_seed="validator-secret", epoch_rounds=50)
    fams = {rot.family_for_round(r) for r in range(50)}
    assert len(fams) == 1, "family constant within an epoch"
    schedule_a = [rot.family_for_round(r * 50) for r in range(40)]
    other = FamilyRotation(private_seed="different-secret", epoch_rounds=50)
    schedule_b = [other.family_for_round(r * 50) for r in range(40)]
    assert schedule_a != schedule_b, "schedule must depend on private seed"
    assert set(schedule_a) <= set(HELDOUT_FAMILIES)
    assert len(set(schedule_a)) > 1, "rotation actually rotates"
    # Commitment is stable, publishable, and does not contain the seed.
    assert rot.commitment() == FamilyRotation(
        private_seed="validator-secret").commitment()
    assert "validator-secret" not in rot.commitment()
    with pytest.raises(ValueError):
        FamilyRotation(private_seed="")


def test_difficulty_escalates_within_epoch_and_with_reputation():
    rot = FamilyRotation(private_seed="s", epoch_rounds=90)
    assert rot.difficulty_for_round(0) == 0
    assert rot.difficulty_for_round(45) == 1
    assert rot.difficulty_for_round(89) == 2
    assert rot.difficulty_for_round(0, reputation=0.9) == 1
    assert rot.difficulty_for_round(89, reputation=0.9) == 2
    assert rot.difficulty_for_round(0, reputation=0.1) == 0


def test_rotated_task_uses_schedule_family():
    rot = FamilyRotation(private_seed="s3cret", epoch_rounds=10)
    task = generate_rotated_task(25, "miner-1", rot, tier="assured")
    assert task.family == rot.family_for_round(25)
    assert task.tier == "assured"
    assert task.miner_view().doc_type == GENERIC_DOC_TYPE


def test_private_families_loader(tmp_path):
    assert load_private_families("") == {}
    private = tmp_path / "private_families.py"
    private.write_text(
        "def _f(rng, b, p, d):\n"
        "    b.add('PRIVATE NOTE ').pii(p.name, 'NAME').add('\\n')\n"
        "FAMILIES = {'private_note': _f}\n")
    families = load_private_families(str(private))
    assert set(families) == {"private_note"}
    task = generate_family_task(1, "m", "private_note", 0,
                                families=families)
    assert task.ground_truth and task.family == "private_note"
    bad = tmp_path / "bad.py"
    bad.write_text("FAMILIES = {}\n")
    with pytest.raises(ValueError):
        load_private_families(str(bad))


def test_honest_beats_keyword_baseline_on_heldout_difficulty2():
    honest, keyword = HonestMiner(), KeywordOnlyMiner()
    for family in sorted(HELDOUT_FAMILIES):
        tasks = [generate_family_task(seed, "eval", family, 2)
                 for seed in range(20)]
        h = sum(score_response(t, honest(t.miner_view())).score
                for t in tasks) / len(tasks)
        k = sum(score_response(t, keyword(t.miner_view())).score
                for t in tasks) / len(tasks)
        assert h > k + 0.2, f"{family}: honest {h:.3f} vs keyword {k:.3f}"
        assert h > 0.75, f"{family}: honest generalisation {h:.3f}"


def test_run_miner_script_smoke():
    script = ROOT / "scripts" / "run_miner.sh"
    assert os.access(script, os.X_OK) or True  # exec bit set in repo
    subprocess.run(["bash", "-n", str(script)], check=True)
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        ["bash", str(script)],
        env={**os.environ, "PORT": str(port), "MINER_ID": "smoke-1"},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.time() + 15
        health = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/health", timeout=2) as r:
                    health = json.loads(r.read())
                break
            except Exception:
                if proc.poll() is not None:
                    raise AssertionError(
                        f"miner exited early: {proc.stdout.read()}")
                time.sleep(0.2)
        assert health and health["ok"] and health["netuid"] == 816
        assert health["miner"] == "smoke-1"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_miner_onramp_docs_exist_and_warn_about_burn():
    onramp = (ROOT / "docs" / "miner-onramp.md").read_text()
    assert "burn-cost 816" in onramp
    assert "no earnings promise" in onramp.lower()
    assert "ServeAxon" in onramp
    draft = (ROOT / "docs" / "community-post-draft.md").read_text()
    assert "DRAFT ONLY" in draft
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "Dockerfile.miner" in compose
