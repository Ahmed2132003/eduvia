import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('courses', '0024_video_upload_processing'),
    ]

    operations = [
        migrations.CreateModel(
            name='LessonAIUsage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day', models.DateField()),
                ('scope', models.CharField(max_length=40)),
                ('count', models.PositiveIntegerField(default=0)),
            ],
        ),
        migrations.CreateModel(
            name='LessonAIContent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('summary', 'Summary'), ('questions', 'Practice questions')], max_length=16)),
                ('payload', models.JSONField(blank=True, default=dict)),
                ('model_name', models.CharField(blank=True, max_length=100)),
                ('source_hash', models.CharField(blank=True, max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('generated_at', models.DateTimeField(blank=True, null=True)),
                ('claim_token', models.CharField(blank=True, max_length=32)),
                ('claim_expires_at', models.DateTimeField(blank=True, null=True)),
                ('lesson', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='ai_contents', to='courses.lesson')),
            ],
        ),
        migrations.AddConstraint(
            model_name='lessonaiusage',
            constraint=models.UniqueConstraint(fields=('day', 'scope'), name='uniq_ai_usage_day_scope'),
        ),
        migrations.AddConstraint(
            model_name='lessonaicontent',
            constraint=models.UniqueConstraint(fields=('lesson', 'kind'), name='uniq_lesson_ai_kind'),
        ),
    ]
