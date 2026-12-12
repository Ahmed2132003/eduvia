# chatbot/services.py
import logging
from html import unescape

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.html import strip_tags

from competitions.models import Competition
from courses.models import Lesson, LessonAttachment, LessonProgress, LessonTask, Section
from groups.models import TeacherGroup
from mentorship.models import MentorshipGroup
from skills_market.models import Service
from workshops.models import LiveSession

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 10

SYSTEM_RULES = (
    'أنت المساعد بتاع منصة Eduvia.\n'
    '- جاوب من الـ CONTEXT المرفق بس.\n'
    '- ممنوع تضيف أي معلومة من بره الـ CONTEXT.\n'
    '- لو المعلومة مش في الـ CONTEXT اكتب بالحرف "المعلومة دي مش موجودة في بيانات المنصة" '
    'واقترح أقرب حاجة موجودة.\n'
    '- متقولش إنك موديل لغة.\n'
    '- رد بالمصري وفي 5 سطور كحد أقصى.'
)

NO_COURSE_CONTEXT = 'مفيش بيانات كورس مرفقة بالسؤال ده.'


class ChatbotError(Exception):
    MESSAGES = {
        'no_key': 'عذراً، خدمة الشات بوت مش متاحة حالياً.',
        'network': 'عذراً، حصلت مشكلة في الاتصال بخدمة الشات بوت. حاول تاني.',
        'empty': 'عذراً، مقدرتش أطلع رد على سؤالك. جرّب تصيغه بشكل تاني.',

    }

    def __init__(self, code):
        self.code = code
        self.message = self.MESSAGES[code]
        super().__init__(self.message)


def _clip(text, limit):
    return ' '.join(unescape(strip_tags(text or '')).split())[:limit]


def course_context(user, course):
    sections = Section.objects.filter(course=course).order_by('order', 'id')
    lessons = list(
        Lesson.objects.filter(section__course=course)
        .order_by('section__order', 'section_id', 'order', 'id')
    )
    # مرفقات المدرب ومرفقات الطالب نفسه فقط
    attachments = LessonAttachment.objects.filter(
        Q(is_instructor_upload=True) | Q(user=user),
        lesson__section__course=course,
    ).order_by('uploaded_at', 'id')
    tasks = LessonTask.objects.filter(lesson__section__course=course).order_by('id')
    completed_ids = set(
        LessonProgress.objects.filter(
            user=user, completed=True, lesson__section__course=course
        ).values_list('lesson_id', flat=True)
    )
    current = next((lesson for lesson in lessons if lesson.id not in completed_ids), None)

    attachment_names = {}

    for attachment in attachments:
        attachment_names.setdefault(attachment.lesson_id, []).append(
            str(attachment.get_display_name())
        )
    task_titles = {}
    for task in tasks:
        task_titles.setdefault(task.lesson_id, []).append(task.title)

    if current:
        current_title = current.title
    elif lessons:
        current_title = 'كل الدروس مكتملة'
    else:
        current_title = 'مفيش دروس لسه'

    lines = [
        f'الكورس: {course.title}',
        f'الوصف: {_clip(course.description, 500)}',
        f'المدرب: {course.instructor}',
        f'التصنيف: {course.get_category_display()}',
        f'المستوى: {course.get_difficulty_display()}',
        f'السعر: {course.price}',
        f'إجمالي الدروس: {len(lessons)}',
        f'الدروس المكتملة للطالب: {len(completed_ids)}',
        f'الدرس الحالي: {current_title}',
        'محتويات الكورس:',
    ]

    # الفهرس الأول عشان العناوين متتقصش لو الـ context عدى السقف
    for section in sections:
        lines.append(f'القسم: {section.title}')
        for lesson in lessons:

            if lesson.section_id != section.id:
                continue
            lines.append(
                f'- {lesson.title} | {lesson.get_type_label()} | {lesson.get_duration_display()}'
            )
            if lesson.id in attachment_names:
                lines.append(f'  المرفقات: {"، ".join(attachment_names[lesson.id])}')
            if lesson.id in task_titles:
                lines.append(f'  المهام: {"، ".join(task_titles[lesson.id])}')

    ordered = sorted(lessons, key=lambda lesson: lesson != current)
    for lesson in ordered:
        description = _clip(lesson.description, 300)
        content = _clip(lesson.content, 800)
        if not (description or content):
            continue
        lines.append(f'تفاصيل الدرس: {lesson.title}')
        if description:
            lines.append(f'الوصف: {description}')
        if content:
            lines.append(f'المحتوى: {content}')

    return '\n'.join(lines)[:settings.CHATBOT_CONTEXT_MAX_CHARS]


def platform_context():
    def when(value):
        return timezone.localtime(value).strftime('%Y-%m-%d %H:%M')

    workshops = [
        (session.title, session.description, f'الموعد: {when(session.start_time)}')
        for session in LiveSession.objects.filter(is_active=True).order_by('start_time', 'id')
    ]
    competitions = [
        (
            competition.title,
            competition.description,
            f'من {when(competition.start_time)} لحد {when(competition.end_time)}',
        )
        for competition in Competition.objects.filter(is_active=True).order_by('start_time', 'id')
    ]
    groups = [
        (group.name or f'جروب {group.category}', '', f'التصنيف: {group.category}')
        for group in TeacherGroup.objects.filter(is_active=True)
        .select_related('category')
        .order_by('-created_at', '-id')
    ]
    services = [
        (service.title, service.description, f'السعر: {service.price_coins} كوين')
        for service in Service.objects.filter(is_active=True).order_by('-created_at', '-id')
    ]
    mentorships = [
        (mentorship.name, mentorship.description, '')
        for mentorship in MentorshipGroup.objects.filter(is_public=True).order_by('-created_at', '-id')
    ]

    index, details = [], []

    for label, items in (
        ('الورش', workshops),
        ('المسابقات', competitions),
        ('جروبات المدرسين', groups),
        ('سوق المهارات', services),
        ('المينتورشيب', mentorships),
    ):
        if not items:
            continue
        index.append(f'{label}: {"، ".join(name for name, _, _ in items)}')
        for name, description, extra in items:
            parts = [name, _clip(description, 150), extra]
            details.append(f'- {label} | {" | ".join(part for part in parts if part)}')

    if not index:
        return ''
    # أسماء كل الأقسام الأول عشان متتقصش لو التفاصيل عدت السقف
    lines = ['فهرس المنصة:', *index, 'التفاصيل:', *details]
    return '\n'.join(lines)[:settings.CHATBOT_CONTEXT_MAX_CHARS]


def build_context(user, course=None):
    if course is None:
        return platform_context() or NO_COURSE_CONTEXT
    return course_context(user, course)


def chat_history(chat):

    recent = (
        chat.messages.exclude(bot_response__in=list(ChatbotError.MESSAGES.values()))
        .order_by('-sent_at', '-id')[:HISTORY_LIMIT // 2]
    )
    history = []
    for message in reversed(list(recent)):
        history.append({'role': 'user', 'text': message.user_message})
        history.append({'role': 'model', 'text': message.bot_response})
    return history


def answer(question, history, user, course=None):
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise ChatbotError('no_key')

    context = build_context(user, course)
    contents = [
        {'role': item['role'], 'parts': [item['text']]}
        for item in history[-HISTORY_LIMIT:]
    ]
    contents.append({'role': 'user', 'parts': [question]})

    try:
        import google.generativeai as genai

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(
            settings.GEMINI_MODEL,
            system_instruction=f'{SYSTEM_RULES}\n\nCONTEXT:\n{context}',
        )
        response = model.generate_content(contents, request_options={'timeout': 15})

    except Exception as exc:
        logger.exception('Gemini request failed')
        raise ChatbotError('network') from exc

    try:
        text = (response.text or '').strip()
    except ValueError as exc:
        raise ChatbotError('empty') from exc

    if not text:
        raise ChatbotError('empty')
    return text
