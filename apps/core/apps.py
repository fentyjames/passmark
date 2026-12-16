from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.core'
    verbose_name = 'Core'

    def ready(self):
        from apps.core import branding, contact_box, faq, hero_services  # noqa: F401  (cache-busting signals)
