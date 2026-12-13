from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from .models import UserProfile, LessonRating

User = get_user_model()

@receiver(pre_save, sender=User)
def remember_role_before_save(sender, instance, **kwargs):
    """بنسجّل الدور القديم قبل الحفظة عشان نعرف إذا الدور اتغيّر فعلًا."""
    if not instance.pk:
        instance._role_before_save = None
        return
    instance._role_before_save = (
        User.objects.filter(pk=instance.pk).values_list('role', flat=True).first()
    )


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """E37: البروفايل مش مصدر دور، والإشارة مش بتغيّر is_staff لتحت.

    - عند الإنشاء: بنعمل البروفايل وبس (بدون ما نكتب role جواه).
    - بعد كده: لو الدور اتغيّر في نفس الحفظة لـ instructor، بنرفع is_staff
      كسطر متعمّد (عشان المدرس يدخل لوحة التحكم). عكس الاتجاه ممنوع:
      حفظ عادي لمستخدم مبيغيّرش is_staff، عشان ما نسلبهش صلاحياته بالغلط.
    """
    if created:
        UserProfile.objects.get_or_create(
            user=instance,
            defaults={'role': 'student', 'coins': 300},
        )
        if getattr(instance, 'role', None) == 'instructor' and not instance.is_superuser:
            instance.is_staff = True
            instance.is_active = True
            instance.save(update_fields=['is_staff', 'is_active'])
        return

    previous_role = getattr(instance, '_role_before_save', None)
    # السطر الوحيد المسموح: الدور بقى instructor في الحفظة دي => نرفع is_staff
    if (previous_role != 'instructor' and getattr(instance, 'role', None) == 'instructor'
            and not instance.is_superuser and not instance.is_staff):
        instance.is_staff = True
        instance.save(update_fields=['is_staff'])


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
