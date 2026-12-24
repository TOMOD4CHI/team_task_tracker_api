from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .forms import ThrottledAdminLoginForm
from .models import CustomUser


# Register your models here.
@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = ('email', 'username', 'email_verified', 'is_staff')
    fieldsets = (*UserAdmin.fieldsets, ('Email', {'fields': ('email_verified',)}))
    add_fieldsets = (
        (None, {'fields': ('email', 'email_verified')}),
        *UserAdmin.add_fieldsets,
    )


admin.site.login_form = ThrottledAdminLoginForm
admin.site.site_header = admin.site.site_title = 'Team Task Tracker'
