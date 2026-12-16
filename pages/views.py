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

def robots_txt(request):
    """robots.txt مبني على SITE_URL، ويمنع المناطق اللي وراء تسجيل الدخول."""
    from django.conf import settings
    from django.http import HttpResponse

    lines = [
        'User-agent: *',
        'Allow: /',
        # مناطق المستخدم — مفيش فايدة من فهرستها
        'Disallow: /accounts/',
        'Disallow: /dashboard/',
        'Disallow: /wallet/',
        'Disallow: /notifications/',
        'Disallow: /admin/',
        'Disallow: /api/',
        'Disallow: /payment/',
        '',
        'Sitemap: %s/sitemap.xml' % settings.SITE_URL.rstrip('/'),
    ]
    response = HttpResponse('\n'.join(lines) + '\n', content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'max-age=3600'
    return response


def sitemap_xml(request):
    """sitemap.xml — الهوست من SITE_URL، مش من Host header."""
    from types import SimpleNamespace
    from urllib.parse import urlsplit

    from django.conf import settings
    from django.http import HttpResponse
    from django.template.loader import render_to_string

    from pages.sitemaps import CourseSitemap, StaticViewSitemap

    site = SimpleNamespace(domain=urlsplit(settings.SITE_URL).netloc)
    urls = []
    for cls in (CourseSitemap, StaticViewSitemap):
        urls.extend(cls().get_urls(site=site, protocol='https'))
    xml = render_to_string('pages/sitemap.xml', {'urlset': urls})
    response = HttpResponse(xml, content_type='application/xml')
    # نفس اللي بتعمله view الإطار: الخريطة نفسها مش صفحة تُفهرس
    response['X-Robots-Tag'] = 'noindex'
    response['Cache-Control'] = 'max-age=3600'
    return response


def privacy_view(request):
    return render(request, 'pages/privacy.html')
