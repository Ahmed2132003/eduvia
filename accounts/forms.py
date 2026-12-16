from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User

class RegistrationForm(UserCreationForm):
    # E37: التسجيل العام بيعمل طالب دايمًا. الدور مش بيتاخد من الفورم — أي حد
    # كان يقدر يسجّل نفسه instructor وبيتحول لحساب staff فعّال من غير تأكيد إيميل.
    # حسابات المدرسين بتتعمل من الأدمن.

    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']
        widgets = {'email': forms.EmailInput(attrs={'autocomplete': 'email', 'dir': 'ltr'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('password1', 'password2'):
            self.fields[name].widget.attrs.update({'autocomplete': 'new-password', 'dir': 'ltr'})

from django import forms
from .models import Profile

class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ['full_name', 'profile_picture', 'date_of_birth']
        widgets = {
            'date_of_birth': forms.DateInput(attrs={'type': 'date'}),
            'profile_picture': forms.URLInput(attrs={'placeholder': 'Enter image URL (e.g., https://i.postimg.cc/...)'}),
        }
from django import forms
from .models import UserMessage

class MessageForm(forms.ModelForm):
    class Meta:
        model = UserMessage
        fields = ['content', 'file']
        widgets = {
            'content': forms.Textarea(attrs={'rows': 3}),
        }


import re  # noqa: E402

from django import forms  # noqa: E402

from .models import InstructorApplication  # noqa: E402

_PHONE_RE = re.compile(r'^\+?[0-9 \-]{8,20}$')


class InstructorApplicationForm(forms.ModelForm):
    class Meta:
        model = InstructorApplication
        fields = ['full_name', 'phone_number', 'headline', 'bio',
                  'experience_years', 'portfolio_url']
        labels = {
            'full_name': 'الاسم الكامل',
            'phone_number': 'رقم الهاتف',
            'headline': 'ما الذي تدرّسه؟ (سطر واحد)',
            'bio': 'نبذة عنك وعن خبرتك',
            'experience_years': 'سنوات الخبرة',
            'portfolio_url': 'رابط أعمالك (اختياري)',
        }
        widgets = {
            'bio': forms.Textarea(attrs={'rows': 6}),
            'phone_number': forms.TextInput(attrs={'dir': 'ltr', 'inputmode': 'tel'}),
            'portfolio_url': forms.URLInput(attrs={'dir': 'ltr'}),
            'experience_years': forms.NumberInput(attrs={'min': 0, 'max': 60}),
        }

    def clean_full_name(self):
        value = ' '.join(self.cleaned_data['full_name'].split())
        if len(value) < 3:

            raise forms.ValidationError('اكتب اسمك الكامل.')
        return value

    def clean_phone_number(self):
        value = self.cleaned_data['phone_number'].strip()
        if not _PHONE_RE.match(value):
            raise forms.ValidationError('اكتب رقم هاتف صحيحًا بالأرقام الإنجليزية.')
        return value

    def clean_headline(self):
        return ' '.join(self.cleaned_data['headline'].split())

    def clean_bio(self):
        value = self.cleaned_data['bio'].strip()
        if len(value) < 20:
            raise forms.ValidationError('اكتب نبذة لا تقل عن 20 حرفًا.')
        return value

    def clean_experience_years(self):
        value = self.cleaned_data['experience_years']
        if value > 60:
            raise forms.ValidationError('أدخل رقمًا بين 0 و60.')
        return value

    def clean_portfolio_url(self):
        value = self.cleaned_data.get('portfolio_url', '')
        if value and not value.lower().startswith(('http://', 'https://')):
            raise forms.ValidationError('الرابط يجب أن يبدأ بـ http أو https.')
        return value
