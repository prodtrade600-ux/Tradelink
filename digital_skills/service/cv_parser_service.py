"""
digital_skills/service/cv_parser_service.py
===========================================
Parses OCR/extracted CV text into accurate structured digital worker attributes
aligned with TradeLink NG's DigitalSkillCategory, DigitalSubSkill, and
DigitalWorkerProfile schema, with strict noise/false-positive filtering.
"""

import json
import logging
import os
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from django.conf import settings

from jobs.models import NIGERIAN_STATES

logger = logging.getLogger(__name__)

# Map Nigerian cities/hubs and unambiguous state references to NIGERIAN_STATES keys
_STATE_ALIASES: Dict[str, str] = {
    'abuja': 'fct',
    'f.c.t': 'fct',
    'fct': 'fct',
    'federal capital territory': 'fct',
    'garki': 'fct',
    'wuse': 'fct',
    'maitama': 'fct',
    'gwarinpa': 'fct',
    'jabi': 'fct',
    'ikeja': 'lagos',
    'lekki': 'lagos',
    'victoria island': 'lagos',
    'yaba': 'lagos',
    'surulere': 'lagos',
    'ikoyi': 'lagos',
    'ajah': 'lagos',
    'festac': 'lagos',
    'port harcourt': 'rivers',
    'portharcourt': 'rivers',
    'rivers state': 'rivers',
    'ibadan': 'oyo',
    'abeokuta': 'ogun',
    'sagamu': 'ogun',
    'benin city': 'edo',
    'owerri': 'imo',
    'awka': 'anambra',
    'onitsha': 'anambra',
    'nnewi': 'anambra',
    'uyo': 'akwa_ibom',
    'aket': 'akwa_ibom',
    'eket': 'akwa_ibom',
    'calabar': 'cross_river',
    'cross river': 'cross_river',
    'warri': 'delta',
    'asaba': 'delta',
    'delta state': 'delta',
    'niger state': 'niger',
    'minna': 'niger',
    'ilorin': 'kwara',
    'jos': 'plateau',
    'plateau state': 'plateau',
    'akure': 'ondo',
    'ado-ekiti': 'ekiti',
    'ado ekiti': 'ekiti',
    'osogbo': 'osun',
    'ile-ife': 'osun',
    'zaria': 'kaduna',
    'maiduguri': 'borno',
    'makurdi': 'benue',
    'yenagoa': 'bayelsa',
    'umuahia': 'abia',
    'aba': 'abia',
    'nsukka': 'enugu',
    'abakaliki': 'ebonyi',
    'lokoja': 'kogi',
    'lafia': 'nasarawa',
    'jalingo': 'taraba',
    'yola': 'adamawa',
    'gombe': 'gombe',
    'bauchi': 'bauchi',
    'katsina': 'katsina',
    'sokoto': 'sokoto',
    'birnin kebbi': 'kebbi',
    'gusau': 'zamfara',
    'dutse': 'jigawa',
    'damaturu': 'yobe',
}

# States whose bare names appear in unrelated English phrases ("Federal University", "Niger Delta", "River")
_CONTEXT_ONLY_STATE_KEYS = {'fct', 'cross_river', 'rivers', 'niger', 'plateau', 'delta'}

# High-precision keyword/tool aliases -> canonical DigitalSubSkill names
_SKILL_KEYWORD_ALIASES: Dict[str, List[str]] = {
    'react': ['React / Next.js', 'Frontend Development'],
    'react.js': ['React / Next.js', 'Frontend Development'],
    'next.js': ['React / Next.js', 'Full-Stack Development'],
    'nextjs': ['React / Next.js'],
    'vue.js': ['Vue.js', 'Frontend Development'],
    'vuejs': ['Vue.js', 'Frontend Development'],
    'django': ['Django / Python', 'Backend Development'],
    'fastapi': ['Django / Python', 'Backend Development', 'API Development'],
    'flask': ['Django / Python', 'Backend Development', 'API Development'],
    'python': ['Django / Python', 'Python / R', 'Data Analysis'],
    'html5': ['Frontend Development'],
    'html': ['Frontend Development'],
    'css3': ['Frontend Development'],
    'css': ['Frontend Development'],
    'tailwind': ['Frontend Development'],
    'javascript': ['Frontend Development', 'Full-Stack Development'],
    'typescript': ['Frontend Development', 'React / Next.js'],
    'node.js': ['Backend Development', 'API Development'],
    'nodejs': ['Backend Development', 'API Development'],
    'laravel': ['Backend Development', 'Full-Stack Development'],
    'rest api': ['API Development', 'Backend Development'],
    'restful api': ['API Development', 'Backend Development'],
    'graphql': ['API Development'],
    'wordpress': ['WordPress'],
    'shopify': ['Shopify / E-Commerce'],
    'woocommerce': ['Shopify / E-Commerce', 'WordPress'],
    'flutter': ['Flutter', 'App UI Design'],
    'react native': ['React Native'],
    'kotlin': ['Android Development'],
    'android developer': ['Android Development'],
    'android development': ['Android Development'],
    'android studio': ['Android Development'],
    'ios developer': ['iOS Development'],
    'ios development': ['iOS Development'],
    'swiftui': ['iOS Development'],
    'figma': ['UI/UX Design', 'App UI Design'],
    'ui/ux': ['UI/UX Design', 'App UI Design'],
    'ux design': ['UI/UX Design'],
    'ui design': ['UI/UX Design', 'App UI Design'],
    'photoshop': ['Photo Editing & Retouching', 'Flyer & Poster Design'],
    'adobe photoshop': ['Photo Editing & Retouching', 'Flyer & Poster Design'],
    'illustrator': ['Logo Design', 'Brand Identity'],
    'adobe illustrator': ['Logo Design', 'Brand Identity'],
    'coreldraw': ['Flyer & Poster Design', 'Logo Design', 'Business Card Design'],
    'canva': ['Social Media Graphics', 'Flyer & Poster Design'],
    'brand identity': ['Brand Identity', 'Logo Design'],
    'seo': ['Search Engine Optimisation (SEO)'],
    'google ads': ['Google Ads / PPC'],
    'google analytics': ['Search Engine Optimisation (SEO)', 'Data Analysis'],
    'facebook ads': ['Facebook & Instagram Ads'],
    'instagram ads': ['Facebook & Instagram Ads'],
    'meta ads': ['Facebook & Instagram Ads'],
    'meta business suite': ['Facebook & Instagram Ads', 'Instagram Management'],
    'instagram management': ['Instagram Management'],
    'tiktok ads': ['TikTok Ads'],
    'tiktok management': ['TikTok Management', 'TikTok Content Creation'],
    'mailchimp': ['Email Marketing'],
    'email marketing': ['Email Marketing'],
    'copywriting': ['Copywriting'],
    'content writing': ['Blog Writing', 'Copywriting'],
    'technical writing': ['Technical Writing'],
    'proofreading': ['Proofreading & Editing'],
    'premiere pro': ['Video Editing'],
    'davinci resolve': ['Video Editing'],
    'after effects': ['Motion Graphics'],
    'capcut': ['Video Editing', 'TikTok Content Creation'],
    'blender': ['3D Animation'],
    'data entry': ['Data Entry'],
    'customer support': ['Customer Support'],
    'hubspot': ['CRM Management', 'Email Marketing'],
    'salesforce': ['CRM Management'],
    'quickbooks': ['QuickBooks / Sage', 'Bookkeeping'],
    'sage 50': ['QuickBooks / Sage'],
    'sage accounting': ['QuickBooks / Sage'],
    'sage pastel': ['QuickBooks / Sage'],
    'bookkeeping': ['Bookkeeping'],
    'payroll': ['Payroll Processing'],
    'microsoft excel': ['Excel / Google Sheets', 'Data Analysis'],
    'ms excel': ['Excel / Google Sheets', 'Data Analysis'],
    'google sheets': ['Excel / Google Sheets'],
    'power bi': ['Business Intelligence', 'Data Visualisation'],
    'looker studio': ['Data Visualisation', 'Business Intelligence'],
    'tableau': ['Data Visualisation', 'Business Intelligence'],
    'postgresql': ['SQL & Databases'],
    'mysql': ['SQL & Databases'],
    'sql': ['SQL & Databases'],
    'spss': ['Data Analysis'],
    'machine learning': ['Machine Learning'],
    'scikit-learn': ['Machine Learning'],
    'tensorflow': ['Machine Learning'],
    'pytorch': ['Machine Learning'],
    'pandas': ['Data Analysis', 'Python / R'],
    'penetration testing': ['Penetration Testing', 'Ethical Hacking'],
    'ethical hacking': ['Ethical Hacking', 'Penetration Testing'],
    'kali linux': ['Penetration Testing', 'Ethical Hacking'],
    'cybersecurity': ['Network Security', 'Security Auditing'],
    'network security': ['Network Security'],
}

# Generic single tokens that must NOT trigger a sub-skill on their own when splitting compound names
_GENERIC_SINGLE_TOKENS = {
    'design', 'development', 'management', 'writing', 'video', 'marketing',
    'analysis', 'support', 'research', 'editing', 'retouching', 'planning',
    'budgeting', 'forecasting', 'corporate', 'academic', 'press', 'releases',
    'product', 'descriptions', 'instagram', 'twitter', 'facebook', 'tiktok',
    'linkedin', 'youtube', 'email', 'calendar', 'google', 'excel', 'sage',
    'brand', 'content', 'community', 'engagement', 'growth', 'hacking',
    'security', 'network', 'entry', 'data', 'real', 'estate', 'portrait',
    'event', 'business', 'social', 'media', 'photo', 'app', 'web', 'mobile',
    'android', 'ios', 'script', 'blog', 'copy', 'tax', 'filing', 'financial',
    'frontend', 'backend', 'full-stack', 'api', 'ppc', 'crm', 'seo', 'ui', 'ux',
    'e-commerce', 'merchandise', 'explainer', 'whiteboard', 'animation',
}

_PORTFOLIO_HOSTS = (
    'github.com', 'gitlab.com', 'bitbucket.org', 'behance.net', 'dribbble.com',
    'figma.com', 'codepen.io', 'vercel.app', 'netlify.app', 'github.io',
    'pages.dev', 'dev.to', 'hashnode.dev', 'kaggle.com', 'medium.com',
    'youtube.com', 'vimeo.com',
)

_NON_SKILL_NOISE = {
    'curriculum vitae', 'resume', 'referees', 'references', 'nigeria',
    'nysc', 'experience', 'education', 'skills', 'technical skills',
    'summary', 'objective', 'profile', 'address', 'phone', 'email',
    'available on request', 'languages', 'hobbies', 'interests',
}

_GRADUATE_RE = re.compile(
    r'\b(b\.?\s?sc|b\.?\s?eng|b\.?\s?tech|b\.?\s?a|hnd|ond|nysc|bachelor|master|'
    r'm\.?\s?sc|graduate|undergraduate|university|polytechnic|cgpa|convocation)\b',
    re.IGNORECASE,
)

_SECTION_HEADING_RE = re.compile(
    r'^(?:professional\s+summary|career\s+objective|summary|profile|about\s+me|'
    r'work\s+experience|experience|employment\s+history|education|academic\s+background|'
    r'skills|technical\s+skills|core\s+competencies|tools\s*(?:&|and)\s*technologies|'
    r'certifications?|projects?|publications?|references?|referees?)\s*[:\-]?$',
    re.IGNORECASE,
)


def _strip_referees_and_contacts(text: str) -> Tuple[str, str]:
    """
    Remove trailing Referees/References sections and strip URLs/emails so contact
    handles or referee titles never produce false skill/category predictions.
    Returns (cleaned_full_text, explicit_skills_section_text).
    """
    lines = text.splitlines()
    body_lines: List[str] = []
    skills_lines: List[str] = []
    in_skills = False

    for line in lines:
        stripped = line.strip()
        if re.match(r'^(?:references?|referees?)\b\s*[:\-]?$', stripped, re.IGNORECASE):
            break

        if re.match(
            r'^(?:technical\s+skills|core\s+competencies|skills|tools(?:\s*(?:&|and)\s*technologies)?|tech\s+stack|proficiencies)\b\s*[:\-]?',
            stripped,
            re.IGNORECASE,
        ):
            in_skills = True
            after_colon = re.sub(
                r'^(?:technical\s+skills|core\s+competencies|skills|tools(?:\s*(?:&|and)\s*technologies)?|tech\s+stack|proficiencies)\b\s*[:\-]?\s*',
                '',
                stripped,
                flags=re.IGNORECASE,
            )
            if after_colon:
                skills_lines.append(after_colon)
            body_lines.append(line)
            continue

        if in_skills and _SECTION_HEADING_RE.match(stripped):
            in_skills = False

        if in_skills:
            skills_lines.append(stripped)
        body_lines.append(line)

    body = '\n'.join(body_lines)
    # Strip URLs, social domains, and emails before keyword scanning
    sanitized = re.sub(r'https?://[^\s<>"\'\)\],;]+', ' ', body, flags=re.IGNORECASE)
    sanitized = re.sub(
        r'\b(?:linkedin|twitter|x|facebook|instagram|tiktok|github|behance|dribbble)\.com/[\w\-\./]+',
        ' ',
        sanitized,
        flags=re.IGNORECASE,
    )
    sanitized = re.sub(r'\b[\w.+-]+@[\w-]+\.[\w.-]+\b', ' ', sanitized)
    return sanitized, '\n'.join(skills_lines)


def _years_to_experience_level(years: int) -> str:
    if years >= 10:
        return 'expert'
    if years >= 6:
        return 'experienced'
    if years >= 3:
        return 'mid'
    return 'entry'


def _extract_links_and_contact(text: str) -> Dict[str, str]:
    """Extract LinkedIn, genuine portfolio/GitHub links, Twitter/X, and Nigerian phone number."""
    links = {
        'linkedin_url': '',
        'portfolio_url': '',
        'twitter_url': '',
        'whatsapp_number': '',
    }
    urls = re.findall(r'https?://[^\s<>"\'\)\],;]+', text, flags=re.IGNORECASE)
    bare_domains = re.findall(
        r'\b(?:linkedin\.com/in/[\w\-]+|github\.com/[\w\-]+|behance\.net/[\w\-]+|dribbble\.com/[\w\-]+)\b',
        text,
        flags=re.IGNORECASE,
    )
    all_urls = urls + [f'https://{d}' for d in bare_domains]

    for raw_url in all_urls:
        clean = raw_url.rstrip('.,;:')
        low = clean.lower()
        if 'linkedin.com' in low and not links['linkedin_url']:
            links['linkedin_url'] = clean[:200]
        elif ('twitter.com/' in low or 'x.com/' in low) and not links['twitter_url']:
            links['twitter_url'] = clean[:200]
        elif (
            any(host in low for host in _PORTFOLIO_HOSTS)
            or any(tag in low for tag in ('portfolio', '/projects', '/resume'))
        ) and not links['portfolio_url']:
            links['portfolio_url'] = clean[:200]

    phone_match = re.search(r'(?:\+234|234|0)[789][01]\d[\s\-]?\d{3}[\s\-]?\d{4}', text)
    if phone_match:
        digits = re.sub(r'\D', '', phone_match.group(0))
        if digits.startswith('0') and len(digits) == 11:
            links['whatsapp_number'] = f'+234{digits[1:]}'
        elif digits.startswith('234') and len(digits) == 13:
            links['whatsapp_number'] = f'+{digits}'
    return links


def _extract_state(text: str) -> str:
    """
    Detect Nigerian state key safely without triggering on partial institutional words
    like 'Federal University' or 'Niger Delta'.
    """
    sanitized, _ = _strip_referees_and_contacts(text)
    chunks = [sanitized[:650], sanitized]

    for chunk in chunks:
        low = chunk.lower()
        for alias, state_key in _STATE_ALIASES.items():
            if re.search(rf'\b{re.escape(alias)}\b', low):
                return state_key
        for key, _label in NIGERIAN_STATES:
            if key in _CONTEXT_ONLY_STATE_KEYS:
                continue
            token = key.replace('_', ' ')
            if re.search(rf'\b{re.escape(token)}\b', low):
                return key
    return ''


def _extract_years_experience(text: str) -> int:
    """Estimate years of experience from explicit mentions or job date ranges."""
    sanitized, _ = _strip_referees_and_contacts(text)
    explicit = re.findall(
        r'(\d{1,2})\+?\s*(?:years?|yrs?)\s*(?:of\s+)?(?:practical\s+|professional\s+|working\s+)?(?:experience|exp)\b',
        sanitized,
        flags=re.IGNORECASE,
    )
    if explicit:
        vals = [int(v) for v in explicit if 0 < int(v) <= 40]
        if vals:
            return max(vals)

    current_year = datetime.now().year
    ranges = re.findall(
        r'(20[0-2]\d|199\d)\s*[-–—to]+\s*(20[0-2]\d|present|current|now)',
        sanitized,
        flags=re.IGNORECASE,
    )
    if ranges:
        starts = [int(s) for s, _ in ranges]
        ends = [current_year if e.lower() in ('present', 'current', 'now') else int(e) for _, e in ranges]
        span = max(ends) - min(starts)
        if 0 <= span <= 40:
            return span
    return 0


def _extract_education(text: str) -> List[Dict[str, str]]:
    """Extract clean education/certification lines."""
    sanitized, _ = _strip_referees_and_contacts(text)
    edu_items: List[Dict[str, str]] = []
    seen = set()
    for line in sanitized.splitlines():
        clean = line.strip(' -*|\t')
        if not clean or len(clean) > 160 or len(clean) < 6:
            continue
        if _GRADUATE_RE.search(clean) or re.search(
            r'\b(diploma|certificate|certified|coursera|udemy|alx|andela|bootcamp)\b',
            clean,
            flags=re.IGNORECASE,
        ):
            norm = clean.lower()
            if norm not in seen:
                seen.add(norm)
                year_m = re.search(r'\b(19\d{2}|20[0-2]\d)\b', clean)
                edu_items.append({
                    'degree': clean[:140],
                    'institution': '',
                    'year': year_m.group(1) if year_m else '',
                })
                if len(edu_items) >= 5:
                    break
    return edu_items


def _extract_experience_entries(text: str) -> List[Dict[str, str]]:
    """Extract lightweight role/date lines for preview display."""
    sanitized, _ = _strip_referees_and_contacts(text)
    entries: List[Dict[str, str]] = []
    date_re = re.compile(
        r'\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d{4})\b.*?(?:\d{4}|present|current)',
        re.IGNORECASE,
    )
    lines = [ln.strip(' -*|\t') for ln in sanitized.splitlines() if ln.strip()]
    for idx, ln in enumerate(lines):
        if date_re.search(ln) and 6 <= len(ln) <= 130:
            title = ln
            if len(ln) < 28 and idx > 0 and len(lines[idx - 1]) <= 90:
                title = f'{lines[idx - 1]} ({ln})'
            entries.append({'role': title[:140], 'company': '', 'duration': ''})
            if len(entries) >= 5:
                break
    return entries


def _is_clean_summary_paragraph(para: str) -> bool:
    """Reject contact headers, noisy OCR text, dates, and URL dumps before populating bio."""
    if not para or len(para) < 45:
        return False
    low = para.lower()
    if any(tok in low for tok in ('http://', 'https://', '@', 'referee', 'reference', '+234')):
        return False
    # Reject lines packed with digits/dates/symbols (likely broken timeline or contact header)
    letters = sum(1 for c in para if c.isalpha())
    if letters / max(1, len(para)) < 0.65:
        return False
    words = para.split()
    if len(words) < 8:
        return False
    return True


def _build_heuristic_headline_and_bio(
    raw_text: str,
    matched_skills: List[str],
    category_name: str,
    years_exp: int,
    is_graduate: bool,
    education: Optional[List[Dict[str, str]]] = None,
) -> Tuple[str, str]:
    """Generate a clean professional headline and coherent bio from validated signals."""
    skills_str = ', '.join(matched_skills[:4])
    if category_name and skills_str:
        headline = f'{category_name} Specialist | {skills_str}'
    elif skills_str:
        headline = f'Digital Professional | {skills_str}'
    elif category_name:
        headline = f'{category_name} Professional'
    elif is_graduate:
        headline = 'Digital Skills Graduate & Specialist'
    else:
        headline = 'Digital Skilled Professional'

    if years_exp > 0:
        headline = f'{headline} | {years_exp} yrs exp'
    headline = headline[:195]

    sanitized, _ = _strip_referees_and_contacts(raw_text)
    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', sanitized) if len(p.strip()) >= 45]
    summary_para = ''
    for para in paragraphs[:6]:
        first_line = para.splitlines()[0].strip().lower()
        has_heading = any(
            k in first_line
            for k in ('summary', 'objective', 'profile', 'about')
        )
        if not has_heading:
            continue
        cleaned = re.sub(
            r'^(?:professional\s+summary|career\s+objective|summary|profile|about\s+me)\s*[:\-]?\s*',
            '',
            para,
            flags=re.IGNORECASE,
        )
        cleaned = ' '.join(cleaned.split())
        if _is_clean_summary_paragraph(cleaned):
            summary_para = cleaned[:600]
            break

    if not summary_para:
        role_desc = category_name or ('digital technology graduate' if is_graduate else 'digital professional')
        skill_phrase = f' with hands-on skills in {", ".join(matched_skills[:6])}' if matched_skills else ''
        exp_phrase = f' and {years_exp}+ years of practical experience' if years_exp > 0 else ''
        edu_phrase = ''
        if education and education[0].get('degree'):
            edu_phrase = f' Holding {education[0]["degree"][:80]}.'
        summary_para = (
            f'Motivated {role_desc}{skill_phrase}{exp_phrase}.{edu_phrase} '
            'Ready to deliver reliable, high-quality remote and on-site digital work.'
        ).replace('..', '.')

    return headline, summary_para


def _is_clean_extra_skill(term: str) -> bool:
    """Validate candidate skill terms before showing them as detected tools."""
    t = ' '.join((term or '').split()).strip('.,;:-•*')
    if len(t) < 2 or len(t) > 38:
        return False
    low = t.lower()
    if low in _NON_SKILL_NOISE or any(x in low for x in ('http', '@', '+234', '202', '201', '199')):
        return False
    alpha_count = sum(1 for c in t if c.isalpha())
    return alpha_count >= 2 and (alpha_count / len(t)) >= 0.55


def _match_taxonomy_skills(
    raw_text: str,
    extra_skill_terms: Optional[List[str]] = None,
) -> Tuple[List[dict], Optional[dict], List[str]]:
    """
    Match sanitized CV text + explicit Skills section + LLM terms against
    DigitalSubSkill and DigitalSkillCategory rows with strict noise control.
    """
    from digital_skills.models import DigitalSkillCategory, DigitalSubSkill

    categories = list(DigitalSkillCategory.objects.filter(is_active=True).order_by('display_order'))
    sub_skills = list(
        DigitalSubSkill.objects.filter(is_active=True).select_related('category')
    )

    sanitized_body, skills_section = _strip_referees_and_contacts(raw_text)
    clean_extra = [t.strip() for t in (extra_skill_terms or []) if _is_clean_extra_skill(t)]
    combined_corpus = (sanitized_body + '\n' + '\n'.join(clean_extra)).lower()
    skills_section_lower = (skills_section + '\n' + '\n'.join(clean_extra)).lower()

    matched_scored: Dict[str, Tuple[int, dict]] = {}
    matched_names_lower = set()

    def _register(ss, weight: int):
        sid = str(ss.id)
        payload = {
            'id': sid,
            'name': ss.name,
            'category_id': str(ss.category_id),
            'category_name': ss.category.name,
        }
        prev_w, _ = matched_scored.get(sid, (0, payload))
        matched_scored[sid] = (prev_w + weight, payload)
        matched_names_lower.add(ss.name.lower())

    # 1. Match seeded DigitalSubSkill rows safely
    for ss in sub_skills:
        name_low = ss.name.lower()
        in_skills = bool(re.search(rf'(?<![a-z0-9]){re.escape(name_low)}(?![a-z0-9])', skills_section_lower))
        in_body = bool(re.search(rf'(?<![a-z0-9]){re.escape(name_low)}(?![a-z0-9])', combined_corpus))
        if in_skills or in_body:
            _register(ss, 4 if in_skills else 2)
            continue

        # Multi-word or distinctive non-generic tokens inside slash-separated sub-skill names
        tokens = [t.strip() for t in re.split(r'[/&(),]+', name_low) if len(t.strip()) >= 3]
        for tok in tokens:
            if tok in _GENERIC_SINGLE_TOKENS:
                continue
            in_tok_skills = bool(re.search(rf'(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])', skills_section_lower))
            in_tok_body = (' ' in tok or len(tok) >= 5) and bool(
                re.search(rf'(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])', combined_corpus)
            )
            if in_tok_skills or in_tok_body:
                _register(ss, 3 if in_tok_skills else 1)
                break

    # 2. High-precision alias matching
    sub_skill_by_name = {ss.name.lower(): ss for ss in sub_skills}
    for kw, canonical_names in _SKILL_KEYWORD_ALIASES.items():
        pat = rf'(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])'
        in_skills = bool(re.search(pat, skills_section_lower))
        in_body = bool(re.search(pat, combined_corpus))
        if in_skills or in_body:
            for cname in canonical_names:
                ss = sub_skill_by_name.get(cname.lower())
                if ss:
                    _register(ss, 3 if in_skills else 2)

    # Contextual capitalized "Excel" check (only inside Skills or capitalized Microsoft context, avoiding "to excel")
    if re.search(r'(?:MS|Microsoft)?\s*\bExcel\b', skills_section or ''):
        for cname in ('Excel / Google Sheets', 'Data Analysis'):
            ss = sub_skill_by_name.get(cname.lower())
            if ss:
                _register(ss, 3)

    ordered = sorted(matched_scored.values(), key=lambda pair: (-pair[0], pair[1]['name']))
    matched_list = [payload for _w, payload in ordered[:10]]

    # 3. Primary category: weighted vote from matched sub-skills
    chosen_cat = None
    if ordered:
        cat_weights: Dict[str, int] = {}
        for weight, item in ordered:
            cid = item['category_id']
            cat_weights[cid] = cat_weights.get(cid, 0) + weight
        top_cat_id = max(cat_weights, key=cat_weights.get)
        for cat in categories:
            if str(cat.id) == top_cat_id:
                chosen_cat = {'id': str(cat.id), 'name': cat.name}
                break

    # 4. Fallback category detection from exact category phrases or semantic similarity
    if not chosen_cat and categories:
        for cat in categories:
            if re.search(rf'\b{re.escape(cat.name.lower())}\b', combined_corpus):
                chosen_cat = {'id': str(cat.id), 'name': cat.name}
                break

    if not chosen_cat and categories and sanitized_body.strip():
        try:
            from jobs.service.text_encoder import text_encoder
            semantic_source = (skills_section or sanitized_body)[:1600]
            cv_vec = text_encoder.encode(semantic_source)
            cat_texts = [f'{c.name}. {c.description} {c.ai_context}'.strip() for c in categories]
            cat_vecs = text_encoder.encode_batch(cat_texts)
            sims = text_encoder.batch_cosine_similarity(cv_vec, cat_vecs)
            best_idx = int(max(range(len(sims)), key=lambda i: sims[i]))
            if sims[best_idx] >= 0.35:
                best_cat = categories[best_idx]
                chosen_cat = {'id': str(best_cat.id), 'name': best_cat.name}
        except Exception as exc:
            logger.info('Semantic category fallback skipped: %s', exc)

    # Filter unmatched extra skill terms cleanly (zero random junk tokens)
    unmatched = []
    seen_unmatched = set()
    for term in clean_extra:
        t = ' '.join(term.split()).strip('.,;:-•*')
        low = t.lower()
        if low in seen_unmatched or low in matched_names_lower:
            continue
        if any(low in m or m in low for m in matched_names_lower):
            continue
        seen_unmatched.add(low)
        unmatched.append(t)

    return matched_list, chosen_cat, unmatched[:8]


def _parse_with_gemini(raw_text: str, category_names: List[str], sub_skill_names: List[str]) -> Optional[dict]:
    """Call Gemini Flash REST API for structured CV JSON parsing if GEMINI_API_KEY is set."""
    api_key = (
        os.environ.get('GEMINI_API_KEY')
        or getattr(settings, 'GEMINI_API_KEY', '')
        or ''
    ).strip()
    if not api_key:
        return None

    model = os.environ.get('GEMINI_CV_MODEL', 'gemini-2.5-flash').strip() or 'gemini-2.5-flash'
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'

    prompt = (
        'Extract factual structured career data strictly grounded in the CV text below.\n'
        'Rules:\n'
        '- Do NOT invent or guess any skills, job titles, or degrees that are not explicitly in the CV.\n'
        '- Ignore contact social handles and ignore Referees/References sections.\n'
        '- Keep headline <= 140 chars and bio crisp (2-3 factual sentences).\n'
        f'Available categories: {", ".join(category_names)}\n'
        f'Available platform skills: {", ".join(sub_skill_names[:80])}\n'
        'Return strictly valid JSON with keys:\n'
        '{\n'
        '  "headline": "...",\n'
        '  "bio": "...",\n'
        '  "years_experience": integer,\n'
        '  "primary_category": "closest category name from Available categories or empty string",\n'
        '  "skills": ["explicit skills/tools present in CV"],\n'
        '  "state": "Nigerian state if explicitly stated, else empty string",\n'
        '  "is_graduate": boolean,\n'
        '  "education": [{"degree": "...", "institution": "...", "year": "..."}],\n'
        '  "experience": [{"role": "...", "company": "...", "duration": "..."}]\n'
        '}\n\n'
        f'CV TEXT:\n{raw_text[:9000]}'
    )

    payload = {
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {
            'responseMimeType': 'application/json',
            'temperature': 0.05,
        },
    }
    try:
        import requests
        resp = requests.post(url, json=payload, timeout=(8, 30))
        if resp.status_code != 200:
            logger.warning('Gemini CV parse returned %s: %s', resp.status_code, resp.text[:200])
            return None
        data = resp.json()
        text_out = data['candidates'][0]['content']['parts'][0]['text']
        parsed = json.loads(text_out)
        if isinstance(parsed, dict):
            return parsed
    except Exception as exc:
        logger.warning('Gemini CV parse failed (%s); falling back to heuristic parser.', exc)
    return None


def parse_cv_text(raw_text: str) -> dict:
    """
    Parse OCR/extracted CV text into a clean structured dictionary ready for
    previewing, profile auto-fill, and gig recommendations.
    """
    from digital_skills.models import DigitalSkillCategory, DigitalSubSkill

    clean_text = (raw_text or '').strip()
    if not clean_text:
        return {}

    categories = list(DigitalSkillCategory.objects.filter(is_active=True).order_by('display_order'))
    sub_skills = list(DigitalSubSkill.objects.filter(is_active=True))

    gemini_data = _parse_with_gemini(
        clean_text,
        [c.name for c in categories],
        [s.name for s in sub_skills],
    )
    parser_source = 'gemini' if gemini_data else 'heuristic'

    extra_skills = gemini_data.get('skills', []) if gemini_data else []
    if not isinstance(extra_skills, list):
        extra_skills = []

    matched_sub_skills, chosen_cat, unmatched_skills = _match_taxonomy_skills(
        clean_text,
        extra_skill_terms=[str(s) for s in extra_skills if _is_clean_extra_skill(str(s))],
    )

    if gemini_data and gemini_data.get('primary_category'):
        gem_cat_low = str(gemini_data['primary_category']).strip().lower()
        for cat in categories:
            if cat.name.lower() == gem_cat_low:
                chosen_cat = {'id': str(cat.id), 'name': cat.name}
                break

    years_exp = _extract_years_experience(clean_text)
    if gemini_data and isinstance(gemini_data.get('years_experience'), (int, float)):
        years_exp = max(0, min(40, int(gemini_data['years_experience'])))

    experience_level = _years_to_experience_level(years_exp)
    state_key = _extract_state(clean_text)
    if not state_key and gemini_data and gemini_data.get('state'):
        state_key = _extract_state(str(gemini_data['state']))
    state_display = dict(NIGERIAN_STATES).get(state_key, '') if state_key else ''

    is_graduate = bool(_GRADUATE_RE.search(clean_text))
    if gemini_data and isinstance(gemini_data.get('is_graduate'), bool):
        is_graduate = is_graduate or gemini_data['is_graduate']

    education = _extract_education(clean_text)
    if gemini_data and isinstance(gemini_data.get('education'), list) and gemini_data['education']:
        education = [
            {
                'degree': str(e.get('degree', ''))[:140],
                'institution': str(e.get('institution', ''))[:120],
                'year': str(e.get('year', ''))[:20],
            }
            for e in gemini_data['education'][:5]
            if isinstance(e, dict) and (e.get('degree') or e.get('institution'))
        ] or education

    experience = _extract_experience_entries(clean_text)
    if gemini_data and isinstance(gemini_data.get('experience'), list) and gemini_data['experience']:
        experience = [
            {
                'role': str(e.get('role', ''))[:140],
                'company': str(e.get('company', ''))[:120],
                'duration': str(e.get('duration', ''))[:60],
            }
            for e in gemini_data['experience'][:5]
            if isinstance(e, dict) and (e.get('role') or e.get('company'))
        ] or experience

    links = _extract_links_and_contact(clean_text)
    skill_names = [s['name'] for s in matched_sub_skills] + unmatched_skills
    fallback_headline, fallback_bio = _build_heuristic_headline_and_bio(
        clean_text,
        skill_names,
        chosen_cat['name'] if chosen_cat else '',
        years_exp,
        is_graduate,
        education=education,
    )

    headline = (
        str(gemini_data.get('headline', '')).strip()[:200]
        if gemini_data and gemini_data.get('headline')
        else fallback_headline
    )
    gem_bio = str(gemini_data.get('bio', '')).strip()[:1500] if gemini_data and gemini_data.get('bio') else ''
    bio = gem_bio if _is_clean_summary_paragraph(gem_bio) else fallback_bio

    return {
        'headline': headline,
        'bio': bio,
        'years_experience': years_exp,
        'experience_level': experience_level,
        'state': state_key,
        'state_display': state_display,
        'primary_category_id': chosen_cat['id'] if chosen_cat else '',
        'primary_category_name': chosen_cat['name'] if chosen_cat else '',
        'matched_sub_skills': matched_sub_skills,
        'matched_sub_skill_ids': [s['id'] for s in matched_sub_skills],
        'unmatched_skills': unmatched_skills,
        'education': education,
        'experience': experience,
        'links': links,
        'is_graduate': is_graduate,
        'parser_source': parser_source,
    }
