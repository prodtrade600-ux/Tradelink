"""
digital_skills/signals.py
=========================
Signals for the digital_skills app.

Signal → Task → Service → Database
────────────────────────────────────
1. Auto-create DigitalWorkerProfile when a digital_worker User is created.
2. Recompute profile completion and queue AI embedding on DigitalWorkerProfile save.
3. Queue worker embedding on DigitalWorkerSubSkill create / update / delete.
4. Queue gig embedding when a DigitalGig becomes ACTIVE or its content changes.
5. Queue gig embedding when DigitalGig.required_sub_skills M2M changes.
6. Recompute affected worker matches when verification status or reviews change.
"""

import logging

from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from digital_skills.models import DigitalGig

logger = logging.getLogger(__name__)

_WORKER_EMBEDDING_FIELDS = frozenset({
    'headline', 'bio', 'primary_category', 'primary_category_id',
    'experience_level', 'years_experience', 'state', 'remote_ok',
})

_WORKER_SKIP_FIELDS = frozenset({
    'profile_completion', 'updated',
    'text_embedding', 'text_embedding_updated',
})

_GIG_EMBEDDING_FIELDS = frozenset({
    'title', 'description', 'category', 'category_id',
    'work_type', 'state', 'budget_min', 'budget_max', 'budget_type',
})

_GIG_SKIP_FIELDS = frozenset({
    'text_embedding', 'text_embedding_updated',
    'views_count', 'applications_count', 'updated',
})


def _fields_changed(update_fields, watched: frozenset) -> bool:
    """Return True on full save (update_fields is None) or overlap with watched fields."""
    if update_fields is None:
        return True
    return bool(frozenset(update_fields) & watched)


def _queue_task_safely(task, arg: str, label: str) -> None:
    """Enqueue a Celery task without breaking web requests if broker is offline."""
    try:
        task.delay(arg)
    except Exception as exc:
        logger.warning('Could not queue %s task for %s: %s', label, arg, exc)


# ── 1. Auto-create DigitalWorkerProfile on User registration ─────────────────

@receiver(post_save, sender='users.User')
def create_digital_worker_profile(sender, instance, created, **kwargs):
    """Automatically create DigitalWorkerProfile for digital_worker registrations."""
    if created and getattr(instance, 'account_type', None) == 'digital_worker':
        from digital_skills.models import DigitalWorkerProfile
        DigitalWorkerProfile.objects.get_or_create(user=instance)
        logger.debug('DigitalWorkerProfile auto-created for user %s', instance.pk)


# ── 2. Recompute profile completion and queue worker re-embedding ────────────

@receiver(post_save, sender='digital_skills.DigitalWorkerProfile')
def on_digital_worker_profile_save(sender, instance, created, update_fields, **kwargs):
    """Update profile_completion and queue AI re-embedding when relevant fields change."""
    if update_fields is not None and frozenset(update_fields) <= _WORKER_SKIP_FIELDS:
        return

    new_score = instance.compute_completion()
    if new_score != instance.profile_completion:
        sender.objects.filter(pk=instance.pk).update(profile_completion=new_score)

    if _fields_changed(update_fields, _WORKER_EMBEDDING_FIELDS):
        from digital_skills.tasks import compute_digital_worker_embedding_task
        _queue_task_safely(
            compute_digital_worker_embedding_task,
            str(instance.pk),
            'compute_digital_worker_embedding_task',
        )


# ── 3. Re-embed when DigitalWorkerSubSkill (through model) is saved/deleted ──

@receiver(post_save, sender='digital_skills.DigitalWorkerSubSkill')
def on_digital_worker_subskill_saved(sender, instance, **kwargs):
    """Re-queue embedding when a sub-skill is added or updated on a worker profile."""
    from digital_skills.tasks import compute_digital_worker_embedding_task
    _queue_task_safely(
        compute_digital_worker_embedding_task,
        str(instance.worker_id),
        'compute_digital_worker_embedding_task (subskill save)',
    )


@receiver(post_delete, sender='digital_skills.DigitalWorkerSubSkill')
def on_digital_worker_subskill_deleted(sender, instance, **kwargs):
    """Re-queue embedding when a sub-skill is removed from a worker profile."""
    from digital_skills.tasks import compute_digital_worker_embedding_task
    _queue_task_safely(
        compute_digital_worker_embedding_task,
        str(instance.worker_id),
        'compute_digital_worker_embedding_task (subskill delete)',
    )


# ── 4. Recompute rating/matches when a public review is added/updated ────────

@receiver(post_save, sender='digital_skills.DigitalWorkerReview')
def on_digital_worker_review_saved(sender, instance, **kwargs):
    """Refresh worker match scores when a review alters rating_score."""
    from digital_skills.tasks import compute_digital_matches_for_worker_task
    _queue_task_safely(
        compute_digital_matches_for_worker_task,
        str(instance.worker_id),
        'compute_digital_matches_for_worker_task (review)',
    )


# ── 5. Queue gig embedding when a DigitalGig is saved ────────────────────────

@receiver(post_save, sender='digital_skills.DigitalGig')
def on_digital_gig_save(sender, instance, created, update_fields, **kwargs):
    """Queue gig embedding + matching whenever an ACTIVE gig is created or edited."""
    if update_fields is None or not (frozenset(update_fields) <= _GIG_SKIP_FIELDS):
        from core.utils import invalidate_homepage_cache
        invalidate_homepage_cache()

    if instance.status != DigitalGig.Status.ACTIVE:
        return

    if update_fields is not None and frozenset(update_fields) <= _GIG_SKIP_FIELDS:
        return

    status_changed = update_fields is None or 'status' in (update_fields or [])
    content_changed = _fields_changed(update_fields, _GIG_EMBEDDING_FIELDS)

    if created or status_changed or content_changed:
        from digital_skills.tasks import compute_digital_gig_embedding_task
        _queue_task_safely(
            compute_digital_gig_embedding_task,
            str(instance.pk),
            'compute_digital_gig_embedding_task',
        )


@receiver(post_delete, sender='digital_skills.DigitalGig')
def on_digital_gig_delete(sender, instance, **kwargs):
    """Invalidate cached homepage listings when a digital gig is deleted."""
    from core.utils import invalidate_homepage_cache
    invalidate_homepage_cache()


# ── 6. Re-embed when required_sub_skills M2M changes on an ACTIVE gig ────────

@receiver(m2m_changed, sender=DigitalGig.required_sub_skills.through)
def on_digital_gig_skills_changed(sender, instance, action, **kwargs):
    """Queue gig embedding when required_sub_skills M2M changes on an ACTIVE gig."""
    if action in ('post_add', 'post_remove', 'post_clear'):
        if instance.status == DigitalGig.Status.ACTIVE:
            from digital_skills.tasks import compute_digital_gig_embedding_task
            _queue_task_safely(
                compute_digital_gig_embedding_task,
                str(instance.pk),
                'compute_digital_gig_embedding_task (m2m)',
            )
