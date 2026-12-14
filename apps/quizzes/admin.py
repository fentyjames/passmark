from django.contrib import admin

from .models import Question, QuestionBank, QuestionTag, Quiz, QuizAttempt


@admin.register(Quiz)
class QuizAdmin(admin.ModelAdmin):
    list_display = ['title', 'exam_type', 'country', 'subject', 'access_tier', 'quiz_type', 'question_count', 'is_published', 'created_at']
    list_filter = ['exam_type', 'country', 'access_tier', 'quiz_type', 'is_published', 'is_active']
    search_fields = ['title', 'description', 'subject', 'topic']


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ['question_text', 'quiz', 'question_type', 'points', 'order', 'is_active']
    list_filter = ['question_type', 'is_active', 'created_at']
    search_fields = ['question_text']


@admin.register(QuizAttempt)
class QuizAttemptAdmin(admin.ModelAdmin):
    list_display = ['quiz', 'student', 'status', 'percentage', 'is_passed', 'started_at']
    list_filter = ['status', 'is_passed', 'started_at']
    search_fields = ['quiz__title', 'student__email']


admin.site.register(QuestionBank)
admin.site.register(QuestionTag)
