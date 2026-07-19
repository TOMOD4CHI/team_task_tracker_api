from django.contrib import admin
from .models import Task, Comment

# Register your models here.
@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ('title', 'project', 'responsible', 'completed', 'created_at')
    list_filter = ('completed', 'project')
    search_fields = ('title', 'description')

admin.site.register(Comment)
    
