"""
Django Signals for Accounts App
"""
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from django.conf import settings

from .models import User


@receiver(post_save, sender=User)
def send_welcome_email(sender, instance, created, **kwargs):
    """Send welcome email to new users."""
    from apps.core import mailer, runtime_config
    if created and instance.email and runtime_config.email()['username']:
        try:
            # through apps.core.mailer so System configuration SMTP settings apply
            mailer.send(
                'Welcome to PassMark Online!',
                f'Hi {instance.first_name},\n\nWelcome to PassMark Online. Your account has been created successfully.\n\nBest regards,\nPassMark Team',
                [instance.email],
                fail_silently=True,
            )
        except Exception:
            pass


@receiver(post_save, sender=User)
def create_default_notification_preferences(sender, instance, created, **kwargs):
    """Set default notification preferences for new users."""
    if created:
        instance.email_notifications = True
        instance.push_notifications = True
        instance.save(update_fields=['email_notifications', 'push_notifications'])
