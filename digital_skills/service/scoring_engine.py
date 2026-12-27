"""
digital_skills/service/scoring_engine.py
========================================
Pure hybrid scoring engine for digital workers and digital gigs —
no I/O, no database, no ML inference.

Mirrors jobs/service/scoring_engine.py with weights and signals tailored
to digital freelance/project matching.

Hybrid scoring formula
──────────────────────
  final_score = clamp(
      TEXT_WEIGHT         × text_score
    + SKILL_WEIGHT        × skill_score
    + LOCATION_WEIGHT     × location_score
    + EXPERIENCE_WEIGHT   × experience_score
    + RATING_WEIGHT       × rating_score
    + VERIFICATION_WEIGHT × verification_bonus
  , 0.0, 1.0)
"""

from dataclasses import dataclass, field
from typing import FrozenSet, Optional


# ── Weights (must sum to 1.0) ────────────────────────────────────────────────

TEXT_WEIGHT         = 0.50
SKILL_WEIGHT        = 0.15
LOCATION_WEIGHT     = 0.15
EXPERIENCE_WEIGHT   = 0.10
RATING_WEIGHT       = 0.05
VERIFICATION_WEIGHT = 0.05

assert abs(
    TEXT_WEIGHT + SKILL_WEIGHT + LOCATION_WEIGHT
    + EXPERIENCE_WEIGHT + RATING_WEIGHT + VERIFICATION_WEIGHT - 1.0
) < 1e-9, 'Digital scoring weights must sum to 1.0'


# Base seniority curve indexed by worker experience level
_EXPERIENCE_BUDGET_MATRIX = {
    # budget tier: entry | mid | experienced | expert
    'small': {
        'entry':       0.95,
        'mid':         0.90,
        'experienced': 0.80,
        'expert':      0.75,
    },
    'medium': {
        'entry':       0.65,
        'mid':         0.95,
        'experienced': 0.95,
        'expert':      0.90,
    },
    'large': {
        'entry':       0.40,
        'mid':         0.75,
        'experienced': 1.00,
        'expert':      1.00,
    },
    'neutral': {
        'entry':       0.70,
        'mid':         0.85,
        'experienced': 0.95,
        'expert':      1.00,
    },
}


@dataclass
class DigitalScoringInputs:
    """All pre-fetched inputs required to score one (digital worker, gig) pair."""
    text_similarity: float
    worker_category_id: Optional[str] = None
    gig_category_id: Optional[str] = None
    worker_subskill_ids: FrozenSet[str] = field(default_factory=frozenset)
    gig_required_subskill_ids: FrozenSet[str] = field(default_factory=frozenset)
    work_type: str = 'remote'           # 'remote' | 'onsite' | 'hybrid'
    worker_remote_ok: bool = True
    worker_state: str = ''
    gig_state: str = ''
    worker_experience_level: str = 'entry'
    gig_budget_max: Optional[float] = None
    gig_budget_type: str = 'fixed'
    avg_rating: Optional[float] = None
    is_verified: bool = False


@dataclass
class DigitalHybridScoreResult:
    """Final weighted score and each constituent component in [0.0, 1.0]."""
    score:              float
    text_score:         float
    skill_score:        float
    location_score:     float
    experience_score:   float
    rating_score:       float
    verification_bonus: float


def score_skills(
    worker_category_id: Optional[str],
    gig_category_id: Optional[str],
    worker_subskill_ids: FrozenSet[str],
    gig_required_subskill_ids: FrozenSet[str],
) -> float:
    """
    Combine category alignment and required sub-skill overlap into [0.0, 1.0].
    Unset gig category receives a neutral 0.5 category component so untagged
    listings are not unfairly penalised.
    """
    if worker_category_id and gig_category_id:
        cat_score = 1.0 if str(worker_category_id) == str(gig_category_id) else 0.0
    else:
        cat_score = 0.5

    if not gig_required_subskill_ids:
        return cat_score

    overlap = len(worker_subskill_ids & gig_required_subskill_ids) / len(gig_required_subskill_ids)
    return 0.5 * cat_score + 0.5 * overlap


def score_location(
    work_type: str,
    worker_remote_ok: bool,
    worker_state: str,
    gig_state: str,
) -> float:
    """
    Score remote/hybrid/onsite compatibility and Nigerian state match.
    """
    wt = (work_type or 'remote').lower()
    same_state = bool(
        worker_state and gig_state and worker_state.lower() == gig_state.lower()
    )

    if wt == 'remote':
        return 1.0 if worker_remote_ok else 0.5

    if wt == 'hybrid':
        if same_state:
            return 1.0
        if worker_remote_ok:
            return 0.7
        return 0.6 if not gig_state else 0.2

    # Onsite
    if same_state:
        return 1.0
    return 0.5 if not gig_state else 0.0


def score_experience(
    worker_experience_level: str,
    gig_budget_max: Optional[float],
    gig_budget_type: str = 'fixed',
) -> float:
    """
    Estimate seniority fit from worker level and fixed-project budget tier.
    Hourly or unspecified budgets use a neutral curve rewarding higher expertise.
    """
    level = (worker_experience_level or 'entry').lower()
    tier = 'neutral'
    if gig_budget_max is not None and (gig_budget_type or 'fixed').lower() == 'fixed':
        amt = float(gig_budget_max)
        if amt < 50_000:
            tier = 'small'
        elif amt < 250_000:
            tier = 'medium'
        else:
            tier = 'large'

    row = _EXPERIENCE_BUDGET_MATRIX[tier]
    return row.get(level, 0.70)


def score_rating(avg_rating: Optional[float]) -> float:
    """Normalise 1–5 star rating to [0, 1]; unrated workers get neutral 0.5."""
    if avg_rating is None:
        return 0.5
    clamped = max(1.0, min(5.0, float(avg_rating)))
    return (clamped - 1.0) / 4.0


def score_verification(is_verified: bool) -> float:
    """Return 1.0 if worker is verified (admin or NIN), 0.0 otherwise."""
    return 1.0 if is_verified else 0.0


def compute_digital_hybrid_score(inputs: DigitalScoringInputs) -> DigitalHybridScoreResult:
    """Compute the final weighted hybrid score and all component scores."""
    text_s = max(0.0, min(1.0, float(inputs.text_similarity)))
    skill_s = score_skills(
        inputs.worker_category_id,
        inputs.gig_category_id,
        inputs.worker_subskill_ids,
        inputs.gig_required_subskill_ids,
    )
    loc_s = score_location(
        inputs.work_type,
        inputs.worker_remote_ok,
        inputs.worker_state,
        inputs.gig_state,
    )
    exp_s = score_experience(
        inputs.worker_experience_level,
        inputs.gig_budget_max,
        inputs.gig_budget_type,
    )
    rat_s = score_rating(inputs.avg_rating)
    ver_s = score_verification(inputs.is_verified)

    final = (
        TEXT_WEIGHT * text_s
        + SKILL_WEIGHT * skill_s
        + LOCATION_WEIGHT * loc_s
        + EXPERIENCE_WEIGHT * exp_s
        + RATING_WEIGHT * rat_s
        + VERIFICATION_WEIGHT * ver_s
    )
    final = round(max(0.0, min(1.0, final)), 6)

    return DigitalHybridScoreResult(
        score=final,
        text_score=round(text_s, 6),
        skill_score=round(skill_s, 6),
        location_score=round(loc_s, 6),
        experience_score=round(exp_s, 6),
        rating_score=round(rat_s, 6),
        verification_bonus=round(ver_s, 6),
    )
