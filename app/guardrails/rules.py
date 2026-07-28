"""
Guardrails — Deterministic Rule Engine
========================================
Location: app/guardrails/rules.py

30+ validation rules in 7 categories:
  1. QCBS Arithmetic           (R001–R005)
  2. Score Consistency          (R010–R013)
  3. Missing Data               (R020–R024)
  4. Financial Integrity        (R030–R033)
  5. Cross-Stage Consistency    (R040–R042)
  6. Decision Logic             (R050–R053)
  7. Anti-Hallucination         (R060–R063)

Every rule is a pure function → no LLM calls, no side effects.
"""
from app.core.logger import get_logger

logger = get_logger(__name__)

# ── Award Thresholds (mirrored from DecisionAgent) ────────────────────────────
AWARD_THRESHOLD             = 70.0
CONDITIONAL_AWARD_THRESHOLD = 55.0
SHORTLIST_THRESHOLD         = 50.0

EXPECTED_DIMENSION_IDS = {"experience", "team", "methodology", "understanding", "innovation"}
DIMENSION_MAX_SCORES   = {"experience": 25, "team": 20, "methodology": 25, "understanding": 15, "innovation": 15}


# ─────────────────────────────────────────────────────────────────────────────
# RESULT BUILDER
# ─────────────────────────────────────────────────────────────────────────────

def _result(rule_id: str, name: str, severity: str, passed: bool,
            expected: str = "", actual: str = "", message: str = "") -> dict:
    return {
        "rule_id":  rule_id,
        "name":     name,
        "severity": severity,
        "passed":   passed,
        "expected": expected,
        "actual":   actual,
        "message":  message or (f"{name}: OK" if passed else f"{name}: FAILED"),
    }


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 1: QCBS ARITHMETIC (R001–R005)
# ─────────────────────────────────────────────────────────────────────────────

def check_quality_contribution(quality_score: float, quality_contribution: float,
                               weight: float = 0.70, tol: float = 0.05) -> dict:
    """R001: quality_contribution = quality_score × weight"""
    expected = round(quality_score * weight, 2)
    ok = abs(expected - quality_contribution) <= tol
    return _result("R001", "QCBS Quality Contribution Arithmetic", "CRITICAL", ok,
                   str(expected), str(quality_contribution),
                   f"quality_score ({quality_score}) × {weight} = {expected}, got {quality_contribution}")


def check_financial_contribution(financial_score: float, financial_contribution: float,
                                 weight: float = 0.30, tol: float = 0.05) -> dict:
    """R002: financial_contribution = financial_score × weight"""
    expected = round(financial_score * weight, 2)
    ok = abs(expected - financial_contribution) <= tol
    return _result("R002", "QCBS Financial Contribution Arithmetic", "CRITICAL", ok,
                   str(expected), str(financial_contribution),
                   f"financial_score ({financial_score}) × {weight} = {expected}, got {financial_contribution}")


def check_final_qcbs(quality_contribution: float, financial_contribution: float,
                     final_score: float, tol: float = 0.05) -> dict:
    """R003: final = quality_contribution + financial_contribution"""
    expected = round(quality_contribution + financial_contribution, 2)
    ok = abs(expected - final_score) <= tol
    return _result("R003", "QCBS Final Score Arithmetic", "CRITICAL", ok,
                   str(expected), str(final_score),
                   f"{quality_contribution} + {financial_contribution} = {expected}, got {final_score}")


def check_score_range(score_name: str, value: float, rule_id: str = "R004") -> dict:
    """R004: Every score must be in [0, 100]."""
    ok = 0.0 <= value <= 100.0
    return _result(rule_id, f"Score Range ({score_name})", "CRITICAL", ok,
                   "0–100", str(value),
                   f"{score_name} = {value} {'is valid' if ok else 'OUT OF RANGE [0,100]'}")


def check_dimension_max(dim_id: str, awarded: float, max_score: float) -> dict:
    """R005: Dimension score ≤ max allowed."""
    ok = awarded <= max_score + 0.01  # tiny float tolerance
    return _result("R005", f"Dimension Cap ({dim_id})", "CRITICAL", ok,
                   f"≤ {max_score}", str(awarded),
                   f"{dim_id}: awarded {awarded} vs max {max_score}")


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 2: SCORE CONSISTENCY (R010–R013)
# ─────────────────────────────────────────────────────────────────────────────

def check_quality_score_consistency(s9_quality: float, s11_quality: float, tol: float = 0.05) -> dict:
    """R010: Stage 9 quality_score matches Stage 11's record."""
    ok = abs(s9_quality - s11_quality) <= tol
    return _result("R010", "Quality Score Consistency (S9→S11)", "CRITICAL", ok,
                   str(s9_quality), str(s11_quality),
                   f"Stage 9 quality={s9_quality}, Stage 11 used={s11_quality}")


def check_financial_score_consistency(s10_financial: float, s11_financial: float, tol: float = 0.05) -> dict:
    """R011: Stage 10 financial_score matches Stage 11's record."""
    ok = abs(s10_financial - s11_financial) <= tol
    return _result("R011", "Financial Score Consistency (S10→S11)", "CRITICAL", ok,
                   str(s10_financial), str(s11_financial),
                   f"Stage 10 financial={s10_financial}, Stage 11 used={s11_financial}")


def check_eligibility_consistency(s8_status: str, s11_status: str) -> dict:
    """R012: Stage 8 eligibility_status matches Stage 11's record."""
    ok = s8_status == s11_status
    return _result("R012", "Eligibility Status Consistency (S8→S11)", "CRITICAL", ok,
                   s8_status, s11_status,
                   f"Stage 8 status='{s8_status}', Stage 11 used='{s11_status}'")


def check_award_vs_threshold(final_score: float, award_decision: str,
                             eligibility_status: str) -> dict:
    """R013: Award decision aligns with score thresholds."""
    if eligibility_status == "NOT_ELIGIBLE":
        expected_dec = "REJECT"
    elif final_score >= AWARD_THRESHOLD:
        expected_dec = "AWARD"
    elif final_score >= CONDITIONAL_AWARD_THRESHOLD:
        expected_dec = "CONDITIONAL_AWARD"
    elif final_score >= SHORTLIST_THRESHOLD:
        expected_dec = "SHORTLIST"
    else:
        expected_dec = "REJECT"

    ok = award_decision == expected_dec
    return _result("R013", "Award Decision vs Threshold", "CRITICAL", ok,
                   expected_dec, award_decision,
                   f"final_score={final_score}, eligibility={eligibility_status} → "
                   f"expected '{expected_dec}', got '{award_decision}'")


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 3: MISSING DATA (R020–R024)
# ─────────────────────────────────────────────────────────────────────────────

def check_dimension_count(dimension_scores: list) -> dict:
    """R020: Stage 9 scorecard must have exactly 5 dimension scores."""
    n = len(dimension_scores) if dimension_scores else 0
    ok = n == 5
    return _result("R020", "Dimension Score Count", "CRITICAL", ok,
                   "5", str(n),
                   f"Found {n} dimension scores, expected 5")


def check_price_matrix_categories(price_matrix: dict) -> dict:
    """R021: Stage 10 price matrix must have ≥ 1 category."""
    cats = price_matrix.get("categories", []) if price_matrix else []
    n = len(cats)
    ok = n >= 1
    return _result("R021", "Price Matrix Category Count", "WARNING", ok,
                   "≥ 1", str(n),
                   f"Found {n} price categories")


def check_narrative_exists(report: dict) -> dict:
    """R022: Stage 11 must have non-empty award_narrative."""
    narrative = (report.get("award_narrative") or "").strip()
    ok = len(narrative) > 20
    return _result("R022", "Award Narrative Present", "WARNING", ok,
                   "Non-empty narrative (>20 chars)", f"{len(narrative)} chars",
                   f"Narrative has {len(narrative)} characters")


def check_next_steps_exist(report: dict) -> dict:
    """R023: Stage 11 must have non-empty next_steps list."""
    steps = report.get("next_steps", []) if report else []
    ok = len(steps) >= 1
    return _result("R023", "Next Steps Present", "WARNING", ok,
                   "≥ 1 step", str(len(steps)),
                   f"Found {len(steps)} next steps")


def check_hitl_stamps(s9_data: dict, s10_data: dict, s11_data: dict) -> dict:
    """R024: All HITL gates must be stamped (not None)."""
    missing = []
    for label, data in [("Stage 9", s9_data), ("Stage 10", s10_data), ("Stage 11", s11_data)]:
        hitl = data.get("hitl_decision") if data else None
        if hitl is None:
            missing.append(label)
    ok = len(missing) == 0
    return _result("R024", "HITL Gates Stamped", "WARNING", ok,
                   "All stamped", f"Missing: {', '.join(missing) or 'none'}",
                   f"{'All HITL gates stamped' if ok else f'Missing HITL stamps: {missing}'}")


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 4: FINANCIAL INTEGRITY (R030–R033)
# ─────────────────────────────────────────────────────────────────────────────

def check_bid_within_budget(total_bid_inr: float, budget_ceiling_inr: float) -> dict:
    """R030: Total bid must not exceed budget ceiling."""
    ok = total_bid_inr <= budget_ceiling_inr * 1.001  # tiny tolerance
    return _result("R030", "Bid Within Budget Ceiling", "CRITICAL", ok,
                   f"≤ {budget_ceiling_inr/1e7:.2f} Cr",
                   f"{total_bid_inr/1e7:.2f} Cr",
                   f"Bid Rs. {total_bid_inr/1e7:.2f} Cr vs budget Rs. {budget_ceiling_inr/1e7:.2f} Cr")


def check_category_sum(categories: list, total_bid_inr: float, tol_pct: float = 1.0) -> dict:
    """R031: Category amounts should sum close to total bid (±1%)."""
    if not categories:
        return _result("R031", "Category Sum vs Total Bid", "WARNING", True,
                       "N/A", "N/A", "No categories to validate")
    cat_sum = sum(c.get("bid_amount_inr", 0) for c in categories)
    if total_bid_inr == 0:
        ok = cat_sum == 0
    else:
        diff_pct = abs(cat_sum - total_bid_inr) / total_bid_inr * 100
        ok = diff_pct <= tol_pct
    return _result("R031", "Category Sum vs Total Bid", "WARNING", ok,
                   f"~{total_bid_inr/1e7:.2f} Cr (±{tol_pct}%)",
                   f"{cat_sum/1e7:.2f} Cr",
                   f"Category sum = {cat_sum/1e7:.2f} Cr, total bid = {total_bid_inr/1e7:.2f} Cr")


def check_budget_utilization_calc(total_bid_inr: float, budget_ceiling_inr: float,
                                  claimed_pct: float, tol: float = 0.5) -> dict:
    """R032: Budget utilization % calculation is correct."""
    if budget_ceiling_inr <= 0:
        return _result("R032", "Budget Utilization Calc", "WARNING", False,
                       ">0", "0", "Budget ceiling is zero/negative")
    expected_pct = round((total_bid_inr / budget_ceiling_inr) * 100, 1)
    ok = abs(expected_pct - claimed_pct) <= tol
    return _result("R032", "Budget Utilization Calculation", "WARNING", ok,
                   f"{expected_pct}%", f"{claimed_pct}%",
                   f"Computed {expected_pct}%, claimed {claimed_pct}%")


def check_savings_calc(budget_ceiling_inr: float, total_bid_inr: float,
                       claimed_savings_inr: float, tol: float = 100_000) -> dict:
    """R033: Savings = budget_ceiling - total_bid (≥0)."""
    expected = max(0, budget_ceiling_inr - total_bid_inr)
    ok = abs(expected - claimed_savings_inr) <= tol
    return _result("R033", "Savings Calculation", "WARNING", ok,
                   f"Rs. {expected/1e7:.2f} Cr", f"Rs. {claimed_savings_inr/1e7:.2f} Cr",
                   f"Expected savings {expected/1e7:.2f} Cr, claimed {claimed_savings_inr/1e7:.2f} Cr")


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 5: CROSS-STAGE CONSISTENCY (R040–R042)
# ─────────────────────────────────────────────────────────────────────────────

def check_tender_id_consistency(tender_id: str, *stage_datas: dict) -> dict:
    """R040: tender_id is consistent across all stage outputs."""
    mismatches = []
    for i, data in enumerate(stage_datas):
        if data and data.get("tender_id") and data["tender_id"] != tender_id:
            mismatches.append(f"stage_data[{i}]={data['tender_id']}")
    ok = len(mismatches) == 0
    return _result("R040", "Tender ID Consistency", "CRITICAL", ok,
                   tender_id,
                   f"Mismatches: {', '.join(mismatches) or 'none'}",
                   f"{'All stage outputs reference same tender_id' if ok else f'Mismatches: {mismatches}'}")


def check_eligibility_decision_gate(eligibility_status: str, award_decision: str) -> dict:
    """R041: NOT_ELIGIBLE → must be REJECT."""
    if eligibility_status != "NOT_ELIGIBLE":
        return _result("R041", "Eligibility→Decision Gate", "CRITICAL", True,
                       "N/A (eligible)", award_decision,
                       "Bidder is ELIGIBLE — no override required")
    ok = award_decision == "REJECT"
    return _result("R041", "Eligibility→Decision Gate", "CRITICAL", ok,
                   "REJECT", award_decision,
                   f"NOT_ELIGIBLE bidder with decision '{award_decision}' (must be REJECT)")


def check_dimension_ids(dimension_scores: list) -> dict:
    """R042: Dimension IDs must match the expected set."""
    if not dimension_scores:
        return _result("R042", "Dimension ID Set", "WARNING", False,
                       str(EXPECTED_DIMENSION_IDS), "empty",
                       "No dimension scores to validate")
    actual_ids = {d.get("id", "") for d in dimension_scores}
    ok = actual_ids == EXPECTED_DIMENSION_IDS
    missing = EXPECTED_DIMENSION_IDS - actual_ids
    extra   = actual_ids - EXPECTED_DIMENSION_IDS
    return _result("R042", "Dimension ID Set", "WARNING", ok,
                   str(EXPECTED_DIMENSION_IDS), str(actual_ids),
                   f"{'IDs match' if ok else f'Missing: {missing}, Extra: {extra}'}")


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 6: DECISION LOGIC (R050–R053)
# ─────────────────────────────────────────────────────────────────────────────

def check_award_requires_70(final_score: float, award_decision: str) -> dict:
    """R050: AWARD requires final_score ≥ 70."""
    if award_decision != "AWARD":
        return _result("R050", "AWARD Requires ≥70", "CRITICAL", True,
                       "N/A", "N/A", f"Decision is '{award_decision}', not AWARD — rule N/A")
    ok = final_score >= AWARD_THRESHOLD
    return _result("R050", "AWARD Requires ≥70", "CRITICAL", ok,
                   f"≥ {AWARD_THRESHOLD}", str(final_score),
                   f"AWARD given with score {final_score}")


def check_reject_conditions(final_score: float, award_decision: str,
                            eligibility_status: str) -> dict:
    """R051: REJECT requires final_score <50 OR NOT_ELIGIBLE."""
    if award_decision != "REJECT":
        return _result("R051", "REJECT Conditions Valid", "CRITICAL", True,
                       "N/A", "N/A", f"Decision is '{award_decision}', not REJECT — rule N/A")
    ok = (final_score < SHORTLIST_THRESHOLD) or (eligibility_status == "NOT_ELIGIBLE")
    return _result("R051", "REJECT Conditions Valid", "CRITICAL", ok,
                   f"score<{SHORTLIST_THRESHOLD} OR NOT_ELIGIBLE",
                   f"score={final_score}, eligibility={eligibility_status}",
                   f"REJECT with score={final_score}, elig={eligibility_status}")


def check_conditional_range(final_score: float, award_decision: str) -> dict:
    """R052: CONDITIONAL_AWARD requires 55 ≤ score < 70."""
    if award_decision != "CONDITIONAL_AWARD":
        return _result("R052", "CONDITIONAL_AWARD Range", "CRITICAL", True,
                       "N/A", "N/A", f"Decision is '{award_decision}' — rule N/A")
    ok = CONDITIONAL_AWARD_THRESHOLD <= final_score < AWARD_THRESHOLD
    return _result("R052", "CONDITIONAL_AWARD Range", "CRITICAL", ok,
                   f"{CONDITIONAL_AWARD_THRESHOLD}–{AWARD_THRESHOLD}",
                   str(final_score),
                   f"CONDITIONAL_AWARD with score {final_score}")


def check_l1_quality_gate(eval_method: str, quality_score: float,
                          award_decision: str) -> dict:
    """R053: L1 method — quality_score < 60 → must be REJECT."""
    if eval_method != "L1":
        return _result("R053", "L1 Quality Gate", "CRITICAL", True,
                       "N/A", "N/A", "Evaluation method is not L1 — rule N/A")
    if quality_score >= 60:
        return _result("R053", "L1 Quality Gate", "CRITICAL", True,
                       "≥ 60", str(quality_score), "L1: quality ≥ 60 — pass")
    ok = award_decision == "REJECT"
    return _result("R053", "L1 Quality Gate", "CRITICAL", ok,
                   "REJECT (quality<60 in L1)", award_decision,
                   f"L1 mode: quality={quality_score}<60, decision={award_decision}")


# ─────────────────────────────────────────────────────────────────────────────
# CATEGORY 7: ANTI-HALLUCINATION (R060–R063)
# ─────────────────────────────────────────────────────────────────────────────

def check_narrative_mentions_project(narrative: str, tender_summary: dict) -> dict:
    """R060: Narrative should reference the project name from tender."""
    if not narrative:
        return _result("R060", "Narrative References Project", "WARNING", False,
                       "references project name", "empty narrative", "No narrative to check")
    title = tender_summary.get("title", "") if tender_summary else ""
    # Check if any significant word (3+ chars) from the title appears in the narrative
    if not title:
        return _result("R060", "Narrative References Project", "INFO", True,
                       "N/A", "N/A", "No tender title to cross-check")
    title_words = [w for w in title.split() if len(w) >= 3]
    matched = sum(1 for w in title_words if w.lower() in narrative.lower())
    ok = matched >= min(2, len(title_words))  # at least 2 significant words
    return _result("R060", "Narrative References Project", "WARNING", ok,
                   f"≥2 keywords from '{title[:40]}'",
                   f"{matched} of {len(title_words)} matched",
                   f"Narrative mentions {matched}/{len(title_words)} title keywords")


def check_narrative_score_match(narrative: str, final_score: float) -> dict:
    """R061: Narrative's mentioned score should match actual final score."""
    if not narrative:
        return _result("R061", "Narrative Score Accuracy", "WARNING", False,
                       str(final_score), "N/A", "No narrative to check")
    score_str = str(final_score)
    # Also check with 1-decimal: "91.6" or "91.60"
    ok = score_str in narrative or str(round(final_score, 1)) in narrative
    return _result("R061", "Narrative Score Accuracy", "WARNING", ok,
                   f"contains '{score_str}'",
                   "found" if ok else "not found",
                   f"Narrative {'contains' if ok else 'does NOT contain'} final score {score_str}")


def check_narrative_decision_match(narrative: str, award_decision: str) -> dict:
    """R062: Narrative's decision should match actual award_decision."""
    if not narrative:
        return _result("R062", "Narrative Decision Accuracy", "WARNING", False,
                       award_decision, "N/A", "No narrative to check")
    # Check if the decision keyword appears (case-insensitive)
    decision_word = award_decision.replace("_", " ").lower()
    ok = decision_word in narrative.lower() or award_decision.lower() in narrative.lower()
    return _result("R062", "Narrative Decision Accuracy", "WARNING", ok,
                   f"mentions '{award_decision}'",
                   "found" if ok else "not found",
                   f"Narrative {'references' if ok else 'does NOT reference'} decision '{award_decision}'")


def check_narrative_budget_match(narrative: str, total_bid_cr: float) -> dict:
    """R063: Narrative's budget figures should match actual data."""
    if not narrative:
        return _result("R063", "Narrative Budget Accuracy", "WARNING", False,
                       str(total_bid_cr), "N/A", "No narrative to check")
    bid_str = str(total_bid_cr)
    ok = bid_str in narrative
    return _result("R063", "Narrative Budget Accuracy", "INFO", ok,
                   f"contains '{bid_str}'",
                   "found" if ok else "not found",
                   f"Narrative {'contains' if ok else 'omits'} bid amount Rs. {bid_str} Cr")


# ─────────────────────────────────────────────────────────────────────────────
# MASTER RUNNER
# ─────────────────────────────────────────────────────────────────────────────

def run_all_rules(
    tender_id:             str,
    stage9_scorecard:      dict,
    stage10_scorecard:     dict,
    stage11_report:        dict,
    stage8_report:         dict,
    tender_summary:        dict,
) -> list[dict]:
    """
    Execute all guardrail rules and return a list of result dicts.

    Args:
        tender_id:         The tender ID
        stage9_scorecard:  The Stage 9 technical scorecard JSON
        stage10_scorecard: The Stage 10 financial scorecard JSON
        stage11_report:    The Stage 11 decision report JSON
        stage8_report:     The Stage 8 eligibility report JSON
        tender_summary:    The tender summary (from Stage 5 or Stage 1)

    Returns:
        list[dict]: Each entry has rule_id, name, severity, passed, expected, actual, message
    """
    results = []

    # ── Extract values ────────────────────────────────────────────────────────
    # Stage 9
    s9_quality       = float(stage9_scorecard.get("quality_score", 0))
    s9_quality_contrib = float(stage9_scorecard.get("qcbs_quality_contribution", 0))
    s9_dims          = stage9_scorecard.get("dimension_scores", [])

    # Stage 10
    s10_financial      = float(stage10_scorecard.get("financial_score", 0))
    s10_fin_contrib    = float(stage10_scorecard.get("qcbs_financial_contribution", 0))
    pm                 = stage10_scorecard.get("price_matrix", {})
    s10_total_bid      = float(stage10_scorecard.get("total_bid_inr", 0))
    s10_budget_ceil_cr = float(stage10_scorecard.get("budget_ceiling_cr", 25.0))
    s10_budget_ceil    = s10_budget_ceil_cr * 1e7
    s10_budget_pct     = float(stage10_scorecard.get("budget_utilization_pct", 0))
    s10_savings_cr     = float(stage10_scorecard.get("savings_cr", 0))

    # Stage 11
    s11_quality_score  = float(stage11_report.get("quality_score", 0))
    s11_financial_score = float(stage11_report.get("financial_score", 0))
    s11_quality_contrib = float(stage11_report.get("quality_contribution", 0))
    s11_fin_contrib    = float(stage11_report.get("financial_contribution", 0))
    s11_final_score    = float(stage11_report.get("final_qcbs_score", 0))
    s11_award_decision = stage11_report.get("award_decision", "")
    s11_eligibility    = stage11_report.get("eligibility_status", "ELIGIBLE")
    s11_eval_method    = stage11_report.get("evaluation_method", "QCBS")
    s11_narrative      = stage11_report.get("award_narrative", "")

    # Stage 8
    s8_eligibility     = stage8_report.get("overall_status",
                            stage8_report.get("eligibility_status", "ELIGIBLE"))

    total_bid_cr       = round(s10_total_bid / 1e7, 2)

    # ── 1. QCBS Arithmetic (R001–R005) ────────────────────────────────────────
    results.append(check_quality_contribution(s9_quality, s9_quality_contrib))
    results.append(check_financial_contribution(s10_financial, s10_fin_contrib))
    results.append(check_final_qcbs(s11_quality_contrib, s11_fin_contrib, s11_final_score))
    results.append(check_score_range("quality_score",   s9_quality,    "R004a"))
    results.append(check_score_range("financial_score", s10_financial, "R004b"))
    results.append(check_score_range("final_qcbs_score", s11_final_score, "R004c"))

    for dim in s9_dims:
        dim_id   = dim.get("id", "unknown")
        awarded  = float(dim.get("awarded_score", 0))
        max_score = float(dim.get("max_score", DIMENSION_MAX_SCORES.get(dim_id, 25)))
        results.append(check_dimension_max(dim_id, awarded, max_score))

    # ── 2. Score Consistency (R010–R013) ──────────────────────────────────────
    results.append(check_quality_score_consistency(s9_quality, s11_quality_score))
    results.append(check_financial_score_consistency(s10_financial, s11_financial_score))
    results.append(check_eligibility_consistency(s8_eligibility, s11_eligibility))
    results.append(check_award_vs_threshold(s11_final_score, s11_award_decision, s11_eligibility))

    # ── 3. Missing Data (R020–R024) ───────────────────────────────────────────
    results.append(check_dimension_count(s9_dims))
    results.append(check_price_matrix_categories(pm))
    results.append(check_narrative_exists(stage11_report))
    results.append(check_next_steps_exist(stage11_report))
    results.append(check_hitl_stamps(stage9_scorecard, stage10_scorecard, stage11_report))

    # ── 4. Financial Integrity (R030–R033) ────────────────────────────────────
    results.append(check_bid_within_budget(s10_total_bid, s10_budget_ceil))
    results.append(check_category_sum(
        pm.get("categories", []), s10_total_bid
    ))
    results.append(check_budget_utilization_calc(s10_total_bid, s10_budget_ceil, s10_budget_pct))
    results.append(check_savings_calc(s10_budget_ceil, s10_total_bid, s10_savings_cr * 1e7))

    # ── 5. Cross-Stage Consistency (R040–R042) ────────────────────────────────
    results.append(check_tender_id_consistency(
        tender_id, stage9_scorecard, stage10_scorecard, stage11_report
    ))
    results.append(check_eligibility_decision_gate(s11_eligibility, s11_award_decision))
    results.append(check_dimension_ids(s9_dims))

    # ── 6. Decision Logic (R050–R053) ─────────────────────────────────────────
    results.append(check_award_requires_70(s11_final_score, s11_award_decision))
    results.append(check_reject_conditions(s11_final_score, s11_award_decision, s11_eligibility))
    results.append(check_conditional_range(s11_final_score, s11_award_decision))
    results.append(check_l1_quality_gate(s11_eval_method, s9_quality, s11_award_decision))

    # ── 7. Anti-Hallucination (R060–R063) ─────────────────────────────────────
    results.append(check_narrative_mentions_project(s11_narrative, tender_summary))
    results.append(check_narrative_score_match(s11_narrative, s11_final_score))
    results.append(check_narrative_decision_match(s11_narrative, s11_award_decision))
    results.append(check_narrative_budget_match(s11_narrative, total_bid_cr))

    logger.info(f"[Rules] Executed {len(results)} rules | "
                f"Passed: {sum(1 for r in results if r['passed'])} | "
                f"Failed: {sum(1 for r in results if not r['passed'])}")

    return results
