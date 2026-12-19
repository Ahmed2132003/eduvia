"""E35 — معالجة الفيديو المرفوع: تحويل لـ MP4 + watermark باسم المنصة.

المهمة بتشتغل على (video_id, revision). أي مهمة بتلاقي الـ revision اتغيّر
بترجع من غير ما تلمس الصف، فمهمة قديمة مستحيل تكتب فوق رفع أحدث.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile

from celery import shared_task
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

FFMPEG_BIN = getattr(settings, 'FFMPEG_BIN', 'ffmpeg')
FFPROBE_BIN = getattr(settings, 'FFPROBE_BIN', 'ffprobe')
PROCESS_TIMEOUT_SECONDS = getattr(settings, 'VIDEO_PROCESS_TIMEOUT', 60 * 60)
MAX_DURATION_SECONDS = getattr(settings, 'VIDEO_MAX_DURATION', 2 * 60 * 60)
MAX_WIDTH = getattr(settings, 'VIDEO_MAX_WIDTH', 1280)
MAX_HEIGHT = getattr(settings, 'VIDEO_MAX_HEIGHT', 720)
MAX_UPLOAD_BYTES = getattr(settings, 'VIDEO_MAX_UPLOAD_BYTES', 524288000)
THUMBNAIL_AT_SECONDS = getattr(settings, 'VIDEO_THUMBNAIL_AT_SECONDS', 3)
THUMBNAIL_HEIGHT = getattr(settings, 'VIDEO_THUMBNAIL_HEIGHT', 360)
WATERMARK_TEXT = getattr(settings, 'VIDEO_WATERMARK_TEXT', 'Eduvia')
WATERMARK_OPACITY = getattr(settings, 'VIDEO_WATERMARK_OPACITY', 0.35)


class ProcessingError(Exception):
    """فشل دائم في المعالجة — الرسالة بتتخزن للمدرس."""


def _tool_path(binary):
    """أدوات المعالجة لازم تكون موجودة في بيئة الـ worker نفسها، مش على الويب بس."""
    found = shutil.which(binary) or (binary if os.path.isfile(binary) else None)
    if not found:
        raise ProcessingError('Video processing tools are not available on this server.')
    return found


def _probe(ffprobe, path):
    """بيقرأ مدة الفيديو وأبعاده — المصدر الوحيد الموثوق للنوع والمحتوى."""
    cmd = [
        ffprobe, '-v', 'error', '-print_format', 'json',
        '-show_streams', '-show_format', path,
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        raise ProcessingError('The uploaded file could not be inspected.')
    if out.returncode != 0:
        raise ProcessingError('The uploaded file is not a readable video.')

    import json
    try:
        data = json.loads(out.stdout.decode('utf-8', 'replace') or '{}')
    except ValueError:
        raise ProcessingError('The uploaded file is not a readable video.')

    streams = data.get('streams') or []
    video_streams = [s for s in streams if s.get('codec_type') == 'video']
    if not video_streams:
        raise ProcessingError('The uploaded file has no video stream.')

    duration = 0.0
    for candidate in (data.get('format', {}).get('duration'), video_streams[0].get('duration')):
        try:
            duration = float(candidate)
            break
        except (TypeError, ValueError):
            continue
    if duration <= 0:
        raise ProcessingError('The uploaded file has no usable duration.')
    if duration > MAX_DURATION_SECONDS:
        raise ProcessingError('The video is longer than the allowed limit.')

    stream = video_streams[0]
    return {
        'duration': duration,
        'width': int(stream.get('width') or 0),
        'height': int(stream.get('height') or 0),
        'has_audio': any(s.get('codec_type') == 'audio' for s in streams),
    }


def _watermark_filter(width, height):
    """فلتر ثابت مبني من إعدادات المنصة بس — مفيش أي نص من المدرس بيدخل هنا."""
    text = (WATERMARK_TEXT or '').replace('\\', '').replace("'", '').replace(':', '')
    font_size = max(16, int((height or 720) * 0.028))
    margin = max(12, int((width or 1280) * 0.02))
    return (
        "drawtext=text='%s':fontcolor=white@%.2f:fontsize=%d:"
        "x=w-tw-%d:y=h-th-%d:box=1:boxcolor=black@0.25:boxborderw=8"
        % (text, WATERMARK_OPACITY, font_size, margin, margin)
    )


def _make_thumbnail(ffmpeg, source_path, output_path, at_seconds, height):
    """صورة مصغرة من إطار واحد — أي فشل هنا بيترمي ProcessingError."""
    cmd = [
        ffmpeg, '-ss', str(at_seconds), '-i', source_path,
        '-frames:v', '1', '-vf', 'scale=-2:%d' % int(height),
        '-q:v', '4', '-y', output_path,
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, timeout=PROCESS_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        raise ProcessingError('The thumbnail could not be generated.')
    except OSError:
        raise ProcessingError('The thumbnail could not be generated.')
    if result.returncode != 0:
        logger.warning('ffmpeg thumbnail failed: %s', result.stderr[-1000:])
        raise ProcessingError('The thumbnail could not be generated.')
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise ProcessingError('The thumbnail could not be generated.')


def _run_ffmpeg(ffmpeg, source_path, output_path, watermark_enabled, probe):
    """تحويل واحد: H.264/yuv420p/AAC + faststart، وبـ watermark لو مفعّل."""
    scale = (
        "scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease:"
        "force_divisible_by=2" % (MAX_WIDTH, MAX_HEIGHT)
    )
    vf = scale
    if watermark_enabled:
        vf = scale + ',' + _watermark_filter(probe.get('width'), probe.get('height'))

    cmd = [
        ffmpeg, '-y', '-i', source_path,
        '-vf', vf,
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
        '-movflags', '+faststart',
    ]
    if probe.get('has_audio'):
        cmd += ['-c:a', 'aac', '-b:a', '128k']
    else:
        cmd += ['-an']
    cmd.append(output_path)

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=PROCESS_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        raise ProcessingError('Video processing took too long and was stopped.')
    except OSError:
        raise ProcessingError('Video processing tools failed to start.')
    if result.returncode != 0:
        logger.warning('ffmpeg failed for %s: %s', output_path, result.stderr[-2000:])
        raise ProcessingError('The video could not be converted.')
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise ProcessingError('The converted video is empty.')


@shared_task(bind=True, max_retries=0)
def process_video_watermark(self, video_id, revision):
    """بيحوّل الفيديو المرفوع وبيحط الـ watermark، وبينشر الناتج بعد التحقق منه."""
    from courses.models import Video

    video = Video.objects.filter(pk=video_id).first()
    if video is None:
        return 'missing'
    if revision and video.processing_revision != revision:
        # مهمة قديمة: صاحبها رفع نسخة أحدث
        return 'stale'
    if video.processing_status == Video.STATUS_READY and video.processed_file:
        return 'already-ready'

    claimed = Video.objects.filter(
        pk=video_id, processing_revision=revision, processing_status=Video.STATUS_PENDING,
    ).update(processing_status=Video.STATUS_PROCESSING)
    if not claimed:
        # حد تاني خد المهمة أو الحالة اتغيّرت
        return 'not-pending'

    tmp_dir = tempfile.mkdtemp(prefix='eduvia-video-')
    try:
        ffmpeg = _tool_path(FFMPEG_BIN)
        ffprobe = _tool_path(FFPROBE_BIN)

        if not video.source_file:
            raise ProcessingError('There is no uploaded file to process.')
        if video.source_file.size > MAX_UPLOAD_BYTES:
            raise ProcessingError('The uploaded file is larger than the allowed limit.')

        source_path = os.path.join(tmp_dir, 'source')
        with video.source_file.open('rb') as src, open(source_path, 'wb') as dst:
            shutil.copyfileobj(src, dst)

        probe = _probe(ffprobe, source_path)
        output_path = os.path.join(tmp_dir, 'output.mp4')
        _run_ffmpeg(ffmpeg, source_path, output_path, video.watermark_enabled, probe)

        # التحقق قبل النشر: كود خروج ناجح لوحده مش دليل
        out_probe = _probe(ffprobe, output_path)
        tolerance = max(2.0, probe['duration'] * 0.05)
        if abs(out_probe['duration'] - probe['duration']) > tolerance:
            raise ProcessingError('The converted video does not match the source length.')
        if os.path.getsize(output_path) < 1024:
            raise ProcessingError('The converted video is too small to be usable.')

        name = 'course_videos/processed/video-%s-%s.mp4' % (video.pk, revision or 'rev')
        from django.core.files import File
        with open(output_path, 'rb') as fh:
            video.processed_file.save(name.split('/')[-1], File(fh), save=False)

        # R21: صورة مصغرة — فشلها مش سبب لرفض الفيديو، بس بيتسجل
        thumbnail_name = ''
        try:
            thumb_path = os.path.join(tmp_dir, 'thumb.jpg')
            at_seconds = min(THUMBNAIL_AT_SECONDS, max(1, int(probe['duration'] / 2)))
            _make_thumbnail(ffmpeg, output_path, thumb_path, at_seconds, THUMBNAIL_HEIGHT)
            with open(thumb_path, 'rb') as fh:
                video.thumbnail.save(
                    'video-%s-%s.jpg' % (video.pk, revision or 'rev'), File(fh), save=False)
            thumbnail_name = video.thumbnail.name
        except ProcessingError as exc:
            logger.warning('Thumbnail skipped for video %s: %s', video_id, exc)
            thumbnail_name = ''

        # النشر بس لو النسخة لسه هي الحالية
        published = Video.objects.filter(
            pk=video_id, processing_revision=revision,
        ).update(
            processed_file=video.processed_file.name,
            thumbnail=thumbnail_name,
            source_file='',
            processing_status=Video.STATUS_READY,
            processing_error='',
            processed_at=timezone.now(),
            source_duration_seconds=out_probe['duration'],
        )
        if not published:
            video.processed_file.delete(save=False)
            if thumbnail_name:
                video.thumbnail.delete(save=False)
            return 'stale-at-publish'
        # R21: الملف الأصلي بيتشال بعد ما الناتج اتخزن ونُشر بنجاح بس
        try:
            video.source_file.delete(save=False)
        except Exception:
            logger.warning('Could not delete the original upload for video %s', video_id)
        return 'ready'
    except ProcessingError as exc:
        Video.objects.filter(pk=video_id, processing_revision=revision).update(
            processing_status=Video.STATUS_FAILED,
            processing_error=str(exc)[:500],
        )
        return 'failed: %s' % exc
    except Exception as exc:  # noqa: BLE001 - أي خطأ غير متوقع بيتسجل كفشل مفهوم
        logger.exception('Unexpected video processing error for video %s', video_id)
        Video.objects.filter(pk=video_id, processing_revision=revision).update(
            processing_status=Video.STATUS_FAILED,
            processing_error='Video processing failed unexpectedly.',
        )
        return 'failed: unexpected (%s)' % type(exc).__name__
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
