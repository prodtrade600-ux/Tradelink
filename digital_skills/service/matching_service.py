"""
digital_skills/service/matching_service.py
==========================================
Hybrid AI matching service for DigitalWorkerProfile ↔ DigitalGig.

Mirrors jobs/service/matching_service.py:
  - Uses the shared `text_encoder` singleton from jobs/service/text_encoder.py
    (BAAI/bge-base-en-v1.5, 768-dim) — no duplicate model instance in RAM.
  - Uses Tier 1 pgvector similarity in PostgreSQL when available, falling back
    transparently to Tier 2 vectorised NumPy cosine similarity locally.
  - Combines semantic text similarity with category/sub-skill alignment,
    remote/hybrid/onsite & state fit, experience, reviews, and verification via
    digital_skills/service/scoring_engine.py.
  - Bulk-upserts DigitalMatchScore rows with is_applied sync.
"""

import logging
from typing import Dict, FrozenSet, Iterable, List, Optional, Tuple

from django.db import transaction
from django.db.models import Avg, Q
from django.utils import timezone

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
#  TEXT BUILDERS  (delegate to model helpers)
# ──────────────────────────────────────────────────────────────────────────────

def _build_worker_text(profile) -> str:
    """Build sentence-transformer input text for a DigitalWorkerProfile."""
    return profile.get_ai_input_text()


def _build_gig_text(gig) -> str:
    """Build sentence-transformer input text for a DigitalGig."""
    return gig.get_ai_input_text()


# ──────────────────────────────────────────────────────────────────────────────
#  EMBEDDING COMPUTATION
# ──────────────────────────────────────────────────────────────────────────────

def compute_digital_worker_embedding(worker_id: str) -> bool:
    """
    Encode a DigitalWorkerProfile's text with the shared text_encoder (768-dim)
    and persist it to DigitalWorkerProfile.text_embedding.
    """
    from digital_skills.models import DigitalWorkerProfile
    from jobs.service.text_encoder import text_encoder

    try:
        profile = (
            DigitalWorkerProfile.objects
            .select_related('primary_category')
            .prefetch_related('sub_skills')
            .get(pk=worker_id)
        )
    except DigitalWorkerProfile.DoesNotExist:
        logger.warning('compute_digital_worker_embedding: Worker %s not found.', worker_id)
        return False

    text = _build_worker_text(profile)
    if not text.strip():
        logger.info('compute_digital_worker_embedding: Worker %s has no text — skipping.', worker_id)
        return False

    try:
        embedding = text_encoder.encode(text)
        DigitalWorkerProfile.objects.filter(pk=worker_id).update(
            text_embedding=embedding,
            text_embedding_updated=timezone.now(),
        )
        logger.info('Digital worker embedding updated: %s (dim=%d)', worker_id, len(embedding))
        return True
    except Exception as exc:
        logger.exception('compute_digital_worker_embedding failed for %s: %s', worker_id, exc)
        return False


def compute_digital_gig_embedding(gig_id: str) -> bool:
    """
    Encode a DigitalGig's text with the shared text_encoder (768-dim)
    and persist it to DigitalGig.text_embedding.
    """
    from digital_skills.models import DigitalGig
    from jobs.service.text_encoder import text_encoder

    try:
        gig = (
            DigitalGig.objects
            .select_related('category')
            .prefetch_related('required_sub_skills')
            .get(pk=gig_id)
        )
    except DigitalGig.DoesNotExist:
        logger.warning('compute_digital_gig_embedding: Gig %s not found.', gig_id)
        return False

    text = _build_gig_text(gig)
    if not text.strip():
        logger.info('compute_digital_gig_embedding: Gig %s has no text — skipping.', gig_id)
        return False

    try:
        embedding = text_encoder.encode(text)
        DigitalGig.objects.filter(pk=gig_id).update(
            text_embedding=embedding,
            text_embedding_updated=timezone.now(),
        )
        logger.info('Digital gig embedding updated: %s (dim=%d)', gig_id, len(embedding))
        return True
    except Exception as exc:
        logger.exception('compute_digital_gig_embedding failed for %s: %s', gig_id, exc)
        return False


def recompute_profile_completion(worker_id: str) -> int:
    """Recompute and persist DigitalWorkerProfile.profile_completion (0–100)."""
    from digital_skills.models import DigitalWorkerProfile

    try:
        profile = DigitalWorkerProfile.objects.get(pk=worker_id)
    except DigitalWorkerProfile.DoesNotExist:
        return 0

    new_score = profile.compute_completion()
    if new_score != profile.profile_completion:
        DigitalWorkerProfile.objects.filter(pk=worker_id).update(profile_completion=new_score)
    return new_score


# ──────────────────────────────────────────────────────────────────────────────
#  INTERNAL QUERY HELPERS (no N+1)
# ──────────────────────────────────────────────────────────────────────────────

def _get_digital_worker_avg_ratings(worker_ids: List[str]) -> Dict[str, Optional[float]]:
    """Return {worker_id: avg_rating} for public reviews; None if no reviews."""
    from digital_skills.models import DigitalWorkerReview

    result: Dict[str, Optional[float]] = {wid: None for wid in worker_ids}
    if not worker_ids:
        return result

    rows = (
        DigitalWorkerReview.objects
        .filter(worker_id__in=worker_ids, is_public=True)
        .values('worker_id')
        .annotate(avg=Avg('rating'))
    )
    for row in rows:
        result[str(row['worker_id'])] = row['avg']
    return result


def _get_worker_subskill_map(worker_ids: List[str]) -> Dict[str, FrozenSet[str]]:
    """Return {worker_id: frozenset(sub_skill_id)} in one query."""
    from digital_skills.models import DigitalWorkerSubSkill

    mapping: Dict[str, set] = {wid: set() for wid in worker_ids}
    if not worker_ids:
        return {}

    for wid, sid in DigitalWorkerSubSkill.objects.filter(
        worker_id__in=worker_ids
    ).values_list('worker_id', 'sub_skill_id'):
        mapping.setdefault(str(wid), set()).add(str(sid))

    return {wid: frozenset(sids) for wid, sids in mapping.items()}


def _get_gig_subskill_map(gig_ids: List[str]) -> Dict[str, FrozenSet[str]]:
    """Return {gig_id: frozenset(sub_skill_id)} in one query."""
    from digital_skills.models import DigitalGig

    mapping: Dict[str, set] = {gid: set() for gid in gig_ids}
    if not gig_ids:
        return {}

    through = DigitalGig.required_sub_skills.through
    for gid, sid in through.objects.filter(
        digitalgig_id__in=gig_ids
    ).values_list('digitalgig_id', 'digitalsubskill_id'):
        mapping.setdefault(str(gid), set()).add(str(sid))

    return {gid: frozenset(sids) for gid, sids in mapping.items()}


def _get_nin_verified_user_ids(user_ids: List[str]) -> FrozenSet[str]:
    """Return set of user_ids with verified NIN as a fallback trust signal."""
    if not user_ids:
        return frozenset()
    try:
        from verification.models import VerificationProfile
        return frozenset(
            str(uid)
            for uid in VerificationProfile.objects.filter(
                user_id__in=user_ids, nin_verified=True
            ).values_list('user_id', flat=True)
        )
    except Exception:
        return frozenset()


def _compute_text_similarities(
    qs,
    query_vec: List[float],
    candidate_rows: List[dict],
) -> List[float]:
    """Compute text cosine similarity using pgvector when available, else NumPy."""
    from jobs.service.pgvector_utils import pgvector_batch_text_scores
    from jobs.service.text_encoder import text_encoder

    candidate_ids = [str(row['id']) for row in candidate_rows]
    pgv_scores = pgvector_batch_text_scores(
        qs=qs, field='text_embedding', dim=768, query_vec=query_vec,
    )
    if pgv_scores is not None:
        return [pgv_scores.get(cid, 0.0) for cid in candidate_ids]

    embeddings = [row['text_embedding'] for row in candidate_rows]
    raw_scores = text_encoder.batch_cosine_similarity(query_vec, embeddings)
    return [float(s) for s in raw_scores]


def _upsert_match_scores(
    filter_kwargs: dict,
    key_field: str,
    rows_to_persist: Iterable[Tuple[str, object, bool]],
) -> int:
    """
    Shared transactional bulk upsert for DigitalMatchScore.

    Args:
        filter_kwargs: e.g. {'worker_id': worker_id, 'gig_id__in': gig_ids}
        key_field:     'gig_id' or 'worker_id' (matching the anchor opposite)
        rows_to_persist: iterable of (other_id, DigitalHybridScoreResult, is_applied)
    """
    from digital_skills.models import DigitalMatchScore

    anchor_kwargs = {
        k: v for k, v in filter_kwargs.items() if not k.endswith('__in')
    }
    created_count = 0
    now = timezone.now()

    with transaction.atomic():
        existing = {
            str(getattr(m, key_field)): m
            for m in DigitalMatchScore.objects.filter(**filter_kwargs)
        }
        to_create, to_update = [], []

        for other_id, res, is_applied in rows_to_persist:
            if other_id in existing:
                m = existing[other_id]
                m.score              = res.score
                m.text_score         = res.text_score
                m.skill_score        = res.skill_score
                m.location_score     = res.location_score
                m.experience_score   = res.experience_score
                m.rating_score       = res.rating_score
                m.verification_bonus = res.verification_bonus
                m.is_applied         = is_applied
                m.computed_at        = now
                to_update.append(m)
            else:
                kwargs = {
                    **anchor_kwargs,
                    key_field:          other_id,
                    'score':              res.score,
                    'text_score':         res.text_score,
                    'skill_score':        res.skill_score,
                    'location_score':     res.location_score,
                    'experience_score':   res.experience_score,
                    'rating_score':       res.rating_score,
                    'verification_bonus': res.verification_bonus,
                    'is_applied':         is_applied,
                    'computed_at':        now,
                }
                to_create.append(DigitalMatchScore(**kwargs))

        if to_create:
            DigitalMatchScore.objects.bulk_create(to_create, ignore_conflicts=True)
            created_count = len(to_create)
        if to_update:
            DigitalMatchScore.objects.bulk_update(to_update, [
                'score', 'text_score', 'skill_score', 'location_score',
                'experience_score', 'rating_score', 'verification_bonus',
                'is_applied', 'computed_at',
            ])

    return created_count + len(to_update)


# ──────────────────────────────────────────────────────────────────────────────
#  MATCH COMPUTATION  (worker-anchored & gig-anchored)
# ──────────────────────────────────────────────────────────────────────────────

def compute_digital_matches_for_worker(worker_id: str) -> int:
    """
    Compute hybrid DigitalMatchScore rows between a digital worker and all
    active embedded gigs. Returns number of rows written.
    """
    from digital_skills.models import (
        DigitalApplication,
        DigitalGig,
        DigitalWorkerProfile,
        DigitalWorkerReview,
    )
    from digital_skills.service.scoring_engine import (
        DigitalScoringInputs,
        compute_digital_hybrid_score,
    )

    try:
        worker = (
            DigitalWorkerProfile.objects
            .select_related('primary_category', 'user')
            .prefetch_related('sub_skills')
            .get(pk=worker_id)
        )
    except DigitalWorkerProfile.DoesNotExist:
        logger.warning('compute_digital_matches_for_worker: Worker %s not found.', worker_id)
        return 0

    if not worker.text_embedding:
        logger.warning(
            'compute_digital_matches_for_worker: Worker %s has no text_embedding.', worker_id
        )
        return 0

    active_qs = DigitalGig.objects.filter(
        status=DigitalGig.Status.ACTIVE,
        text_embedding__isnull=False,
    )
    gigs = list(active_qs.values(
        'id', 'text_embedding', 'category_id',
        'work_type', 'state', 'budget_max', 'budget_type',
    ))
    if not gigs:
        logger.info('compute_digital_matches_for_worker: No embedded active gigs.')
        return 0

    gig_ids = [str(g['id']) for g in gigs]
    text_scores = _compute_text_similarities(active_qs, worker.text_embedding, gigs)
    gig_subskills_map = _get_gig_subskill_map(gig_ids)
    worker_subskill_ids = frozenset(
        str(sid) for sid in worker.sub_skills.values_list('id', flat=True)
    )

    avg_rating = (
        DigitalWorkerReview.objects
        .filter(worker=worker, is_public=True)
        .aggregate(avg=Avg('rating'))
        .get('avg')
    )
    is_verified = worker.is_verified or (str(worker.user_id) in _get_nin_verified_user_ids([str(worker.user_id)]))

    applied_gig_ids = frozenset(
        str(gid)
        for gid in DigitalApplication.objects
        .filter(worker=worker)
        .exclude(status=DigitalApplication.Status.WITHDRAWN)
        .values_list('gig_id', flat=True)
    )

    score_rows = []
    for gig_data, text_score in zip(gigs, text_scores):
        gid = str(gig_data['id'])
        inputs = DigitalScoringInputs(
            text_similarity=text_score,
            worker_category_id=str(worker.primary_category_id) if worker.primary_category_id else None,
            gig_category_id=str(gig_data['category_id']) if gig_data['category_id'] else None,
            worker_subskill_ids=worker_subskill_ids,
            gig_required_subskill_ids=gig_subskills_map.get(gid, frozenset()),
            work_type=gig_data['work_type'] or 'remote',
            worker_remote_ok=worker.remote_ok,
            worker_state=worker.state or '',
            gig_state=gig_data['state'] or '',
            worker_experience_level=worker.experience_level or 'entry',
            gig_budget_max=float(gig_data['budget_max']) if gig_data['budget_max'] is not None else None,
            gig_budget_type=gig_data['budget_type'] or 'fixed',
            avg_rating=avg_rating,
            is_verified=is_verified,
        )
        res = compute_digital_hybrid_score(inputs)
        score_rows.append((gid, res, gid in applied_gig_ids))

    total = _upsert_match_scores(
        filter_kwargs={'worker_id': worker_id, 'gig_id__in': gig_ids},
        key_field='gig_id',
        rows_to_persist=score_rows,
    )
    logger.info(
        'compute_digital_matches_for_worker: %d rows written for worker %s.',
        total, worker_id,
    )
    return total


def compute_digital_matches_for_gig(gig_id: str) -> int:
    """
    Compute hybrid DigitalMatchScore rows between an active gig and all
    embedded digital workers. Returns number of rows written.
    """
    from digital_skills.models import (
        DigitalApplication,
        DigitalGig,
        DigitalWorkerProfile,
    )
    from digital_skills.service.scoring_engine import (
        DigitalScoringInputs,
        compute_digital_hybrid_score,
    )

    try:
        gig = (
            DigitalGig.objects
            .select_related('category')
            .prefetch_related('required_sub_skills')
            .get(pk=gig_id)
        )
    except DigitalGig.DoesNotExist:
        logger.warning('compute_digital_matches_for_gig: Gig %s not found.', gig_id)
        return 0

    if not gig.text_embedding:
        logger.warning('compute_digital_matches_for_gig: Gig %s has no text_embedding.', gig_id)
        return 0

    worker_qs = DigitalWorkerProfile.objects.filter(text_embedding__isnull=False)
    workers = list(worker_qs.values(
        'id', 'user_id', 'text_embedding', 'primary_category_id',
        'state', 'remote_ok', 'experience_level', 'is_verified',
    ))
    if not workers:
        logger.info('compute_digital_matches_for_gig: No embedded digital workers.')
        return 0

    worker_ids = [str(w['id']) for w in workers]
    user_ids = [str(w['user_id']) for w in workers]

    text_scores = _compute_text_similarities(worker_qs, gig.text_embedding, workers)
    worker_subskills_map = _get_worker_subskill_map(worker_ids)
    gig_subskill_ids = frozenset(
        str(sid) for sid in gig.required_sub_skills.values_list('id', flat=True)
    )
    rating_map = _get_digital_worker_avg_ratings(worker_ids)
    nin_verified_users = _get_nin_verified_user_ids(user_ids)

    applied_worker_ids = frozenset(
        str(wid)
        for wid in DigitalApplication.objects
        .filter(gig=gig)
        .exclude(status=DigitalApplication.Status.WITHDRAWN)
        .values_list('worker_id', flat=True)
    )

    score_rows = []
    for w_data, text_score in zip(workers, text_scores):
        wid = str(w_data['id'])
        uid = str(w_data['user_id'])
        is_verified = bool(w_data['is_verified']) or (uid in nin_verified_users)

        inputs = DigitalScoringInputs(
            text_similarity=text_score,
            worker_category_id=str(w_data['primary_category_id']) if w_data['primary_category_id'] else None,
            gig_category_id=str(gig.category_id) if gig.category_id else None,
            worker_subskill_ids=worker_subskills_map.get(wid, frozenset()),
            gig_required_subskill_ids=gig_subskill_ids,
            work_type=gig.work_type or 'remote',
            worker_remote_ok=bool(w_data['remote_ok']),
            worker_state=w_data['state'] or '',
            gig_state=gig.state or '',
            worker_experience_level=w_data['experience_level'] or 'entry',
            gig_budget_max=float(gig.budget_max) if gig.budget_max is not None else None,
            gig_budget_type=gig.budget_type or 'fixed',
            avg_rating=rating_map.get(wid),
            is_verified=is_verified,
        )
        res = compute_digital_hybrid_score(inputs)
        score_rows.append((wid, res, wid in applied_worker_ids))

    total = _upsert_match_scores(
        filter_kwargs={'gig_id': gig_id, 'worker_id__in': worker_ids},
        key_field='worker_id',
        rows_to_persist=score_rows,
    )
    logger.info(
        'compute_digital_matches_for_gig: %d rows written for gig %s.',
        total, gig_id,
    )
    return total


# ──────────────────────────────────────────────────────────────────────────────
#  QUERY HELPERS  (used by views)
# ──────────────────────────────────────────────────────────────────────────────

def get_top_gigs_queryset_for_worker(worker, min_score: float = 0.60):
    """
    Base QuerySet of unapplied, non-expired ACTIVE DigitalMatchScore rows
    for a worker, ordered by score descending.
    """
    from digital_skills.models import DigitalGig, DigitalMatchScore

    today = timezone.now().date()
    return (
        DigitalMatchScore.objects
        .filter(
            worker=worker,
            score__gte=min_score,
            is_applied=False,
            gig__status=DigitalGig.Status.ACTIVE,
        )
        .filter(Q(gig__deadline__isnull=True) | Q(gig__deadline__gte=today))
        .exclude(gig__applications__worker=worker)
        .select_related('gig', 'gig__category', 'gig__employer', 'gig__employer__user')
        .prefetch_related('gig__required_sub_skills')
        .order_by('-score')
    )


def get_top_gigs_for_worker(
    worker_id: str,
    limit: int = 6,
    min_score: float = 0.60,
) -> list:
    """Return up to `limit` top DigitalMatchScore rows for a worker."""
    from digital_skills.models import DigitalGig, DigitalMatchScore

    today = timezone.now().date()
    return list(
        DigitalMatchScore.objects
        .filter(
            worker_id=worker_id,
            score__gte=min_score,
            is_applied=False,
            gig__status=DigitalGig.Status.ACTIVE,
        )
        .filter(Q(gig__deadline__isnull=True) | Q(gig__deadline__gte=today))
        .select_related('gig', 'gig__category', 'gig__employer', 'gig__employer__user')
        .prefetch_related('gig__required_sub_skills')
        .order_by('-score')[:limit]
    )


def get_top_workers_for_gig(
    gig_id: str,
    limit: int = 12,
    min_score: float = 0.60,
) -> list:
    """Return up to `limit` top DigitalMatchScore rows for an employer's gig."""
    from digital_skills.models import DigitalMatchScore

    return list(
        DigitalMatchScore.objects
        .filter(gig_id=gig_id, score__gte=min_score)
        .select_related('worker', 'worker__user', 'worker__primary_category')
        .prefetch_related('worker__sub_skills')
        .order_by('-score')[:limit]
    )


def get_worker_score_for_gig(worker_id: str, gig_id: str) -> Optional[float]:
    """Return the float match score [0..1] for (worker, gig), or None."""
    from digital_skills.models import DigitalMatchScore

    return (
        DigitalMatchScore.objects
        .filter(worker_id=worker_id, gig_id=gig_id)
        .values_list('score', flat=True)
        .first()
    )
