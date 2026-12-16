"""E48: one filter/sort pipeline shared by the catalogue and search views.

Pure: it reads a mapping with .get (a QueryDict or a dict) and a base
queryset, and returns the filtered queryset plus the filters that were
actually applied. Invalid values are ignored, never an error.
"""
from collections import namedtuple
from decimal import Decimal, InvalidOperation

from django.db.models import Count, F, Q

SORTS = ('newest', 'rating', 'students')
DEFAULT_SORT = 'newest'
PRICE_MODES = ('free', 'paid')
MAX_PRICE = Decimal('1000000000')
MAX_TEXT = 100

Result = namedtuple('Result', 'queryset applied')

DIFFICULTY_AR = {'beginner': 'مبتدئ', 'intermediate': 'متوسط', 'advanced': 'متقدم'}
CATEGORY_AR = {'programming': 'برمجة', 'english': 'لغة إنجليزية', 'math': 'رياضيات'}


def _choices(model, field):
    return [c[0] for c in model._meta.get_field(field).choices]


def _text(params, key):
    value = params.get(key, '')
    return value.strip()[:MAX_TEXT] if isinstance(value, str) else ''



def _money(params, key):
    raw = _text(params, key)
    try:
        value = Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value < 0 or value >= MAX_PRICE:
        return None
    return value


def options(model):
    """(value, Arabic label) lists for the form, limited to real model choices."""
    return {
        'difficulties': [(v, DIFFICULTY_AR.get(v, v)) for v in _choices(model, 'difficulty')],
        'categories': [(v, CATEGORY_AR.get(v, v)) for v in _choices(model, 'category')],
        'prices': [('', 'الكل'), ('free', 'مجاني'), ('paid', 'مدفوع')],
        'sorts': [('newest', 'الأحدث'), ('rating', 'الأعلى تقييمًا'), ('students', 'الأكثر طلابًا')],
    }


def apply_catalog(params, queryset):
    model = queryset.model
    applied = {'q': '', 'difficulty': '', 'category': '', 'price': '',
               'min_price': '', 'max_price': '', 'instructor': '', 'sort': DEFAULT_SORT}

    q = _text(params, 'q')
    if q:
        applied['q'] = q
        queryset = queryset.filter(
            Q(title__icontains=q) | Q(description__icontains=q) | Q(category__icontains=q))


    difficulty = _text(params, 'difficulty')
    if difficulty in _choices(model, 'difficulty'):
        applied['difficulty'] = difficulty
        queryset = queryset.filter(difficulty=difficulty)

    category = _text(params, 'category')
    if category in _choices(model, 'category'):
        applied['category'] = category
        queryset = queryset.filter(category=category)

    price = _text(params, 'price')
    if price == 'free':
        applied['price'] = price
        queryset = queryset.filter(price=0)
    elif price == 'paid':
        applied['price'] = price
        queryset = queryset.filter(price__gt=0)

    low = _money(params, 'min_price')
    if low is not None:
        applied['min_price'] = format(low, 'f')
        queryset = queryset.filter(price__gte=low)
    high = _money(params, 'max_price')
    if high is not None:
        applied['max_price'] = format(high, 'f')
        queryset = queryset.filter(price__lte=high)

    instructor = _text(params, 'instructor')
    if instructor:
        applied['instructor'] = instructor
        # exact username on the legacy text field or the FK's username; no match = empty
        queryset = queryset.filter(

            Q(instructor=instructor) | Q(instructor_user__username=instructor))

    sort = _text(params, 'sort')
    if sort not in SORTS:
        sort = DEFAULT_SORT
    applied['sort'] = sort
    if sort == 'rating':
        queryset = queryset.order_by('-average_rating', '-created_at', '-id')
    elif sort == 'students':
        # distinct counts: the two joins would otherwise multiply each other
        queryset = queryset.annotate(
            cat_students_a=Count('enrollments', distinct=True),
            cat_students_b=Count('enrollments_v2', filter=Q(enrollments_v2__is_active=True),
                                 distinct=True),
        ).annotate(cat_students=F('cat_students_a') + F('cat_students_b')
                   ).order_by('-cat_students', '-created_at', '-id')
    else:
        queryset = queryset.order_by('-created_at', '-id')

    return Result(queryset, applied)
