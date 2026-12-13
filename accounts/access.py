"""E37 — الدور مصدر واحد: أي قرار "هل المستخدم ده مدرس؟" بيعدّي من هنا.

القاعدة: accounts.User.role هو المصدر الرسمي. is_staff/is_superuser تفضّل
خصائص صلاحيات Django، ومش بديل عن الدور. البروفايل مش مصدر صلاحية خالص.
"""


def is_instructor(user) -> bool:
    """True لو المستخدم مدرس حسب الدور الرسمي.

    - مش مسجل دخول => False
    - سوبر يوزر => True (نفس السلوك اللي كل المسارات كانت بتعمله)
    - غير كده => user.role == 'instructor' وبس، من غير رجوع للبروفايل
    """
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return getattr(user, 'role', None) == 'instructor'


def is_student(user) -> bool:
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    return getattr(user, 'role', None) == 'student'
