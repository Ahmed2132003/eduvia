# courses/tests_r21.py
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from courses import tasks
from courses.models import Course, Video
from courses.tasks import ProcessingError, process_video_watermark
from courses.views import VideoForm

HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))
MEDIA = tempfile.mkdtemp(prefix='r21-media-')


@unittest.skipUnless(HAS_FFMPEG, 'ffmpeg not installed')
@override_settings(MEDIA_ROOT=MEDIA)
class VideoPipelineTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._clip_dir = tempfile.mkdtemp(prefix='r21-clip-')
        clip = os.path.join(cls._clip_dir, 'source.mp4')
        subprocess.run(
            ['ffmpeg', '-y', '-f', 'lavfi', '-i', 'testsrc=size=1920x1080:rate=15',

             '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '2',
             '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
             '-c:a', 'aac', clip],
            check=True, capture_output=True)
        with open(clip, 'rb') as fh:
            cls.clip_bytes = fh.read()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._clip_dir, ignore_errors=True)
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        teacher = get_user_model().objects.create_user(username='r21-teacher', role='instructor')
        self.course = Course.objects.create(
            title='R21', description='d', instructor=teacher.username)

    def _make_video(self):
        # The watermark stays off so the test does not depend on installed fonts.
        video = Video.objects.create(
            course=self.course, title='clip', video_url='', description='d', order=1,
            watermark_enabled=False)
        video.source_file.save('clip.mp4', ContentFile(self.clip_bytes), save=True)
        return video

    def _run(self, video):
        return process_video_watermark(video.pk, video.processing_revision)


    def test_real_clip_comes_out_at_most_720p_with_audio(self):
        video = self._make_video()
        self.assertEqual(self._run(video), 'ready')

        video.refresh_from_db()
        self.assertEqual(video.processing_status, 'ready')
        self.assertTrue(video.processed_file)
        self.assertTrue(video.thumbnail)
        self.assertFalse(video.source_file)
        self.assertAlmostEqual(float(video.source_duration_seconds), 2.0, delta=0.6)

        info = tasks._probe(tasks._tool_path(tasks.FFPROBE_BIN), video.processed_file.path)
        self.assertLessEqual(info['height'], 720)
        self.assertLessEqual(info['width'], 1280)
        self.assertTrue(info['has_audio'])

    def test_thumbnail_is_a_non_empty_jpeg_on_disk(self):
        video = self._make_video()
        self._run(video)
        video.refresh_from_db()

        path = video.thumbnail.path
        self.assertTrue(os.path.exists(path))
        self.assertGreater(os.path.getsize(path), 0)
        with open(path, 'rb') as fh:
            self.assertEqual(fh.read(2), b'\xff\xd8')

    def test_oversized_file_fails_before_any_ffmpeg_work(self):
        video = self._make_video()
        source_path = video.source_file.path
        with patch.object(tasks, 'MAX_UPLOAD_BYTES', 1000), \
                patch.object(tasks, '_run_ffmpeg') as run_ffmpeg:
            result = self._run(video)

        self.assertTrue(result.startswith('failed'))
        run_ffmpeg.assert_not_called()
        video.refresh_from_db()
        self.assertEqual(video.processing_status, 'failed')
        self.assertIn('larger than the allowed limit', video.processing_error)
        self.assertFalse(video.processed_file)
        self.assertFalse(video.thumbnail)
        self.assertTrue(os.path.exists(source_path))

    def test_too_long_clip_fails_and_keeps_the_source(self):
        video = self._make_video()
        source_path = video.source_file.path
        with patch.object(tasks, 'MAX_DURATION_SECONDS', 1):
            result = self._run(video)

        self.assertTrue(result.startswith('failed'))
        video.refresh_from_db()
        self.assertEqual(video.processing_status, 'failed')
        self.assertTrue(video.processing_error)
        self.assertFalse(video.processed_file)
        self.assertTrue(os.path.exists(source_path))

    def test_thumbnail_failure_does_not_fail_the_job(self):
        video = self._make_video()
        source_path = video.source_file.path
        with patch.object(tasks, '_make_thumbnail', side_effect=ProcessingError('nope')):
            result = self._run(video)

        self.assertEqual(result, 'ready')

        video.refresh_from_db()
        self.assertEqual(video.processing_status, 'ready')
        self.assertTrue(video.processed_file)
        self.assertFalse(video.thumbnail)
        self.assertFalse(video.source_file)
        self.assertFalse(os.path.exists(source_path))


class VideoFormTests(TestCase):
    def _errors(self, name, size):
        upload = SimpleUploadedFile(name, b'0' * size, content_type='video/mp4')
        form = VideoForm(data={}, files={'source_file': upload})
        form.is_valid()
        return form.errors.get('source_file', [])

    @override_settings(VIDEO_MAX_UPLOAD_BYTES=2 * 1024 * 1024)
    def test_oversized_file_is_refused_with_the_limit_in_megabytes(self):
        errors = self._errors('big.mp4', 3 * 1024 * 1024)
        self.assertEqual(len(errors), 1)
        self.assertIn('ميجابايت', errors[0])
        self.assertIn('2', errors[0])

    @override_settings(VIDEO_MAX_UPLOAD_BYTES=2 * 1024 * 1024)
    def test_exe_upload_is_refused_and_formats_are_listed(self):
        errors = self._errors('virus.exe', 100)
        self.assertEqual(len(errors), 1)
        self.assertIn('MP4', errors[0])
        self.assertIn('WebM', errors[0])

    @override_settings(VIDEO_MAX_UPLOAD_BYTES=2 * 1024 * 1024)
    def test_normal_mp4_under_the_cap_passes_the_source_file_check(self):
        self.assertEqual(list(self._errors('Lesson.MP4', 1024)), [])
