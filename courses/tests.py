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

    def test_search_result_urls_include_the_course_slug(self):
        course = Course.objects.create(title='Layout target Django', description='Demo', instructor='Teacher')
        Course.objects.create(title='Not a match', description='Demo', instructor='Teacher')
        search = reverse('courses:search_courses')
        self.client.cookies['django_language'] = 'ar'
        response = self.client.get(search, {'q': 'target Django'})
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, 'value="target Django"')
        self.assertContains(response, reverse('courses:course_details', args=[course.pk, course.slug]))
        self.assertNotContains(response, 'Not a match')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)
        no_results = self.client.get(search, {'q': 'never matches anything'})
        self.assertContains(no_results, 'data-translate="no-results"')
        self.assertNotContains(no_results, reverse('courses:course_details', args=[course.pk, course.slug]))

    def test_details_owner_uses_shared_shell_and_visitor_redirect_is_unchanged(self):
        from django.contrib.auth import get_user_model
        owner = get_user_model().objects.create_user(username='details-owner', role='instructor')
        course = Course.objects.create(title='Seeded course', description='Demo', instructor=owner.username)
        url = reverse('courses:course_details', args=[course.pk, course.slug])
        from django.contrib.auth.views import redirect_to_login
        self.assertRedirects(self.client.get(url), redirect_to_login(url).url, fetch_redirect_response=False)
        self.client.force_login(owner)
        self.client.cookies['django_language'] = 'ar'
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'التقدم في الكورس')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)
        self.assertNotContains(response, 'bootstrap@')
        self.assertNotContains(response, 'coins-chip')
        profile_url = reverse('accounts:profile')
        self.assertContains(response, f'href="{profile_url}"')
        profile = self.client.get(profile_url)
        self.assertContains(profile, 'class="coins-pill"')
        self.assertContains(profile, f'<span>{owner.courses_profile.coins}</span>')
        self.assertNotContains(response, f'checkout/?course_id={course.id}')
