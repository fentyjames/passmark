from django.contrib import admin

from .models import ExamPaper, ExamPracticeAttempt, ExamQuestion


@admin.register(ExamPaper)
class ExamPaperAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'organization', 'exam_type', 'subject', 'year', 'status', 'created_at')
    list_filter = ('status', 'exam_type', 'source_kind')
    search_fields = ('title', 'subject', 'original_filename')
    readonly_fields = ('file_sha256', 'extracted_text', 'stats')


@admin.register(ExamQuestion)
class ExamQuestionAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'organization', 'exam_type', 'subject', 'topic', 'year', 'origin', 'status')
    list_filter = ('status', 'origin', 'exam_type', 'question_type')
    search_fields = ('stem', 'subject', 'topic')
    raw_id_fields = ('paper', 'diagram', 'duplicate_of', 'created_by', 'reviewed_by')


@admin.register(ExamPracticeAttempt)
class ExamPracticeAttemptAdmin(admin.ModelAdmin):
    list_display = ('student', 'exam_type', 'subject', 'percentage', 'grade', 'submitted_at')
    list_filter = ('exam_type',)
    raw_id_fields = ('student',)

    def has_change_permission(self, request, obj=None):
        return False
