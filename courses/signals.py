from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from .models import UserProfile, LessonRating

User = get_user_model()

@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """E37: البروفايل مش مصدر دور، والإشارة مش بتكتب is_staff في التحديث خالص.

    - عند الإنشاء: بنعمل البروفايل، ولو الدور instructor بنرفع is_staff
      (نفس سلوك الإشارة القديمة عند الإنشاء).
    - بعد كده: مفيش أي كتابة على is_staff. الإشارة القديمة كانت بتقرأ
      profile.role وترفع/تنزّل is_staff على أساسه؛ الحفظة اللي بتغيّر
      User.role مكانتش بتلمسه، فمفيش ترقية جديدة ومفيش سلب صلاحيات.
    """
    if created:
        UserProfile.objects.get_or_create(
            user=instance,
            defaults={'role': 'student', 'coins': 300},
        )
        # E50: this signal no longer grants any privilege. An instructor is created
        # only by approving an InstructorApplication. accounts.User.role is the
        # source of truth; courses.UserProfile.role is synced only for legacy
        # readers such as find_mentor.
        return

    # مفيش أي كتابة على is_staff في التحديث.
    # الإشارة القديمة كانت بتقرأ profile.role في الحفظة دي: لو instructor ترفع is_staff،
    # ولو مش instructor تنزّله. الحفظة اللي بتغيّر User.role لـ instructor مكانتش
    # بتلمس is_staff خالص (لأن البروفايل بيفضل student)، فمفيش ترقية جديدة هنا.
    return


from django.db.models.signals import post_save, post_delete
 
@receiver(post_save, sender=LessonRating)
@receiver(post_delete, sender=LessonRating)
def recalculate_course_average_rating(sender, instance, **kwargs):
    """
    After any LessonRating is saved or deleted, recompute the parent
    Course.average_rating from all ratings in that course.
    Uses a single aggregation query — safe & optimised.
    """
    from django.db.models import Avg
    course = instance.lesson.section.course
    result = LessonRating.objects.filter(
        lesson__section__course=course
    ).aggregate(avg=Avg('rating'))
    course.average_rating = round(result['avg'] or 0, 2)
    course.save(update_fields=['average_rating'])
