"""خرائط الموقع — كل ما يُفهرس مبني على SITE_URL وليس هوست ثابت."""
from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from courses.models import Course

# صفحات الكورس دلوقتي @login_required — راجع pages/sitemaps.py قبل ما تخليها True
COURSE_PAGES_ARE_PUBLIC = False


class CourseSitemap(Sitemap):
    """صفحات الكورسات العامة."""

    changefreq = 'weekly'
    priority = 0.8
    limit = 5000

    def items(self):
        # صفحة الكورس محمية بـ @login_required، يعني الزائر المجهول بيترحّل لتسجيل الدخول.
        # إدراجها في الـ sitemap كان هيبعت الجوجل لصفحة مش متاحة، فبنرجّع فاضي لحد
        # ما صفحات الكورسات تبقى عامة فعلاً.
        if not COURSE_PAGES_ARE_PUBLIC:
            return Course.objects.none()
        return Course.objects.all().order_by('-id')

    def lastmod(self, obj):
        # آخر تعديل حقيقي للكورس، مش "الآن" في كل طلب
        return obj.created_at

    def location(self, obj):
        # نفس المسار اللي بيستخدمه الموقع فعلاً، مش مسار مخترع
        return reverse('courses:course_details', args=[obj.id, obj.get_slug()])


class StaticViewSitemap(Sitemap):
    """الصفحات الثابتة المهمة."""

    changefreq = 'monthly'
    priority = 0.6

    def items(self):
        return ['home', 'about', 'contact_us', 'courses:courses']

    def location(self, name):
        return reverse(name)


def sitemap_index_urls():
    """عناوين مطلقة لخرائط الموقع، مبنية من SITE_URL."""
    return [settings.SITE_URL + reverse('sitemap')]
