from django.shortcuts import render

def home_view(request):
    """الصفحة الرئيسية — كل رقم على الصفحة محسوب من الداتابيز."""
    from django.contrib.auth import get_user_model
    from courses.models import Course

    context = {
        'course_count': Course.objects.count(),
        'student_count': get_user_model().objects.filter(role='student').count(),
    }
    return render(request, 'pages/home.html', context)
def about_us_view(request):
    return render(request, 'pages/about_us.html')
def contact_us_view(request):
    return render(request, 'pages/contact_us.html')