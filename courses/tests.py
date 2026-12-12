from django.test import TestCase
from django.urls import reverse

from .models import Course


class CourseCatalogLayoutTests(TestCase):
    def test_catalog_uses_shared_layout_and_real_count(self):
        self.client.cookies['django_language'] = 'ar'
        url = reverse('courses:courses')
        empty = self.client.get(url)
        self.assertContains(empty, 'data-testid="course-count">0</div>')
        for index in range(2):
            Course.objects.create(title=f'Layout course {index}', description='Demo', instructor='Teacher')
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, "الكورسات المتاحة")
        self.assertContains(response, 'data-testid="course-count">2</div>')
        self.assertContains(response, 'data-enrolled="false"', count=2)
        self.assertContains(response, reverse('courses:search_courses'))
        self.assertContains(response, 'name="q"')
        self.assertContains(response, 'filterCards(')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)
