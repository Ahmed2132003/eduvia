from importlib import import_module
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import PerformanceReport
from .tasks import send_dashboard_report
from .utils import analyze_user_performance

to_json = import_module('performance_analysis.migrations.0002_report_json').to_json


class PerformanceReportTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='report_user',
            email='report_user@example.com',
            password='test-pass-123',
        )
        self.client.force_login(self.user)

    @patch('performance_analysis.views.can_access_performance_analysis', return_value=True)
    def test_download_report_returns_pdf(self, mock_access):
        report = PerformanceReport.objects.create(
            user=self.user,
            performance_summary=analyze_user_performance(self.user),
            recommendations=[{'course': 'Python Basics', 'reason': 'Improve programming skills'}],
        )

        response = self.client.get(
            reverse('performance_analysis:download_report', args=[report.report_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')

    def test_task_stores_json_values(self):
        send_dashboard_report(self.user.id)

        report = PerformanceReport.objects.get(user=self.user)
        self.assertIsInstance(report.performance_summary, dict)
        self.assertIsInstance(report.recommendations, list)


class ReportConversionTests(TestCase):
    def test_converts_json_text(self):
        self.assertEqual(to_json('{"score": 90, "done": true}'), {'score': 90, 'done': True})

    def test_converts_python_literal_text(self):
        self.assertEqual(
            to_json("{'score': 90, 'done': True, 'note': None}"),
            {'score': 90, 'done': True, 'note': None},
        )
        self.assertEqual(to_json("['رياضيات: مراجعة']"), ['رياضيات: مراجعة'])

    def test_invalid_values_become_empty_dict(self):
        values = [
            '',
            None,
            'not valid data',
            "__import__('os').system('echo test')",
            "{'when': datetime.datetime(2026, 1, 1)}",
            "{'score': Decimal('1.5')}",
            "{'items': {1, 2}}",
            '{"score": NaN}',
        ]
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(to_json(value), {})
