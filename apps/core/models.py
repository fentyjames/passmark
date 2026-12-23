import os
import time
import uuid
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


def partner_logo_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    timestamp = int(time.time())
    unique_suffix = uuid.uuid4().hex[:12]
    return f"partners/{timestamp}_{unique_suffix}{ext}"


def _validated_image_upload_path(subdir, filename):
    ext = os.path.splitext(filename)[1].lower()
    if not ext or ext not in ('.jpg', '.jpeg', '.png', '.webp'):
        ext = '.jpg'
    return f"{subdir}/{uuid.uuid4().hex}{ext}"


def staff_photo_upload_path(instance, filename):
    return _validated_image_upload_path("staff", filename)


def about_banner_upload_path(instance, filename):
    return _validated_image_upload_path("about", filename)


class ActiveHomepageQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True, is_deleted=False).order_by('display_order', '-created_at')

    def homepage(self):
        return self.filter(is_active=True, is_deleted=False, show_on_homepage=True).order_by('display_order', '-created_at')


class ActiveHomepageManager(models.Manager):
    queryset_class = ActiveHomepageQuerySet

    def get_queryset(self):
        return self.queryset_class(self.model, using=self._db)

    def active(self):
        return self.get_queryset().active()

    def homepage(self):
        return self.get_queryset().homepage()


class PartnerOrganizationQuerySet(ActiveHomepageQuerySet):
    pass


class PartnerOrganizationManager(ActiveHomepageManager):
    queryset_class = PartnerOrganizationQuerySet


class PartnerOrganization(models.Model):
    """Admin-managed partner, donor, or affiliated organization shown on the public
    homepage strip and dedicated /partners/ listing page.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, verbose_name=_("Partner Name"))
    logo = models.ImageField(upload_to=partner_logo_upload_path, verbose_name=_("Logo Image"))
    website_url = models.URLField(max_length=500, blank=True, default='', verbose_name=_("Website URL"))
    description = models.TextField(blank=True, default='', verbose_name=_("Description"))
    display_order = models.PositiveIntegerField(default=0, db_index=True, verbose_name=_("Display Order"))
    is_active = models.BooleanField(default=True, db_index=True, verbose_name=_("Is Active"))
    show_on_homepage = models.BooleanField(default=True, db_index=True, verbose_name=_("Show on Homepage"))
    is_deleted = models.BooleanField(default=False, db_index=True, verbose_name=_("Is Deleted"))

    # Metadata & verification
    file_size = models.PositiveIntegerField(default=0, verbose_name=_("File Size (bytes)"))
    width = models.PositiveIntegerField(default=0, verbose_name=_("Width (px)"))
    height = models.PositiveIntegerField(default=0, verbose_name=_("Height (px)"))
    checksum = models.CharField(max_length=64, blank=True, default='', db_index=True, verbose_name=_("SHA-256 Checksum"))

    # Audit tracking
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_partners',
        verbose_name=_("Created By")
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created At"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated At"))

    objects = PartnerOrganizationManager()

    class Meta:
        db_table = 'partner_organizations'
        verbose_name = _("Partner Organization")
        verbose_name_plural = _("Partner Organizations")
        ordering = ['display_order', '-created_at']
        indexes = [
            models.Index(fields=['is_active', 'is_deleted', 'display_order']),
            models.Index(fields=['is_active', 'is_deleted', 'show_on_homepage', 'display_order']),
        ]

    def __str__(self):
        return self.name

    @property
    def logo_url(self):
        if self.logo and hasattr(self.logo, 'url'):
            return self.logo.url
        return ''

    @classmethod
    def active(cls):
        return cls.objects.active()

    @classmethod
    def homepage(cls):
        return cls.objects.homepage()

    def soft_delete(self):
        self.is_deleted = True
        self.save(update_fields=['is_deleted', 'updated_at'])


class StaffMemberQuerySet(ActiveHomepageQuerySet):
    pass


class StaffMemberManager(ActiveHomepageManager):
    queryset_class = StaffMemberQuerySet


class StaffMember(models.Model):
    """Admin-managed staff or leadership member displayed on the public
    /staff/ directory, /about/ page, and optional homepage team showcase.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, verbose_name=_("Full Name"))
    role = models.CharField(max_length=255, verbose_name=_("Role / Title"))
    photo = models.ImageField(upload_to=staff_photo_upload_path, blank=True, verbose_name=_("Profile Photo"))
    bio = models.TextField(blank=True, default='', verbose_name=_("Biography"))
    email = models.EmailField(blank=True, default='', verbose_name=_("Email Address"))
    linkedin_url = models.URLField(max_length=500, blank=True, default='', verbose_name=_("LinkedIn URL"))
    twitter_url = models.URLField(max_length=500, blank=True, default='', verbose_name=_("Twitter / X URL"))
    display_order = models.PositiveIntegerField(default=0, db_index=True, verbose_name=_("Display Order"))
    is_active = models.BooleanField(default=True, db_index=True, verbose_name=_("Is Active"))
    show_on_homepage = models.BooleanField(default=True, db_index=True, verbose_name=_("Show on Homepage"))
    is_deleted = models.BooleanField(default=False, db_index=True, verbose_name=_("Is Deleted"))

    # Metadata & verification
    file_size = models.PositiveIntegerField(default=0, verbose_name=_("File Size (bytes)"))
    width = models.PositiveIntegerField(default=0, verbose_name=_("Width (px)"))
    height = models.PositiveIntegerField(default=0, verbose_name=_("Height (px)"))
    checksum = models.CharField(max_length=64, blank=True, default='', db_index=True, verbose_name=_("SHA-256 Checksum"))

    # Audit tracking
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_staff_members',
        verbose_name=_("Created By"),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created At"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated At"))

    objects = StaffMemberManager()

    class Meta:
        db_table = 'staff_members'
        verbose_name = _("Staff Member")
        verbose_name_plural = _("Staff Members")
        ordering = ['display_order', '-created_at']
        indexes = [
            models.Index(fields=['is_active', 'is_deleted', 'display_order']),
            models.Index(fields=['is_active', 'is_deleted', 'show_on_homepage', 'display_order']),
        ]

    def __str__(self):
        return self.name

    @property
    def photo_url(self):
        if self.photo and hasattr(self.photo, 'url'):
            return self.photo.url
        return ''

    @classmethod
    def active(cls):
        return cls.objects.active()

    @classmethod
    def homepage(cls):
        return cls.objects.homepage()

    def soft_delete(self):
        self.is_deleted = True
        self.save(update_fields=['is_deleted', 'updated_at'])


class AboutUsConfig(models.Model):
    """Singleton configuration storing editable content for the public About Us page."""
    title = models.CharField(
        max_length=255,
        default="About PassMark Online",
        verbose_name=_("Page Title"),
    )
    headline = models.CharField(
        max_length=500,
        default="Empowering Education Across Sierra Leone",
        verbose_name=_("Headline"),
    )
    story = models.TextField(blank=True, default='', verbose_name=_("Our Story"))
    mission = models.TextField(blank=True, default='', verbose_name=_("Our Mission"))
    vision = models.TextField(blank=True, default='', verbose_name=_("Our Vision"))
    banner_image = models.ImageField(
        upload_to=about_banner_upload_path,
        blank=True,
        null=True,
        verbose_name=_("Banner Image"),
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated At"))

    class Meta:
        db_table = 'about_us_config'
        verbose_name = _("About Us Configuration")
        verbose_name_plural = _("About Us Configuration")

    def __str__(self):
        return self.title

    @property
    def banner_url(self):
        if self.banner_image and hasattr(self.banner_image, 'url'):
            return self.banner_image.url
        return ''

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


def hero_image_upload_path(instance, filename):
    return _validated_image_upload_path("hero_backgrounds", filename)


def hero_display_upload_path(instance, filename):
    return f"hero_backgrounds/display/{uuid.uuid4().hex}.webp"


CAPTION_MAX = 120


class HeroBackgroundImage(models.Model):
    """Admin-managed background picture for the public homepage hero.

    Only active, non-deleted images are shown, and only while the carousel is
    switched on (``HeroCarouselConfig.enabled``). With none to show, the hero
    keeps its default theme gradient. Read the public list through
    ``apps.core.hero_services.get_hero_slides()`` (cached).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    image = models.ImageField(upload_to=hero_image_upload_path, verbose_name=_("Image"))
    # Re-encoded WebP, at most 1920 px wide, served to visitors (low-bandwidth).
    display_image = models.ImageField(upload_to=hero_display_upload_path, blank=True,
                                      verbose_name=_("Optimised image"))
    title = models.CharField(max_length=150, blank=True, default='', verbose_name=_("Title"))
    description = models.TextField(blank=True, default='', verbose_name=_("Description"))
    # Public text shown over the picture on the homepage (blank = no caption).
    # Separate from `title`, which is an admin label and defaults to the filename.
    caption = models.CharField(max_length=CAPTION_MAX, blank=True, default='', verbose_name=_("Caption"))
    display_order = models.PositiveIntegerField(default=0, db_index=True, verbose_name=_("Display order"))
    is_active = models.BooleanField(default=True, db_index=True, verbose_name=_("Shown on the homepage"))
    is_deleted = models.BooleanField(default=False, db_index=True, verbose_name=_("Deleted"))

    file_size = models.PositiveIntegerField(default=0, verbose_name=_("File size (bytes)"))
    display_size = models.PositiveIntegerField(default=0, verbose_name=_("Optimised size (bytes)"))
    width = models.PositiveIntegerField(default=0, verbose_name=_("Width (px)"))
    height = models.PositiveIntegerField(default=0, verbose_name=_("Height (px)"))
    checksum = models.CharField(max_length=64, blank=True, default='', db_index=True,
                                verbose_name=_("SHA-256 checksum"))

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='created_hero_images',
                                   verbose_name=_("Created by"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created at"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    class Meta:
        db_table = 'hero_background_images'
        verbose_name = _("Hero background image")
        verbose_name_plural = _("Hero background images")
        ordering = ['display_order', 'created_at']
        indexes = [models.Index(fields=['is_active', 'is_deleted', 'display_order'])]

    def __str__(self):
        return self.title or str(self.id)

    @property
    def image_url(self):
        return self.image.url if self.image else ''

    @property
    def display_url(self):
        if self.display_image:
            return self.display_image.url
        return self.image_url

    @classmethod
    def active(cls):
        return cls.objects.filter(is_active=True, is_deleted=False).order_by('display_order', 'created_at')


class HeroCarouselConfig(models.Model):
    """Singleton: master on/off switch and timing for the homepage hero carousel."""
    INTERVAL_CHOICES = (4, 6, 8, 10, 15)

    BG_DEFAULT = 'default'
    BG_SOLID = 'solid'
    BG_GRADIENT = 'gradient'
    BG_CHOICES = (
        (BG_DEFAULT, _("Default")),
        (BG_SOLID, _("Solid colour")),
        (BG_GRADIENT, _("Gradient")),
    )
    ANGLE_CHOICES = (90, 135, 160, 180)

    enabled = models.BooleanField(default=True, verbose_name=_("Show background images on the homepage"))
    interval_seconds = models.PositiveSmallIntegerField(default=6, verbose_name=_("Seconds per image"))
    # Hero colour, shown when no picture is shown (and behind pictures while
    # they load). 'default' = the theme's --t-hero gradient, unchanged.
    bg_mode = models.CharField(max_length=10, choices=BG_CHOICES, default=BG_DEFAULT,
                               verbose_name=_("Background style"))
    solid_color = models.CharField(max_length=7, default='#1e3a8a', verbose_name=_("Solid colour"))
    gradient_start = models.CharField(max_length=7, default='#0f1f4d', verbose_name=_("Gradient start"))
    gradient_end = models.CharField(max_length=7, default='#1d4ed8', verbose_name=_("Gradient end"))
    gradient_angle = models.PositiveSmallIntegerField(default=160, verbose_name=_("Gradient direction"))
    gradient_animate = models.BooleanField(default=True, verbose_name=_("Gentle gradient movement"))
    show_captions = models.BooleanField(default=True, verbose_name=_("Show captions on the homepage"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    class Meta:
        db_table = 'hero_carousel_config'
        verbose_name = _("Hero carousel settings")
        verbose_name_plural = _("Hero carousel settings")

    def __str__(self):
        return 'Hero carousel settings'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


def platform_logo_upload_path(instance, filename):
    return _validated_image_upload_path("branding", filename)


class PlatformBrandingConfig(models.Model):
    """Singleton: the platform logo (/admin-tools/hero-images/, "Platform logo").

    When a logo is uploaded it replaces the built-in "P" mark in the app
    header, the mobile drawer, the public header/footer, the sign-in pages,
    printed pages (``{% print_brand %}``) and every generated PDF
    (``apps.core.pdf_branding``). With no logo the built-in mark is used.
    Read it through ``apps.core.branding`` (cached), not directly.
    """
    logo = models.ImageField(upload_to=platform_logo_upload_path, blank=True, verbose_name=_("Platform logo"))
    width = models.PositiveIntegerField(default=0, verbose_name=_("Width (px)"))
    height = models.PositiveIntegerField(default=0, verbose_name=_("Height (px)"))
    file_size = models.PositiveIntegerField(default=0, verbose_name=_("File size (bytes)"))
    checksum = models.CharField(max_length=64, blank=True, default='', verbose_name=_("SHA-256 checksum"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    class Meta:
        db_table = 'platform_branding_config'
        verbose_name = _("Platform branding")
        verbose_name_plural = _("Platform branding")

    def __str__(self):
        return 'Platform branding'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


def guide_video_upload_path(instance, filename):
    ext = '.webm' if filename.lower().endswith('.webm') else '.mp4'
    return f"guide_videos/{uuid.uuid4().hex}{ext}"


class GuideVideoConfig(models.Model):
    """Singleton: the "how to use" video in the floating homepage box.

    Managed on /admin-tools/hero-images/ ("How-to video") through
    ``apps.core.guide_video``. With no video, or ``enabled`` off, the homepage
    shows no box. A blank title falls back to a translated default.
    """
    enabled = models.BooleanField(default=True, verbose_name=_("Show the video box on the homepage"))
    start_open = models.BooleanField(default=False, verbose_name=_("Start open on computers"))
    title = models.CharField(max_length=80, blank=True, default='', verbose_name=_("Title"))
    description = models.CharField(max_length=200, blank=True, default='', verbose_name=_("Short message"))
    video = models.FileField(upload_to=guide_video_upload_path, blank=True, verbose_name=_("Video"))
    original_name = models.CharField(max_length=150, blank=True, default='', verbose_name=_("File name"))
    file_size = models.PositiveBigIntegerField(default=0, verbose_name=_("File size (bytes)"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    class Meta:
        db_table = 'guide_video_config'
        verbose_name = _("Homepage how-to video")
        verbose_name_plural = _("Homepage how-to video")

    def __str__(self):
        return 'Homepage how-to video'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class ContactBoxConfig(models.Model):
    """Singleton: the dismissible contact box on the homepage (/admin-tools/contact-box/).

    Two phone numbers, two email addresses, two free "other" lines (for
    example WhatsApp or office hours) and a postal address. Everything is
    grouped in the public footer; the homepage box shows all but the address.
    Empty entries are not shown; with every entry empty, or ``enabled`` off,
    the homepage shows no box (``enabled`` does not affect the footer).
    """
    enabled = models.BooleanField(default=True, verbose_name=_("Show the contact box on the homepage"))
    title = models.CharField(max_length=80, default='Contact us', verbose_name=_("Title"))
    intro = models.CharField(max_length=200, blank=True, default='', verbose_name=_("Short message"))
    phone_1_label = models.CharField(max_length=40, blank=True, default='', verbose_name=_("Phone 1 label"))
    phone_1 = models.CharField(max_length=30, blank=True, default='', verbose_name=_("Phone 1"))
    phone_2_label = models.CharField(max_length=40, blank=True, default='', verbose_name=_("Phone 2 label"))
    phone_2 = models.CharField(max_length=30, blank=True, default='', verbose_name=_("Phone 2"))
    email_1_label = models.CharField(max_length=40, blank=True, default='', verbose_name=_("Email 1 label"))
    email_1 = models.EmailField(max_length=254, blank=True, default='', verbose_name=_("Email 1"))
    email_2_label = models.CharField(max_length=40, blank=True, default='', verbose_name=_("Email 2 label"))
    email_2 = models.EmailField(max_length=254, blank=True, default='', verbose_name=_("Email 2"))
    other_1_label = models.CharField(max_length=40, blank=True, default='', verbose_name=_("Other 1 label"))
    other_1 = models.CharField(max_length=200, blank=True, default='', verbose_name=_("Other 1"))
    other_2_label = models.CharField(max_length=40, blank=True, default='', verbose_name=_("Other 2 label"))
    other_2 = models.CharField(max_length=200, blank=True, default='', verbose_name=_("Other 2"))
    # Shown only in the public footer, never in the homepage box.
    address = models.TextField(max_length=300, blank=True, default='', verbose_name=_("Address"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    class Meta:
        db_table = 'contact_box_config'
        verbose_name = _("Homepage contact box")
        verbose_name_plural = _("Homepage contact box")

    def __str__(self):
        return 'Homepage contact box'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class FAQItem(models.Model):
    """Admin-managed Frequently Asked Question shown on /faq/ and pinned to /#faq."""

    CATEGORY_EXAMS = 'exams'
    CATEGORY_VOUCHERS = 'vouchers'
    CATEGORY_BILLING = 'billing'
    CATEGORY_ACCOUNTS = 'accounts'
    CATEGORY_TECHNICAL = 'technical'

    CATEGORY_CHOICES = [
        (CATEGORY_EXAMS, _('Exams & CBT Practice')),
        (CATEGORY_VOUCHERS, _('Vouchers & Vendors')),
        (CATEGORY_BILLING, _('Plans & Payments')),
        (CATEGORY_ACCOUNTS, _('Accounts & Schools')),
        (CATEGORY_TECHNICAL, _('Reports & Technical Help')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.CharField(
        max_length=32,
        choices=CATEGORY_CHOICES,
        default=CATEGORY_EXAMS,
        db_index=True,
        verbose_name=_('Category'),
    )
    question = models.CharField(max_length=255, verbose_name=_('Question'))
    answer = models.TextField(verbose_name=_('Answer'))
    display_order = models.PositiveIntegerField(default=0, db_index=True, verbose_name=_('Display order'))
    is_active = models.BooleanField(default=True, db_index=True, verbose_name=_('Active'))
    show_on_homepage = models.BooleanField(default=False, db_index=True, verbose_name=_('Pin to homepage'))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_faqs',
        verbose_name=_('Created by'),
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_faqs',
        verbose_name=_('Updated by'),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_('Created at'))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_('Updated at'))

    class Meta:
        db_table = 'faq_items'
        verbose_name = _('FAQ Item')
        verbose_name_plural = _('FAQ Items')
        ordering = ['display_order', 'created_at']
        indexes = [
            models.Index(fields=['is_active', 'show_on_homepage', 'display_order']),
        ]

    def __str__(self):
        return self.question

