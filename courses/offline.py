"""E41 — offline lessons: account partition, limits, plain-text conversion,
package and revision.

No schema change. A package is derived from the lesson on every request, and
the revision is a SHA-256 of what the student would actually receive, so it
changes exactly when the downloadable content changes.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import time
from collections import namedtuple
from html.parser import HTMLParser

from django.conf import settings
from django.core.cache import cache
from django.urls import reverse
from django.utils.text import slugify

from core.ownership import has_full_course_access

from .utils import clean_text

logger = logging.getLogger(__name__)

# Every number the feature depends on lives here. The service worker and the
# pages read them from the server response and keep no copy of their own.
MAX_SAVED_LESSONS = 20
MAX_PACKAGE_BYTES = 50 * 1024 * 1024
MAX_LIBRARY_BYTES = 200 * 1024 * 1024
LEASE_SECONDS = 7 * 24 * 60 * 60

OFFLINE_LESSON_TYPES = ('text', 'article')
PACKAGE_FORMAT = 1

# Active or executable content is never packaged, even if an instructor
# uploaded it. The client also only ever offers attachments as downloads.
BLOCKED_EXTENSIONS = frozenset({
    '.html', '.htm', '.xhtml', '.shtml', '.svg', '.xml', '.xsl', '.xslt',
    '.js', '.mjs', '.php', '.swf', '.hta', '.exe', '.bat', '.cmd', '.com',
    '.scr', '.msi', '.jar', '.apk', '.sh', '.ps1', '.vbs',
})

Prepared = namedtuple('Prepared', 'title description text attachments size_bytes')


def limits():
    return {
        'max_lessons': MAX_SAVED_LESSONS,
        'max_package_bytes': MAX_PACKAGE_BYTES,
        'max_library_bytes': MAX_LIBRARY_BYTES,
        'lease_seconds': LEASE_SECONDS,
    }


def offline_partition(user):
    """Opaque, stable, per-account cache partition id (32 hex characters).

    Keyed hash of the user id with a key derived from SECRET_KEY. It is not a
    session id, token or password, and it cannot be recomputed without the key.
    Rotating SECRET_KEY changes every partition; the clients then purge their
    old caches on the next page load.
    """
    key = hashlib.sha256(
        b'eduvia-offline-partition-v1|' + settings.SECRET_KEY.encode('utf-8')
    ).digest()
    mac = hmac.new(key, str(user.pk).encode('ascii'), hashlib.sha256)
    return mac.hexdigest()[:32]


# ── plain text ───────────────────────────────────────────────────────────────

_CONTROL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def normalize_text(value):
    value = (value or '').replace('\r\n', '\n').replace('\r', '\n').replace('\xa0', ' ')
    value = _CONTROL_RE.sub('', value)
    lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in value.split('\n')]
    value = '\n'.join(lines)
    value = re.sub(r'\n{3,}', '\n\n', value)
    return value.strip()


class _PlainTextParser(HTMLParser):
    """Keeps text only. Markup, attributes, scripts, styles and embeds are dropped."""

    _SKIP = {'script', 'style', 'template', 'noscript', 'iframe', 'object',
             'svg', 'math', 'head'}
    _BLOCK = {'p', 'div', 'br', 'tr', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4',
              'h5', 'h6', 'section', 'article', 'header', 'footer', 'blockquote',
              'pre', 'table', 'hr', 'figure', 'figcaption', 'dl', 'dt', 'dd'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag == 'li':
            self._parts.append('\n• ')
        elif tag in self._BLOCK:
            self._parts.append('\n')

    def handle_endtag(self, tag):
        if tag in self._SKIP:
            if self._skip:
                self._skip -= 1
            return
        if not self._skip and tag in self._BLOCK:
            self._parts.append('\n')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in self._SKIP:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def text(self):
        return ''.join(self._parts)


def html_to_text(raw):
    if not raw:
        return ''
    try:
        parser = _PlainTextParser()
        parser.feed(raw)
        parser.close()
        return normalize_text(parser.text())
    except Exception:  # pragma: no cover - malformed input: stay plain text
        return normalize_text(re.sub(r'<[^>]*>', '', raw))


# ── attachments ──────────────────────────────────────────────────────────────

def eligible_attachments(lesson, attachment_id=None):
    """Instructor uploads kept in storage. External links, student uploads and
    active-content file types never qualify."""
    course = lesson.section.course
    queryset = (
        lesson.attachments.filter(is_instructor_upload=True)
        .select_related('user').order_by('id')
    )
    if attachment_id is not None:
        queryset = queryset.filter(pk=attachment_id)
    rows = []
    for att in queryset:
        if not att.file:
            continue
        if os.path.splitext(att.file.name)[1].lower() in BLOCKED_EXTENSIONS:
            continue
        if not has_full_course_access(att.user, course):
            continue
        rows.append(att)
    return rows


def attachment_size(att):
    """Size from storage metadata, or None if the file cannot be read."""
    try:
        return att.file.size
    except (OSError, ValueError):
        return None


def file_sha256(att, size):
    cache_key = None
    try:
        modified = att.file.storage.get_modified_time(att.file.name).timestamp()
        cache_key = 'offline-sha:' + hashlib.sha256(
            f'{att.file.name}|{size}|{modified}'.encode('utf-8')
        ).hexdigest()
        cached = cache.get(cache_key)
        if cached:
            return cached
    except Exception:
        cache_key = None
    digest = hashlib.sha256()
    with att.file.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    value = digest.hexdigest()
    if cache_key:
        cache.set(cache_key, value, 24 * 60 * 60)
    return value


# ── package ──────────────────────────────────────────────────────────────────

def prepare_package(lesson):
    """Cheap step: text and storage metadata only, no file is read.

    The size is known here so an oversized lesson is rejected before any
    attachment is hashed or sent.
    """
    text = html_to_text(lesson.content)
    description = normalize_text(lesson.description)
    rows = []
    for att in eligible_attachments(lesson):
        size = attachment_size(att)
        if size is None:
            logger.warning('offline: attachment %s unreadable, skipped', att.pk)
            continue
        rows.append((att, size, os.path.basename(att.file.name)))
    size_bytes = len((lesson.title + description + text).encode('utf-8'))
    size_bytes += sum(row[1] for row in rows)
    return Prepared(lesson.title, description, text, rows, size_bytes)


def compute_revision(lesson, prepared, items):
    document = {
        'v': PACKAGE_FORMAT,
        'lesson': lesson.pk,
        'type': lesson.lesson_type,
        'title': prepared.title,
        'description': prepared.description,
        'text': prepared.text,
        'attachments': [
            {'id': i['id'], 'name': i['name'], 'size': i['size'],
             'sha256': i['sha256'], 'description': i['description']}
            for i in items
        ],
    }
    raw = json.dumps(document, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _lesson_url(lesson):
    course = lesson.section.course
    slug = slugify(clean_text(course.title), allow_unicode=True) or 'default'
    return reverse('courses:lesson_view', kwargs={
        'course_id': course.pk, 'course_slug': slug, 'lesson_id': lesson.pk})


def build_payload(prepared, lesson, user, include_body=True):
    items = []
    for att, size, name in prepared.attachments:
        try:
            digest = file_sha256(att, size)
        except OSError:
            logger.warning('offline: attachment %s unreadable, skipped', att.pk)
            continue
        items.append({
            'id': att.pk,
            'name': name,
            'size': size,
            'sha256': digest,
            'description': normalize_text(att.description),
            'url': reverse('courses:offline_attachment', args=[lesson.pk, att.pk]),
        })
    now = int(time.time())
    course = lesson.section.course
    payload = {
        'ok': True,
        'format': PACKAGE_FORMAT,
        'partition': offline_partition(user),
        'revision': compute_revision(lesson, prepared, items),
        'size_bytes': prepared.size_bytes,
        'issued_at': now,
        'lease_expires_at': now + LEASE_SECONDS,
        'limits': limits(),
        'lesson': {'id': lesson.pk, 'title': lesson.title, 'type': lesson.lesson_type},
    }
    if include_body:
        payload['lesson'].update({
            'description': prepared.description,
            'text': prepared.text,
            'course_id': course.pk,
            'course_title': course.title,
            'lesson_url': _lesson_url(lesson),
        })
        payload['attachments'] = items
    return payload
