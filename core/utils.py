"""
core/utils.py
=============
Shared utility helpers used across TradeLink NG apps.
"""

import logging
import uuid
from django.core.cache import cache
from django.utils import timezone
from django.utils.text import slugify

logger = logging.getLogger(__name__)


def get_homepage_cache_key(day=None) -> str:
    """Return the date-scoped cache key for homepage listings and counts."""
    target_day = day or timezone.now().date()
    return f'core:homepage_data:v3:{target_day.isoformat()}'


def invalidate_homepage_cache(day=None) -> None:
    """Best-effort invalidation of the cached homepage payload."""
    try:
        cache.delete(get_homepage_cache_key(day))
    except Exception as exc:
        logger.debug('Could not invalidate homepage cache: %s', exc)


def generate_unique_slug(
    instance,
    source_text: str,
    *,
    max_length: int = 200,
    include_short_id: bool = True,
) -> str:
    """
    Build a URL-safe, unique slug for a model instance that uses a UUID primary key.

    When `include_short_id` is True (recommended for user-generated listings such as
    Job, DigitalGig, Product), appends the first 8 hex chars of `instance.pk` so
    identical titles never collide and URLs remain stable even if titles are edited.
    """
    model_cls = instance.__class__
    if not getattr(instance, 'pk', None):
        instance.pk = uuid.uuid4()

    short_id = str(instance.pk).replace('-', '')[:8]
    base = slugify(source_text or '') or 'item'

    if include_short_id:
        max_base = max(12, max_length - len(short_id) - 1)
        candidate = f'{base[:max_base].rstrip("-")}-{short_id}'
    else:
        candidate = base[:max_length].rstrip('-') or short_id

    qs = model_cls.objects.filter(slug=candidate)
    if instance.pk:
        qs = qs.exclude(pk=instance.pk)
    if not qs.exists():
        return candidate

    # Ultra-rare collision fallback: extend with more UUID chars or counter
    extended = f'{base[:max(12, max_length - 13)].rstrip("-")}-{str(instance.pk).replace("-", "")[:12]}'
    return extended[:max_length]
