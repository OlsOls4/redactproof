"""Buyer artefact endpoint logic (ui/server.py run_buyer/buyer_sample)."""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "uiserver", Path(__file__).parent.parent / "ui" / "server.py")
ui = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui)


def test_sample_is_labelled_synthetic():
    s = ui.buyer_sample(15, "hospital_discharge")
    assert s["synthetic"] is True and s["text"]
    assert "real PII" in s["warning"]


def test_buyer_consensus_and_receipt():
    sample = ui.buyer_sample(15, "hospital_discharge")
    r = ui.run_buyer(sample["text"], "assured", "hospital_discharge", 15,
                     "synthetic-sample")
    assert r["netuid"] == 816 and r["mock_metering"] is True
    assert r["spans_redacted"] >= r["agreed_spans"] >= 1
    # Seed 15 has a genuine NER-only disagreement, flagged not dropped.
    assert r["disagreements"]
    assert any(seg["cls"] == "disputed" for seg in r["segments"])
    assert "[NAME]" in r["redacted_text"]
    receipt = r["receipt"]
    assert receipt["tier"]["price_per_page_usd"] == 0.25
    assert receipt["metering"]["mock"] is True
    assert receipt["document"]["stored"] is False
    assert len(receipt["document"]["sha256"]) == 64
    miners = receipt["canary_audit"]["miners"]
    assert [m["uid"] for m in miners] == [1, 2]
    assert all(m["hotkey"].startswith("5") for m in miners)
    assert abs(sum(m["weight"] for m in miners) - 1.0) < 1e-6
    assert all(0.0 <= m["audit_leak_rate"] <= 1.0 for m in miners)
    assert receipt["issued_at_utc"]


@pytest.mark.parametrize("tier,price", [("structured", 0.05),
                                        ("narrative", 0.10),
                                        ("assured", 0.25)])
def test_tier_pricing(tier, price):
    r = ui.run_buyer("Patient Jane Example, NHS 999 999 9999.", tier,
                     "hospital_discharge", 15, "pasted")
    assert r["receipt"]["metering"]["amount_usd"] == price
    assert r["receipt"]["document"]["synthetic_sample"] is False


def test_buyer_rejects_bad_input():
    with pytest.raises(ValueError):
        ui.run_buyer("   ", "assured", "hospital_discharge", 15)
    with pytest.raises(ValueError):
        ui.run_buyer("text", "platinum", "hospital_discharge", 15)
    with pytest.raises(ValueError):
        ui.run_buyer("x" * (ui.MAX_BUYER_CHARS + 1), "assured",
                     "hospital_discharge", 15)
