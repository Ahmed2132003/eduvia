from django import template
from django.utils.text import slugify
import re
import logging

logger = logging.getLogger(__name__)

register = template.Library()

@register.filter
def custom_slugify(value):
    """
    تنظيف النص وإنشاء slug صالح مع دعم الأحرف العربية.
    إذا كان النص فارغًا أو ينتج slug فارغ، يتم إرجاع 'default-title'.
    """
    if not value or not value.strip():
        logger.debug(f"Empty or invalid title received: {value}")
        return 'default-title'
    # تنظيف النص من الأحرف غير المدعومة مع السماح بالأحرف العربية
    cleaned_text = re.sub(r'[^\w\s\-\u0600-\u06FF]', '', str(value)).strip()
    result = slugify(cleaned_text, allow_unicode=True)
    logger.debug(f"Slugified title: {value} -> {result}")
    return result or 'default-title'


ARABIC_MONTHS = (
    'يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو',
    'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر',
)


@register.filter
def ar_date(value):
    """Arabic date for a datetime: 19 ديسمبر 2026."""
    if not value:
        return ''
    from django.utils import timezone as _tz
    local = _tz.localtime(value)
    return '%d %s %d' % (local.day, ARABIC_MONTHS[local.month - 1], local.year)


@register.filter
def ar_time(value):
    """12-hour time with an Arabic meridiem: 01:23 م (wrap it in a bdi dir=ltr)."""
    if not value:
        return ''
    from django.utils import timezone as _tz
    local = _tz.localtime(value)
    hour = local.hour % 12 or 12
    return '%02d:%02d %s' % (hour, local.minute, 'ص' if local.hour < 12 else 'م')
