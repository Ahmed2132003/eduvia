# chatbot/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages as django_messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from courses.models import Course
from .models import BotChat, BotMessage
from django.utils import timezone
from django.conf import settings
from . import services
import os

from django.utils.translation import gettext
from access_control import can_access_chatbot, ACCESS_DENIED_MESSAGE


@login_required
def chatbot_page(request, chat_id=None, course_id=None):
    # ---- مساعد الكورس: التحقق من التسجيل ----
    course = None
    if course_id is not None:
        course = get_object_or_404(Course, id=course_id)
        from courses.views import is_enrolled_in_course
        if not is_enrolled_in_course(request.user, course):
            course_denied_message = gettext(
                'You need to enrol in this course before you can use its assistant.'
            )
            if request.method == 'POST':
                return JsonResponse({'error': course_denied_message}, status=403)
            django_messages.error(request, course_denied_message)
            return redirect('courses:courses')
    # ---- التحقق من أهلية المستخدم ----
    if course is None and not can_access_chatbot(request.user):
        if request.method == 'POST':
            return JsonResponse(
                {"detail": ACCESS_DENIED_MESSAGE},
                status=403
            )
        return render(request, 'chatbot/chatbot.html', {
            'access_denied': True,
            'access_denied_message': ACCESS_DENIED_MESSAGE,
            'chats': [],
            'current_chat': None,
            'messages': [],
            'daily_message_count': 0,
            'daily_limit': 0,
        })

    # ---- جلب المحادثة الحالية ----
    course_scope = {'course': course} if course else {'course__isnull': True}
    session_key = f'current_chat_id_course_{course.id}' if course else 'current_chat_id'
    if chat_id:
        current_chat = BotChat.objects.filter(
            id=chat_id, user=request.user, **course_scope
        ).first()
        if not current_chat:
            return redirect('chatbot:chatbot_page')
        messages = BotMessage.objects.filter(chat=current_chat).order_by('sent_at')
    else:
        current_chat_id = request.session.get(session_key)
        if current_chat_id:
            current_chat = BotChat.objects.filter(
                id=current_chat_id, user=request.user, **course_scope
            ).first()
            if current_chat:
                messages = BotMessage.objects.filter(chat=current_chat).order_by('sent_at')
            else:
                current_chat = None
                messages = []
        else:
            current_chat = None
            messages = []

    chats = BotChat.objects.filter(user=request.user, **course_scope).order_by('-created_at')

    # ---- حساب عدد الرسائل اليومية (حد ثابت = 20 رسالة/يوم) ----
    today = timezone.localdate()   # Cairo, same clock as sent_at__date
    daily_message_count = BotMessage.objects.filter(
        chat__user=request.user,
        sent_at__date=today
    ).count()
    daily_limit = settings.CHATBOT_DAILY_LIMIT

    if request.method == 'POST':
        if daily_message_count >= daily_limit:
            return JsonResponse({'error': 'لقد تجاوزت الحد اليومي للرسائل.'}, status=429)

        user_message = (request.POST.get('user_message') or request.POST.get('message') or '').strip()
        if not user_message:
            return JsonResponse({'error': 'لا يمكن أن تكون الرسالة فارغة.'}, status=400)

        # إنشاء محادثة جديدة إن لم تكن موجودة
        if not current_chat:
            current_chat = BotChat.objects.create(
                user=request.user,
                course=course,
                title=user_message[:50]
            )
            request.session[session_key] = current_chat.id

        error_data = {}
        try:
            bot_response = services.answer(
                user_message,
                services.chat_history(current_chat),
                request.user,
                course=course,
            )
        except services.ChatbotError as exc:
            bot_response = exc.message
            error_data = {'error': exc.message, 'code': exc.code}

        BotMessage.objects.create(
            chat=current_chat,
            user_message=user_message,
            bot_response=bot_response
        )

        return JsonResponse({
            **error_data,
            'response': bot_response,
            'chat_id': current_chat.id,
            'chat_title': current_chat.title
        })

    context = {
        'access_denied': False,
        'chats': chats,
        'current_chat': current_chat,
        'current_course': course,
        'messages': messages,
        'daily_message_count': daily_message_count,
        'daily_limit': daily_limit,
    }
    return render(request, 'chatbot/chatbot.html', context)