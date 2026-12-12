from django.test import TestCase

# Create your tests here.

from django.contrib.auth import get_user_model
from django.test import TestCase


class SkillsMarketTemplatesTests(TestCase):
    """تمبلتس سوق المهارات تتحل من داخل التطبيق بعد توحيد اسم المجلد"""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='market_staff',
            email='market_staff@example.com',
            password='testpass123',
            is_staff=True,
            role='instructor',
        )
        self.client.force_login(self.user)

    def test_skills_list_returns_200(self):
        response = self.client.get('/skills_market/skills/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'skills_market/skills_list.html')

    def test_services_list_returns_200(self):
        response = self.client.get('/skills_market/services/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'skills_market/services_list.html')
