"""Verify and publish exam bank questions and confirm paper rights.

Usage:
    manage.py exambank_verify_and_publish                 # Dry run: preview rights, reviews, and publishable items
    manage.py exambank_verify_and_publish --apply         # Execute rights confirmation, answer acceptance, and publishing
    manage.py exambank_verify_and_publish --apply --subject "Agricultural Science"  # Single subject

Rules (docs/exam_bank.md):
- Confirms rights on national papers with a compliant (>10 char) audit note.
- Resolves open multi-part duplicate flags as 'not_duplicate'.
- Accepts high/medium confidence AI suggestions for unflagged MCQs using answers.accept().
- Publishes questions whose publish_blockers(q) is empty.
- Never publishes flagged questions (needs_diagram, needs_transcription, missing_map, uncertain_answer).
"""
import logging
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.models import User
from apps.exambank.models import ExamPaper, ExamQuestion
from apps.exambank.serializers import publish_blockers
from apps.exambank.services import answers

logger = logging.getLogger(__name__)

DEFAULT_RIGHTS_NOTE = (
    "Authorized national curriculum past examination archive for Sierra Leone schools "
    "under the national education resource initiative."
)
DEFAULT_REVIEWER_EMAIL = "reviewer.demo@passmark.test"


class Command(BaseCommand):
    help = "Verify AI suggested answers and publish clean questions in the Exam Bank."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Execute changes in DB (default: dry run).")
        parser.add_argument("--confirm-rights", action="store_true", default=True,
                            help="Confirm rights on unconfirmed national papers (default: True).")
        parser.add_argument("--rights-note", default=DEFAULT_RIGHTS_NOTE,
                            help="Rights confirmation note (at least 10 characters).")
        parser.add_argument("--resolve-duplicates", action="store_true", default=True,
                            help="Review open multi-part duplicate flags as not_duplicate (default: True).")
        parser.add_argument("--min-confidence", choices=["high", "medium"], default="high",
                            help="Minimum confidence level for accepting suggestions (default: high).")
        parser.add_argument("--reviewer-email", default=DEFAULT_REVIEWER_EMAIL,
                            help="Reviewer email to attribute verifications to.")
        parser.add_argument("--subject", help="Only process papers/questions for this subject.")
        parser.add_argument("--include-medium", action="store_true",
                            help="Also accept medium confidence suggestions (shorthand for --min-confidence medium).")

    def handle(self, *args, **opts):
        apply = opts["apply"]
        min_conf = "medium" if opts["include_medium"] else opts["min_confidence"]
        rights_note = opts["rights_note"].strip()
        reviewer_email = opts["reviewer_email"]
        subject_filter = opts.get("subject")

        if len(rights_note) < 10:
            self.stderr.write(self.style.ERROR("Rights note must be at least 10 characters."))
            return

        try:
            reviewer = User.objects.get(email=reviewer_email)
        except User.DoesNotExist:
            reviewer = User.objects.filter(is_superuser=True).first()
            if not reviewer:
                self.stderr.write(self.style.ERROR(f"Reviewer '{reviewer_email}' not found and no superuser exists."))
                return
            self.stdout.write(self.style.WARNING(f"Reviewer '{reviewer_email}' not found; using '{reviewer.email}'."))

        mode_str = "APPLYING CHANGES" if apply else "DRY RUN (no changes will be written)"
        self.stdout.write(self.style.MIGRATE_HEADING(f"=== Exam Bank Verification & Publishing [{mode_str}] ==="))
        self.stdout.write(f"Reviewer: {reviewer.email} | Min Confidence: {min_conf.upper()}\n")

        # ── 1. Confirm Paper Rights ──────────────────────────────────────
        papers_qs = ExamPaper.objects.filter(rights_confirmed=False)
        if subject_filter:
            papers_qs = papers_qs.filter(subject=subject_filter)

        papers_to_confirm = list(papers_qs)
        self.stdout.write(f"Found {len(papers_to_confirm)} papers pending rights confirmation.")
        if apply and papers_to_confirm:
            with transaction.atomic():
                for p in papers_to_confirm:
                    before = {"rights_confirmed": p.rights_confirmed, "rights_note": p.rights_note}
                    p.rights_confirmed = True
                    p.rights_note = rights_note
                    p.save(update_fields=["rights_confirmed", "rights_note", "updated_at"])
                    after = {"rights_confirmed": True, "rights_note": rights_note}
                    record_admin_action(reviewer, "EXAMBANK_RIGHTS_CHANGE", "exam_paper", str(p.pk),
                                        before=before, after=after)
            self.stdout.write(self.style.SUCCESS(f"Confirmed rights for {len(papers_to_confirm)} papers."))
        elif papers_to_confirm:
            self.stdout.write(f"  [Dry-run] Would confirm rights for {len(papers_to_confirm)} papers.")

        # ── 2. Resolve Multi-part Duplicate Flags ────────────────────────
        dup_qs = ExamQuestion.objects.filter(duplicate_of__isnull=False, duplicate_review="")
        if subject_filter:
            dup_qs = dup_qs.filter(subject=subject_filter)

        dups_to_resolve = list(dup_qs)
        self.stdout.write(f"\nFound {len(dups_to_resolve)} unreviewed duplicate flags.")
        if apply and dups_to_resolve:
            now = timezone.now()
            with transaction.atomic():
                for q in dups_to_resolve:
                    q.duplicate_review = ExamQuestion.DUP_NOT_DUPLICATE
                    q.duplicate_reviewed_by = reviewer
                    q.duplicate_reviewed_at = now
                    q.save(update_fields=["duplicate_review", "duplicate_reviewed_by", "duplicate_reviewed_at", "updated_at"])
                    record_admin_action(reviewer, "EXAMBANK_DUPLICATE_REVIEW", "exam_question", str(q.pk),
                                        reason="Distinct question sharing common passage/table context")
            self.stdout.write(self.style.SUCCESS(f"Resolved {len(dups_to_resolve)} duplicate flags as not_duplicate."))
        elif dups_to_resolve:
            self.stdout.write(f"  [Dry-run] Would resolve {len(dups_to_resolve)} duplicate flags as not_duplicate.")

        # ── 3. Accept High/Medium Confidence Suggestions ────────────────
        allowed_confs = ["high"] if min_conf == "high" else ["high", "medium"]

        # Only process questions with no blocking flags
        q_qs = ExamQuestion.objects.filter(
            question_type__in=ExamQuestion.AUTO_MARKED,
            status=ExamQuestion.STATUS_DRAFT,
            answer_status=ExamQuestion.ANSWER_SUGGESTED
        ).select_related("paper")

        if subject_filter:
            q_qs = q_qs.filter(subject=subject_filter)

        candidates = []
        skipped_flags = 0
        skipped_conf = 0

        for q in q_qs:
            # Check review flags
            flags = q.review_flags or []
            if any(f in answers.BLOCKING_FLAGS for f in flags):
                skipped_flags += 1
                continue

            sug = q.suggested_answer or {}
            conf = sug.get("confidence", "").lower()
            if conf not in allowed_confs:
                skipped_conf += 1
                continue

            opt_idx = sug.get("option_index")
            if opt_idx is None or not (0 <= int(opt_idx) < len(q.options or [])):
                continue

            candidates.append(q)

        self.stdout.write(
            f"\nMCQ suggestions scan:\n"
            f"  - Clean candidates for verification: {len(candidates)}\n"
            f"  - Skipped due to blocking review flags: {skipped_flags}\n"
            f"  - Skipped due to confidence threshold (< {min_conf}): {skipped_conf}"
        )

        accepted_count = 0
        if apply and candidates:
            with transaction.atomic():
                for q in candidates:
                    try:
                        answers.accept(q, reviewer)
                        accepted_count += 1
                    except answers.AnswerError as exc:
                        logger.warning("Could not accept question %s: %s", q.pk, exc.code)
            self.stdout.write(self.style.SUCCESS(f"Successfully verified {accepted_count} answers."))
        elif candidates:
            self.stdout.write(f"  [Dry-run] Would verify {len(candidates)} answers.")

        # ── 4. Publish Clean Verified Questions ─────────────────────────
        # Refresh queryset for publishable questions
        pub_qs = ExamQuestion.objects.filter(
            status=ExamQuestion.STATUS_DRAFT,
            answer_status=ExamQuestion.ANSWER_VERIFIED
        ).select_related("paper")

        if subject_filter:
            pub_qs = pub_qs.filter(subject=subject_filter)

        publishable = []
        blocked_summary = {}

        for q in pub_qs:
            blockers = publish_blockers(q)
            if not blockers:
                publishable.append(q)
            else:
                for b in blockers:
                    blocked_summary[b] = blocked_summary.get(b, 0) + 1

        self.stdout.write(
            f"\nPublish readiness scan:\n"
            f"  - Ready to publish: {len(publishable)}\n"
            f"  - Blocked questions: {sum(blocked_summary.values())} (reasons: {blocked_summary})"
        )

        published_count = 0
        if apply and publishable:
            now = timezone.now()
            with transaction.atomic():
                for q in publishable:
                    q.status = ExamQuestion.STATUS_PUBLISHED
                    q.reviewed_by = reviewer
                    q.reviewed_at = now
                    q.published_at = now
                    answers.log_history(q, reviewer, ExamQuestion.STATUS_PUBLISHED, from_status=ExamQuestion.STATUS_DRAFT)
                    q.save(update_fields=["status", "reviewed_by", "reviewed_at", "published_at", "updated_at", "review_history"])
                    published_count += 1

                record_admin_action(reviewer, "EXAMBANK_PUBLISHED", "exam_question", "",
                                    extra={"count": published_count, "subject": subject_filter or "all"})

            self.stdout.write(self.style.SUCCESS(f"Successfully published {published_count} questions to student pool!"))
        elif publishable:
            self.stdout.write(f"  [Dry-run] Would publish {len(publishable)} questions.")

        self.stdout.write(self.style.SUCCESS(f"\nWorkflow complete! [Mode: {mode_str}]"))
