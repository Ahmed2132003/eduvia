import re
import unicodedata
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from decouple import config
from django.db import transaction
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from courses.models import Course

from .models import Invoice, Payment

# أشكال الحروف العربية (Presentation Forms) من غير مكتبات إضافية
_FORMS = {}
for _code in range(0xFE80, 0xFEFD):
    _parts = unicodedata.decomposition(chr(_code)).split()
    if _parts:
        _key = ''.join(chr(int(part, 16)) for part in _parts[1:])
        _FORMS.setdefault(_key, {})[_parts[0].strip('<>')] = chr(_code)


def _shape(text):
    text = ''.join(char for char in text if not unicodedata.combining(char))
    units, index = [], 0
    while index < len(text):
        size = 2 if len(text[index:index + 2]) == 2 and text[index:index + 2] in _FORMS else 1

        units.append(text[index:index + size])
        index += size

    shaped = []
    for index, unit in enumerate(units):
        forms = _FORMS.get(unit)
        if not forms:
            shaped.append(unit)
            continue
        previous = _FORMS.get(units[index - 1], {}) if index else {}
        following = _FORMS.get(units[index + 1], {}) if index + 1 < len(units) else {}
        joins_before = 'initial' in previous and 'final' in forms
        joins_after = 'initial' in forms and 'final' in following
        if joins_before and joins_after:
            name = 'medial'
        elif joins_before:
            name = 'final'
        elif joins_after:
            name = 'initial'
        else:
            name = 'isolated'
        shaped.append(forms.get(name, unit))
    return shaped


def _visual(text):
    if not any('\u0600' <= char <= '\u06FF' for char in text):
        return text
    reversed_text = ''.join(reversed(_shape(text)))
    ltr = r'[A-Za-z0-9\u0660-\u0669]'
    return re.sub(
        rf'{ltr}(?:[A-Za-z0-9\u0660-\u0669 .,:/#_-]*{ltr})?',

        lambda match: match.group()[::-1],
        reversed_text,
    )


def _arabic_font():
    candidates = (
        config('INVOICE_FONT_PATH', default=''),
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    )
    for path in candidates:
        if path and Path(path).is_file():
            if 'InvoiceArabic' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('InvoiceArabic', path))
            return 'InvoiceArabic'
    return None


def ensure_invoice(payment):
    """فاتورة واحدة لكل دفعة اتدفعت (حتى لو اتعمل لها استرداد بعدين)."""
    if payment.status not in (Payment.Status.PAID, Payment.Status.REFUNDED):
        return None
    with transaction.atomic():
        invoice, created = Invoice.objects.get_or_create(
            payment=payment,
            defaults={'number': uuid4().hex, 'total': payment.amount},
        )
        if created:
            invoice.number = f'INV-{invoice.pk:06d}'
            invoice.save(update_fields=['number'])
    return invoice



def invoice_description(payment):
    if payment.purpose == Payment.Purpose.COURSE:
        course = Course.objects.filter(id=payment.object_id).first()
        title = getattr(course, 'title', None) or f'#{payment.object_id}'
        return f'Course: {title}'
    return f'Group subscription #{payment.object_id}'


def build_invoice_pdf(invoice):
    payment = invoice.payment
    buffer = BytesIO()
    width, height = A4
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setTitle(invoice.number)
    arabic_font = _arabic_font()
    value_font = arabic_font or 'Helvetica'

    pdf.setFont('Helvetica-Bold', 22)
    pdf.drawString(60, height - 80, 'Invoice')
    if arabic_font:
        pdf.setFont(arabic_font, 22)
        pdf.drawRightString(width - 60, height - 80, _visual('فاتورة'))
    pdf.line(60, height - 100, width - 60, height - 100)

    rows = (
        ('Invoice number', 'رقم الفاتورة', invoice.number),
        ('Date', 'التاريخ', timezone.localtime(invoice.issued_at).strftime('%Y-%m-%d')),
        ('Description', 'الوصف', invoice_description(payment)[:80]),
        ('Tax', 'الضريبة', f'{invoice.tax:.2f} {payment.currency}'),
        ('Amount', 'المبلغ', f'{invoice.total:.2f} {payment.currency}'),
    )

    y = height - 140
    for english, arabic, value in rows:
        pdf.setFont('Helvetica-Bold', 12)
        pdf.drawString(60, y, english)
        if arabic_font:
            pdf.setFont(arabic_font, 12)
            pdf.drawRightString(width - 60, y, _visual(arabic))
        pdf.setFont(value_font, 12)
        pdf.drawCentredString(width / 2, y - 22, _visual(value))
        y -= 60

    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
