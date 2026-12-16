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