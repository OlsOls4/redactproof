"""Generator diversity + documented miss-class formats (wave 3).

The generator must not be teaching-to-the-test: across seeds it has to
actually produce the hard formats (ordinal/abbreviated/year-only DOB,
+44 (0) phones, hyphenated/apostrophe names, surname-first, tabular and
terse layouts), variants in a round must share layout/format difficulty,
and the honest miner must catch the documented miss classes generically.
"""
import re

from redactproof.generator import generate_task
from redactproof.miners import HonestMiner, honest_spans
from redactproof.scoring import score_response


def _texts(seeds=range(200)):
    return [generate_task(s, "miner-0") for s in seeds]


def test_generator_produces_hard_formats():
    tasks = _texts()
    gt_texts = [s.text_in(t.text) for t in tasks for s in t.ground_truth]
    joined = "\n".join(t.text for t in tasks)
    assert any(re.search(r"\d+(st|nd|rd|th) \w+ \d{4}", g) for g in gt_texts)
    assert any(re.fullmatch(r"\d{4}", g) for g in gt_texts)  # year-only DOB
    assert "+44 (0)" in joined
    assert any("-" in g and g[0].isupper() for g in gt_texts)  # hyphenated
    assert any("O'" in g for g in gt_texts)  # apostrophe names
    assert any(re.fullmatch(r"[A-Z][\w'-]+, [A-Z][\w'-]+", g)
               for g in gt_texts)  # surname-first
    assert "|" in joined  # tabular layout
    assert "d/c" in joined or "clmnt" in joined or "nok" in joined  # terse
    assert any(re.fullmatch(r"GBR\d{9}", g) for g in gt_texts)  # passport
    assert any(re.fullmatch(r"[A-Z]{2}\d{6}[A-D]", g) for g in gt_texts)  # NI


def test_variants_share_layout_difficulty():
    for seed in range(30):
        a = generate_task(seed, "miner-0")
        b = generate_task(seed, "miner-1")
        assert a.doc_type == b.doc_type
        # Same layout family markers (tabular pipes / terse abbreviations).
        for marker in ("|", "d/c", "clmnt", "DISCLOSURE LOG", "ADJUSTER"):
            assert (marker in a.text) == (marker in b.text), (seed, marker)


def test_honest_miner_catches_documented_miss_classes():
    cases = [
        ("born 3rd March 1958", "3rd March 1958"),
        ("DOB 22 Oct 1961", "22 Oct 1961"),
        ("Born 1939, tenant", "1939"),
        ("call +44 (0)1434 555 210 now", "+44 (0)1434 555 210"),
        ("passport GBR884120557 copied", "GBR884120557"),
        ("passport 123456789 copied", "123456789"),
        ("Dear Mx O'Brien-Smith,", "Mx O'Brien-Smith"),
        ("Patient: Aoife O'Brien-Smith", "Aoife O'Brien-Smith"),
        ("Requester: Griffiths, Hamish", "Griffiths, Hamish"),
        ("pt: Bronwen N. O'Brien", "Bronwen N. O'Brien"),
        ("mobile 07700 900 654", "07700 900 654"),
        ("tel 0113 496 0000", "0113 496 0000"),
    ]
    for text, expected in cases:
        spans = honest_spans(text)
        assert any(text[s.start:s.end] == expected for s in spans), \
            (text, [(s.label, text[s.start:s.end]) for s in spans])


def test_honest_score_generator_vs_handwritten_gap_documented():
    gen = [score_response(t, HonestMiner()(t.miner_view())).score
           for t in _texts(range(100))]
    assert sum(gen) / len(gen) > 0.9
    assert min(gen) > 0.7
