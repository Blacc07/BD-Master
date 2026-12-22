"""Explainable evidence score; scoring never overrides hard qualification gates."""
from bd_master.models import DecisionStatus, Opportunity


def score_opportunity(opportunity: Opportunity) -> float:
    if not opportunity.evidence:
        opportunity.score = 0.0
        return opportunity.score
    # Average evidence confidence with a small breadth bonus, capped at 1.
    confidence = sum(e.confidence for e in opportunity.evidence) / len(opportunity.evidence)
    breadth_bonus = min(0.15, max(0, len({e.source_url for e in opportunity.evidence}) - 1) * 0.05)
    opportunity.score = round(min(1.0, confidence + breadth_bonus), 3)
    if opportunity.status != DecisionStatus.QUALIFIED:
        # Scores are informative only; never promote a failed or unreviewed record.
        opportunity.reasons.append("Score is informational and does not bypass qualification")
    return opportunity.score
