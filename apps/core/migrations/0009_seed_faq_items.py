from django.db import migrations


INITIAL_FAQS = [
    (
        10,
        'exams',
        True,
        'Which national examinations does PassMark Online cover?',
        'PassMark Online covers WASSCE (West African Senior School Certificate Examination), BECE (Basic Education Certificate Examination), NPSE (National Primary School Examination), JAMB / UTME, and NECO SSCE, plus custom school and coaching-centre mocks across Sierra Leone, Nigeria, Ghana, and West Africa.',
    ),
    (
        20,
        'exams',
        True,
        'What is the difference between Study Practice and Timed CBT Exam Mode?',
        'Study Practice is untimed and shows the correct answer and worked explanation right after each question so you can learn topic by topic. Timed CBT Exam Mode simulates the real examination hall with a server-enforced countdown timer, question navigator, and full grading once you submit.',
    ),
    (
        30,
        'exams',
        False,
        'Can I try a free mock exam before subscribing?',
        'Yes. Visit the Free Mock Exam page (/exams/free/) to sit a verified, timed practice exam and receive instant grading and topic feedback before choosing a subscription or redeeming a voucher code.',
    ),
    (
        40,
        'vouchers',
        True,
        'How do I redeem a 10-character subscription or scratch code?',
        'Enter your 10-character code (for example PMK7X9K2M4) in the Redeem Code box on the homepage or on your Billing page (/billing/). Once signed in, the code unlocks your unlimited subscription or exam attempt pack immediately.',
    ),
    (
        50,
        'vouchers',
        True,
        'Where can I buy a PassMark Online voucher card near me?',
        'You can buy physical or digital voucher codes from any approved PassMark Online vendor, school bursar, or coaching-centre agent. Browse the Approved Vendors directory (/vendors/) for addresses, opening hours, phone numbers, and WhatsApp contacts.',
    ),
    (
        60,
        'billing',
        True,
        'Which payment methods and currencies are supported?',
        'PassMark Online accepts SLE (Sierra Leone), NGN (Nigeria), GHS (Ghana), and USD (Global). You can pay online via Monime, Paystack, Flutterwave, Stripe, or PayPal, or submit manual payment proof for Orange Money (*144#), Afrimoney (*161#), or bank transfer.',
    ),
    (
        70,
        'billing',
        False,
        'What is the difference between a Time Subscription and an Attempt Pack?',
        'A Time Subscription (weekly, monthly, termly, or annual) gives you unlimited timed CBT exams and premium quizzes until your pass expires, and renewals stack onto your remaining days. An Attempt Pack gives you a fixed number of timed exam sittings that you can use within the validity window.',
    ),
    (
        80,
        'billing',
        False,
        'How long does manual Orange Money, Afrimoney, or bank transfer verification take?',
        'After you upload your payment reference or receipt slip on the Billing page, our team reviews and approves it promptly. As soon as your payment is verified, your exam pass activates automatically and you receive a QR-verifiable PDF receipt.',
    ),
    (
        90,
        'accounts',
        True,
        'Can schools, teachers, or coaching centres register a whole class?',
        'Yes. Schools and coaching centres can manage student cohorts, assign custom mocks and standalone topic quizzes, issue bulk voucher codes, and export class-wide PDF and Excel readiness reports from the Teaching and Institution consoles.',
    ),
    (
        100,
        'accounts',
        False,
        "How can parents monitor their child's exam readiness?",
        "Parents and guardians can link their account to their child's candidate profile to view completed CBT sittings, quiz scores, weak-topic trends, and downloadable performance transcripts from the dashboard.",
    ),
    (
        110,
        'technical',
        False,
        'Can I download or print my performance reports and payment receipts?',
        'Yes. From the Performance & Reports page (/reports/), you can preview and download official PDF and Excel readiness transcripts for overall progress or individual exam sittings. All verified payments also generate downloadable QR-verifiable PDF receipts on /billing/.',
    ),
    (
        120,
        'technical',
        False,
        'Does PassMark Online work on mobile phones and slower internet connections?',
        'Yes. PassMark Online is built for phones, tablets, laptops, and desktop browsers with lightweight pages, dark and high-contrast reading themes, adjustable font sizes, and automatic answer saving during timed CBT exams.',
    ),
]


def seed_faqs(apps, schema_editor):
    FAQItem = apps.get_model('core', 'FAQItem')
    if FAQItem.objects.exists():
        return
    FAQItem.objects.bulk_create([
        FAQItem(
            display_order=order,
            category=category,
            show_on_homepage=homepage,
            question=question,
            answer=answer,
            is_active=True,
        )
        for order, category, homepage, question, answer in INITIAL_FAQS
    ])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_faqitem'),
    ]

    operations = [
        migrations.RunPython(seed_faqs, noop_reverse),
    ]
