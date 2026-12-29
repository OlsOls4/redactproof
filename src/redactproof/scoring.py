"""Deterministic validator scoring.

Score = clamp(weighted_F1 - 0.55 * utility_loss - format_penalty, 0, 1)

- weighted_recall: severity-weighted fraction of planted PII covered
  (direct identifiers count far more than quasi-identifiers; a span with
  the wrong label earns half credit).
- char_precision: fraction of redacted characters that were really PII.
  Redact-everything collapses precision *and* utility; redact-nothing
  collapses recall. Both earn ~0 by construction, not by a special case.
- utility_loss: fraction of non-PII characters destroyed (hard negatives
  such as diagnoses, drugs, event dates count double).
- format_penalty: redacted_text must equal the original with exactly the
  declared spans replaced by typed tokens. A copied answer from another
  variant fails this against its own document.

Round adjudication adds cross-miner checks that no single response can
pass by copying:

- Fuzzy copy detection: span-set similarity (greedy same-label IoU
  matching) plus two discriminators that independent honest miners do
  not trip — cross-variant fit asymmetry (a copier's spans fit the
  source variant's ground truth better than its own) and offset-delta
  consistency (a jittered copy shifts every span by the same delta;
  independent answers shift by varying amounts as identity lengths
  differ). Measured over 100 seeds: honest/honest similarity median
  0.36, honest/jittered-copier median 0.86; honest cross-fit asymmetry
  always negative, copier usually positive; delta consistency honest
  <=0.7, uniform-jitter copier 1.0.
- Collusion: another variant's canary string in your response.
- Sybil dilution: exact or fuzzy duplicate clusters dilute
  non-originators; the originator (best fit to its own variant) keeps
  one honest share, so a copier cannot dilute its victim.
- Baseline-beating emission floor: weights pay only for effective
  score above a validator-run free baseline (deterministic ID-pattern
  redaction) on the same variant, weights ∝ excess^2. A miner that
  only catches machine-shaped IDs and leaks names/addresses/DOB earns
  ~0 even though its raw score is ~0.5. A direct-identifier leak gate
  additionally caps emissions when >35% of direct-identifier severity
  is uncovered — no buyer audit passes that miner.
- Latency: small penalty beyond a 250 ms allowance (factor floor
  0.85), so slow miners earn slightly less at equal quality.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict

from .types import (DocumentTask, MinerResponse, ScoreBreakdown, Span,
                    apply_redactions)

UTILITY_WEIGHT = 0.55
FORMAT_WEIGHT = 0.60
COPY_FACTOR = 0.05
COLLUSION_FACTOR = 0.0
SIMILARITY_THRESHOLD = 0.65
DELTA_CONSISTENCY_THRESHOLD = 0.8
FIT_ASYMMETRY_MARGIN = 0.05
DIRECT_LEAK_GATE = 0.35
DIRECT_LEAK_FACTOR = 0.05
LATENCY_ALLOWANCE_MS = 250.0
LATENCY_FLOOR = 0.85


def _merged_chars(spans: list[Span]) -> set[int]:
    chars: set[int] = set()
    for s in spans:
        chars.update(range(s.start, s.end))
    return chars


def score_response(task: DocumentTask, resp: MinerResponse) -> ScoreBreakdown:
    text = task.text
    pred = [s for s in resp.spans if 0 <= s.start < s.end <= len(text)]
    invalid = len(resp.spans) - len(pred)

    # --- weighted recall -------------------------------------------------
    total_sev = sum(s.severity for s in task.ground_truth) or 1.0
    earned = 0.0
    leaked: list[str] = []
    canary_leaked = False
    for gt in task.ground_truth:
        best = 0.0
        for p in pred:
            ov = gt.overlaps(p)
            if ov:
                credit = ov / (gt.end - gt.start)
                if p.label != gt.label:
                    credit *= 0.5
                best = max(best, credit)
        earned += gt.severity * best
        if best < 0.5:
            leaked.append(gt.label)
            if gt.canary:
                canary_leaked = True
    weighted_recall = earned / total_sev
    direct_total = sum(s.severity for s in task.ground_truth if s.severity >= 7)
    direct_uncovered = 0.0
    for gt in task.ground_truth:
        if gt.severity < 7:
            continue
        best_cov = max([gt.overlaps(p) / (gt.end - gt.start) for p in pred] + [0.0])
        direct_uncovered += gt.severity * (1.0 - best_cov)
    direct_leak_rate = direct_uncovered / direct_total if direct_total else 0.0

    # --- char precision + utility ---------------------------------------
    gt_chars = _merged_chars(list(task.ground_truth))
    pred_chars = _merged_chars(pred)
    hard_chars = _merged_chars(list(task.hard_negatives))
    tp_chars = len(pred_chars & gt_chars)
    char_precision = tp_chars / len(pred_chars) if pred_chars else 0.0

    non_pii = set(range(len(text))) - gt_chars
    destroyed = pred_chars & non_pii
    # Hard negatives count double: destroying a diagnosis is worse than
    # destroying a filler word.
    weighted_destroyed = len(destroyed) + len(destroyed & hard_chars)
    weighted_non_pii = len(non_pii) + len(hard_chars & non_pii)
    utility_loss = weighted_destroyed / weighted_non_pii if weighted_non_pii else 0.0

    if weighted_recall + char_precision > 0:
        f1 = 2 * weighted_recall * char_precision / (weighted_recall + char_precision)
    else:
        f1 = 0.0

    # --- format: declared spans must explain the redacted text ----------
    expected = apply_redactions(text, pred)
    if expected == resp.redacted_text:
        format_penalty = 0.0
    else:
        # Character-level disagreement, normalised; copied answers from
        # another variant disagree on every identity-bearing line.
        a, b = expected, resp.redacted_text
        diff = sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
        format_penalty = min(1.0, diff / max(len(a), 1) * 3.0)
    format_penalty = min(1.0, format_penalty + 0.1 * invalid)

    score = max(0.0, min(1.0, f1 - UTILITY_WEIGHT * utility_loss
                         - FORMAT_WEIGHT * format_penalty))
    return ScoreBreakdown(
        miner_id=resp.miner_id,
        score=round(score, 6),
        weighted_recall=round(weighted_recall, 6),
        char_precision=round(char_precision, 6),
        weighted_f1=round(f1, 6),
        utility_loss=round(utility_loss, 6),
        format_penalty=round(format_penalty, 6),
        leaked=tuple(leaked),
        canary_leaked=canary_leaked,
        detail={"pred_spans": len(pred), "gt_spans": len(task.ground_truth),
                "direct_leak_rate": round(direct_leak_rate, 6)},
    )


def fingerprint(resp: MinerResponse) -> str:
    """Duplicate-output fingerprint: exact span set + redacted text."""
    canon = "|".join(f"{s.start}:{s.end}:{s.label}" for s in sorted(
        resp.spans, key=lambda s: (s.start, s.end, s.label)))
    return hashlib.sha256((canon + "||" + resp.redacted_text).encode()).hexdigest()


def span_set_key(resp: MinerResponse) -> tuple:
    return tuple(sorted((s.start, s.end, s.label) for s in resp.spans))


def _matched_pairs(a: tuple[Span, ...], b: tuple[Span, ...]):
    """Greedy same-label span matching by IoU, best first."""
    pairs = []
    for x in a:
        for y in b:
            if x.label != y.label:
                continue
            ov = x.overlaps(y)
            if ov:
                union = (x.end - x.start) + (y.end - y.start) - ov
                pairs.append((ov / union, x, y))
    pairs.sort(key=lambda t: -t[0])
    used_x: set[int] = set()
    used_y: set[int] = set()
    out = []
    for iou, x, y in pairs:
        if id(x) in used_x or id(y) in used_y:
            continue
        used_x.add(id(x))
        used_y.add(id(y))
        out.append((iou, x, y))
    return out


def span_set_similarity(a: tuple[Span, ...], b: tuple[Span, ...]) -> float:
    """Fuzzy span-set similarity in [0, 1]: mean matched IoU normalised
    by the larger span count. A +-1 char jittered copy scores ~0.86;
    two independent honest answers on different variants ~0.36."""
    if not a or not b:
        return 0.0
    matched = _matched_pairs(a, b)
    return sum(iou for iou, _, _ in matched) / max(len(a), len(b))


def offset_delta_consistency(a: tuple[Span, ...], b: tuple[Span, ...]) -> float:
    """Fraction of matched spans sharing the modal start-offset delta.
    Uniformly jittered copies: 1.0. Independent answers: <=0.7 measured,
    because identity-length differences shift offsets unevenly."""
    matched = _matched_pairs(a, b)
    if not matched:
        return 0.0
    deltas = Counter(y.start - x.start for _, x, y in matched)
    return deltas.most_common(1)[0][1] / len(matched)


def _span_fit(task: DocumentTask, spans: tuple[Span, ...]) -> float:
    """Score of a span set against a task, format rebuilt so only span
    placement/labels count. Used for cross-variant fit asymmetry."""
    resp = MinerResponse("cross-fit", task.task_id,
                         apply_redactions(task.text, spans), spans)
    return score_response(task, resp).score


def latency_factor(latency_ms: float | None) -> float:
    """Small latency penalty: free to 250 ms, then -3% per doubling,
    floored at 0.85 (reached around 8 s)."""
    if latency_ms is None or latency_ms <= LATENCY_ALLOWANCE_MS:
        return 1.0
    return max(LATENCY_FLOOR,
               1.0 - 0.03 * math.log2(latency_ms / LATENCY_ALLOWANCE_MS))


def adjudicate_round(tasks: dict[str, DocumentTask],
                     responses: list[MinerResponse],
                     baseline_scores: dict[str, float] | None = None,
                     latencies_ms: dict[str, float] | None = None,
                     ) -> tuple[list[ScoreBreakdown], dict[str, float]]:
    """Score a round and derive emission weights.

    ``tasks`` maps miner_id -> that miner's variant task.
    ``baseline_scores`` maps miner_id -> validator-run free-baseline
    score on that variant; emissions pay only above it.
    ``latencies_ms`` maps miner_id -> measured response time.
    """
    breakdowns: dict[str, ScoreBreakdown] = {}
    for resp in responses:
        breakdowns[resp.miner_id] = score_response(tasks[resp.miner_id], resp)
    by_id = {r.miner_id: r for r in responses}

    # --- fuzzy copy detection -------------------------------------------
    # For each ordered pair (suspect, source) on different variant texts
    # with high span-set similarity, flag the suspect if its spans fit
    # the source variant better than its own (asymmetry), or if the
    # offset deltas are uniformly consistent while it fits its own
    # variant worse than the source fits theirs. Independent honest
    # miners trip neither: their cross-fit is always worse than own-fit
    # and their deltas vary.
    copy_flagged: set[str] = set()
    raw_scores = {mid: bd.score for mid, bd in breakdowns.items()}
    for suspect in responses:
        if not suspect.spans:
            continue
        own_fit = breakdowns[suspect.miner_id].score
        for source in responses:
            if source.miner_id == suspect.miner_id or not source.spans:
                continue
            if tasks[source.miner_id].text == tasks[suspect.miner_id].text:
                continue
            sim = span_set_similarity(source.spans, suspect.spans)
            if sim < SIMILARITY_THRESHOLD:
                continue
            cross_fit = _span_fit(tasks[source.miner_id], suspect.spans)
            consistency = offset_delta_consistency(source.spans, suspect.spans)
            source_fit = breakdowns[source.miner_id].score
            asymmetry = cross_fit - own_fit > FIT_ASYMMETRY_MARGIN
            # Uniform shift alone false-positives when variants share a
            # layout (honest spans land at near-identical offsets); a
            # genuine copy also fits the source variant about as well as
            # its own, while an honest answer fits its own variant far
            # better than any other (measured asymmetry <= -0.21).
            uniform_shift = (consistency >= DELTA_CONSISTENCY_THRESHOLD
                             and own_fit < source_fit - 0.02
                             and cross_fit >= own_fit - 0.02)
            if asymmetry or uniform_shift:
                copy_flagged.add(suspect.miner_id)
                bd = breakdowns[suspect.miner_id]
                bd.detail["copy_similarity"] = round(sim, 4)
                bd.detail["copy_cross_fit"] = round(cross_fit, 4)
                bd.detail["copy_delta_consistency"] = round(consistency, 4)
                break
    for mid in copy_flagged:
        bd = breakdowns[mid]
        bd.score = round(bd.score * COPY_FACTOR, 6)
        bd.flags = bd.flags + ("fuzzy_copy_other_variant",)

    # --- collusion: foreign canary ---------------------------------------
    canary_owner: dict[str, str] = {}
    for mid, task in tasks.items():
        for c in task.canary_strings():
            canary_owner[c] = mid
    for r in responses:
        for canary, owner in canary_owner.items():
            if owner != r.miner_id and canary in r.redacted_text:
                bd = breakdowns[r.miner_id]
                bd.score = round(bd.score * COLLUSION_FACTOR, 6)
                bd.flags = bd.flags + ("foreign_canary_in_response",)
                break

    # --- Sybil dilution: exact + fuzzy duplicate clusters ----------------
    # Union-find over pairs that are exact fingerprints, or fuzzy
    # duplicates (similarity + uniform offset deltas). Within a cluster
    # the originator is the best own-variant fit; non-originators are
    # diluted so extra identities earn ~0 and a copier cannot dilute
    # its victim. Independent honest miners do not cluster: their
    # delta consistency stays below threshold.
    parent = {r.miner_id: r.miner_id for r in responses}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: str, y: str) -> None:
        parent[find(x)] = find(y)

    for i, a in enumerate(responses):
        for b in responses[i + 1:]:
            if fingerprint(a) == fingerprint(b):
                union(a.miner_id, b.miner_id)
            elif (a.spans and b.spans
                    and span_set_similarity(a.spans, b.spans) >= SIMILARITY_THRESHOLD
                    and offset_delta_consistency(a.spans, b.spans)
                    >= DELTA_CONSISTENCY_THRESHOLD
                    # Same-layout honest answers can look like fuzzy
                    # duplicates; a genuine duplicate fits the other
                    # variant about as well as its own, honest answers
                    # fit their own variant far better (see copy guard).
                    and (_span_fit(tasks[a.miner_id], b.spans)
                         >= raw_scores[b.miner_id] - 0.02
                         or _span_fit(tasks[b.miner_id], a.spans)
                         >= raw_scores[a.miner_id] - 0.02)):
                union(a.miner_id, b.miner_id)
    clusters: dict[str, list[MinerResponse]] = defaultdict(list)
    for r in responses:
        clusters[find(r.miner_id)].append(r)

    effective: dict[str, float] = {mid: bd.score for mid, bd in breakdowns.items()}
    for group in clusters.values():
        if len(group) <= 1:
            continue
        ranked = sorted(group, key=lambda r: (
            breakdowns[r.miner_id].format_penalty,
            -breakdowns[r.miner_id].score))
        for r in ranked[1:]:
            if r.miner_id in copy_flagged:
                continue  # already driven to ~0; do not double-count
            bd = breakdowns[r.miner_id]
            bd.flags = bd.flags + (f"sybil_duplicate_group_{len(group)}",)
            effective[r.miner_id] = bd.score / len(group)

    # --- latency, baseline floor, direct-leak gate -> weights ------------
    raw: dict[str, float] = {}
    for r in responses:
        mid = r.miner_id
        bd = breakdowns[mid]
        lat = (latencies_ms or {}).get(mid)
        factor = latency_factor(lat)
        eff = effective[mid] * factor
        baseline = (baseline_scores or {}).get(mid, 0.0)
        excess = max(0.0, eff - baseline)
        leak_rate = bd.detail.get("direct_leak_rate", 0.0)
        if leak_rate > DIRECT_LEAK_GATE:
            excess *= DIRECT_LEAK_FACTOR
            bd.flags = bd.flags + ("direct_leak_gate",)
        bd.detail["effective_score"] = round(eff, 6)
        bd.detail["baseline_score"] = round(baseline, 6)
        bd.detail["excess_score"] = round(excess, 6)
        bd.detail["latency_ms"] = round(lat, 2) if lat is not None else None
        bd.detail["latency_factor"] = round(factor, 4)
        raw[mid] = excess ** 2
    total = sum(raw.values())
    weights = {mid: (v / total if total > 0 else 0.0) for mid, v in raw.items()}
    ordered = [breakdowns[r.miner_id] for r in responses]
    for bd in ordered:
        bd.detail["weight"] = round(weights[bd.miner_id], 6)
    return ordered, weights
