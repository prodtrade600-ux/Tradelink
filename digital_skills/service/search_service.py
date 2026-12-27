"""
digital_skills/service/search_service.py
========================================
Semantic AI search service — powers the `q` parameter on DigitalGigListView.

Mirrors jobs/service/search_service.py:
  1. Encodes the user's natural-language query via Celery RPC (with in-process
     FastEmbed fallback so search still works when Celery is offline).
  2. Runs Tier 1 pgvector cosine similarity when available, or Tier 2 NumPy
     matrix multiply locally.
  3. Returns ranked (gig_pk, score) tuples or None so the view can fall back
     to icontains seamlessly.
"""

import logging
from typing import List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

MIN_QUERY_LEN       = 2
MIN_SCORE_THRESHOLD = 0.55
EMBEDDING_DIM       = 768


def semantic_digital_gig_search(
    query: str,
    gig_pks: Optional[List] = None,
) -> Optional[List[Tuple]]:
    """
    Encode `query` with the shared text_encoder and return up to 50
    (gig_pk, score) tuples sorted by descending similarity >= MIN_SCORE_THRESHOLD.
    Returns None if query is too short or encoding fails.
    """
    if not query or len(query.strip()) < MIN_QUERY_LEN:
        return None

    try:
        from digital_skills.models import DigitalGig
        from jobs.service.pgvector_utils import pgvector_cosine_search
        from jobs.service.text_encoder import text_encoder
        from jobs.tasks import encode_search_query_task

        clean_query = query.strip()

        # Encode query via Celery RPC when reachable; fall back to in-process encoder
        try:
            vec_list = encode_search_query_task.apply_async(
                args=[clean_query], expires=4.0,
            ).get(timeout=4.0)
            query_vec = np.array(vec_list, dtype=np.float32)
        except Exception as exc:
            logger.info(
                'semantic_digital_gig_search: Celery RPC unavailable (%s) — encoding in-process.',
                exc,
            )
            query_vec = np.array(text_encoder.encode(clean_query), dtype=np.float32)

        qs = DigitalGig.objects.filter(
            status=DigitalGig.Status.ACTIVE,
            text_embedding__isnull=False,
        )
        if gig_pks is not None:
            qs = qs.filter(pk__in=gig_pks)

        # Tier 1: pgvector
        ranked = pgvector_cosine_search(
            qs=qs,
            field='text_embedding',
            dim=EMBEDDING_DIM,
            query_vec=query_vec,
            threshold=MIN_SCORE_THRESHOLD,
            limit=50,
        )
        if ranked is not None:
            return ranked

        # Tier 2: NumPy fallback
        rows = list(qs.values('pk', 'text_embedding'))
        if not rows:
            return None

        pks = [r['pk'] for r in rows]
        embeddings = [r['text_embedding'] for r in rows]
        scores = text_encoder.batch_cosine_similarity(query_vec, embeddings)

        ranked = sorted(
            [(pk, float(score)) for pk, score in zip(pks, scores) if float(score) >= MIN_SCORE_THRESHOLD],
            key=lambda x: x[1],
            reverse=True,
        )[:50]
        return ranked

    except Exception as exc:
        logger.warning(
            'semantic_digital_gig_search failed for %r — falling back to icontains: %s',
            query, exc,
        )
        return None


def reorder_gigs_by_scores(queryset, ranked: List[Tuple]):
    """Re-order a DigitalGig queryset to preserve the semantic ranking order."""
    from django.db.models import Case, FloatField, Value, When

    if not ranked:
        return queryset.none()

    ranked_pks = [pk for pk, _ in ranked]
    ordering = Case(
        *[When(pk=pk, then=Value(float(pos))) for pos, pk in enumerate(ranked_pks)],
        default=Value(float(len(ranked_pks))),
        output_field=FloatField(),
    )
    return (
        queryset
        .filter(pk__in=ranked_pks)
        .annotate(semantic_rank=ordering)
        .order_by('semantic_rank')
    )
