"""
core/templatetags/seo_tags.py
=============================
Template filters and tags for SEO structured data and fast media delivery.
"""

import json
import re
from django import template
from django.utils.safestring import mark_safe

register = template.Library()

_CLOUDINARY_UPLOAD_RE = re.compile(r'^(https?://res\.cloudinary\.com/[^/]+/image/upload/)(.+)$', re.IGNORECASE)


@register.filter(name='cloudinary_opt')
def cloudinary_opt(url: str, width: int = 600) -> str:
    """
    Inject Cloudinary automatic format (WebP/AVIF), quality, and max-width
    transformations when the URL is served from Cloudinary. Local/non-Cloudinary
    URLs are returned unchanged.
    """
    if not url:
        return ''
    url_str = str(url)
    m = _CLOUDINARY_UPLOAD_RE.match(url_str)
    if not m:
        return url_str
    prefix, rest = m.group(1), m.group(2)
    # Avoid double-injecting if transformations already present
    if rest.startswith(('f_auto', 'c_', 'w_', 'q_')):
        return url_str
    try:
        w = int(width)
    except (TypeError, ValueError):
        w = 600
    return f'{prefix}f_auto,q_auto,w_{w},c_limit/{rest}'


@register.simple_tag(name='json_ld_tag')
def json_ld_tag(payload) -> str:
    """Render a dict/list (or pre-serialised JSON string) as a safe JSON-LD script tag."""
    if not payload:
        return ''
    if isinstance(payload, str):
        raw_json = payload
    else:
        raw_json = json.dumps(payload, ensure_ascii=False)
    # Prevent closing script tag injection
    safe_json = raw_json.replace('</', '<\\/')
    return mark_safe(f'<script type="application/ld+json">{safe_json}</script>')
