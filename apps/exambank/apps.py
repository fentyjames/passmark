from django.apps import AppConfig


class ExamBankConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.exambank'
    verbose_name = 'Past examination question bank'

    def ready(self):
        from . import signals  # noqa: F401 (connects the receivers)
