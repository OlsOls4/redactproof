"""Optional NER miner: fallback, generic code patterns, no regression.

Model-dependent tests skip when spaCy/en_core_web_sm is absent; the
fallback and pattern tests always run (core stays zero-dependency).
"""
import pytest

from redactproof.generator import generate_task
from redactproof.miners import (HonestMiner, KeywordOnlyMiner,
                                RedactAllMiner, RedactNothingMiner,
                                copied_response, honest_spans)
from redactproof.ner_miner import NerMiner, ner_available, ner_spans
from redactproof.scoring import adjudicate_round, score_response
from redactproof.types import TaskView
from test_handwritten import handwritten_tasks

requires_model = pytest.mark.skipif(
    not ner_available(), reason="spaCy en_core_web_sm not installed")


def _texts(spans, text):
    return [text[s.start:s.end] for s in spans]


def test_generic_case_reference_patterns_without_model():
    # nlp=False forces the no-model path: baseline + generic patterns.
    text = ("Application no. 40593/04 was lodged. Case ref: AB-123456. "
            "Fiscal year 2025/26 figures follow; hearing 14/09/2016.")
    found = _texts(ner_spans(text, nlp=False), text)
    assert "40593/04" in found
    assert "AB-123456" in found
    assert "2025/26" not in found  # fiscal year is utility text
    assert not any("14/09" in f for f in found)


def test_unicode_title_names_without_model():
    text = "Ms Sabriye Akıncıbaşı and Mr İbrahim Güler attended."
    found = _texts(ner_spans(text, nlp=False), text)
    assert any("Akıncıbaşı" in f for f in found)
    assert any("Güler" in f for f in found)


def test_fallback_never_worse_than_baseline_coverage():
    for task in handwritten_tasks():
        base = honest_spans(task.text)
        extra = ner_spans(task.text, nlp=False)
        for s in base:  # baseline spans are never displaced
            assert any(e.start <= s.start and s.end <= e.end for e in extra)


@requires_model
def test_ner_catches_person_and_propagates():
    text = ("Cengiz Polat lodged the application. Mr Polat later wrote "
            "again, and Cengiz Polat signed it. Apixaban was prescribed "
            "at St James's Hospital on 12 January 2026.")
    resp = NerMiner()(TaskView("t", "doc", text))
    assert "Cengiz Polat" not in resp.redacted_text
    assert "Mr Polat" not in resp.redacted_text
    # Utility text survives: drug, hospital, event date.
    assert "Apixaban" in resp.redacted_text
    assert "St James's Hospital" in resp.redacted_text
    assert "12 January 2026" in resp.redacted_text


@requires_model
def test_ner_no_material_regression_generator_handwritten():
    gen = [generate_task(s, "miner-0") for s in range(100)]
    for tasks in (gen, handwritten_tasks()):
        honest = [score_response(t, HonestMiner()(t.miner_view())).score
                  for t in tasks]
        ner = [score_response(t, NerMiner()(t.miner_view())).score
               for t in tasks]
        assert sum(ner) / len(ner) >= sum(honest) / len(honest) - 0.01


@requires_model
def test_adversaries_still_zero_weight_against_ner():
    tasks, responses, baselines = {}, [], {}
    miners = {"ner-1": NerMiner("ner-1"),
              "keyword-only": KeywordOnlyMiner(),
              "redact-all": RedactAllMiner(),
              "redact-nothing": RedactNothingMiner()}
    for mid, miner in miners.items():
        task = generate_task(7, mid)
        tasks[mid] = task
        responses.append(miner(task.miner_view()))
        baselines[mid] = score_response(
            task, KeywordOnlyMiner()(task.miner_view())).score
    copier_task = generate_task(7, "copier")
    tasks["copier"] = copier_task
    responses.append(copied_response(responses[0], "copier",
                                     copier_task.task_id))
    baselines["copier"] = score_response(
        copier_task, KeywordOnlyMiner()(copier_task.miner_view())).score
    _, weights = adjudicate_round(tasks, responses, baselines)
    assert weights["ner-1"] > 0.9
    for mid in ("keyword-only", "redact-all", "redact-nothing", "copier"):
        assert weights[mid] == pytest.approx(0.0, abs=0.01), (mid, weights)
