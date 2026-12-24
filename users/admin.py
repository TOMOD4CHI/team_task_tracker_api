from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .forms import ThrottledAdminLoginForm
from .models import CustomUser


# Register your models here.
admin.site.register(CustomUser, UserAdmin)
admin.site.login_form = ThrottledAdminLoginForm