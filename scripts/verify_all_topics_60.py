"""
Comprehensive verification test for all topics across all sections/tiers:
Tests that EVERY topic can generate at least 60 distinct questions.
"""
import os
import random
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.development"
import django
django.setup()

from apps.curriculum.services.exam_generators import get_generator_topics, _get_topic_banks
from apps.curriculum.services.exam_simulator import get_simulator_questions, available_subjects, BUILTIN_NATIONAL_QUESTIONS


def verify_all():
    topic_banks = _get_topic_banks()
    passed = 0
    failed = 0
    errors = []

    print(f"Beginning verification of all topics across all sections (count=60)...")

    for tier in ["NPSE", "BECE", "WASSCE"]:
        subjs = available_subjects(tier)
        print(f"\n==========================================")
        print(f"TIER: {tier} ({len(subjs)} subjects)")
        print(f"==========================================")
        for subj in subjs:
            # Collect all known topics
            national_topics = {q["strand"] for q in BUILTIN_NATIONAL_QUESTIONS.get(tier, {}).get(subj, [])}
            gen_topics = set(get_generator_topics(tier, subj))
            all_topics = sorted(national_topics | gen_topics)

            print(f"\n[{tier}] Subject: {subj} ({len(all_topics)} topics)")

            # First verify whole subject (no topic filter) generates 60
            qs_subj = get_simulator_questions(tier, subj, count=60, seed=42)
            if len(qs_subj) < 60:
                errors.append(f"FAIL: {tier} {subj} whole subject only returned {len(qs_subj)} questions (expected 60)")
                failed += 1
            else:
                passed += 1

            for topic in all_topics:
                qs = get_simulator_questions(tier, subj, count=60, seed=123, topic=topic)
                err_prefix = f"[{tier} - {subj} - '{topic}']"

                if len(qs) < 60:
                    errors.append(f"{err_prefix}: Got {len(qs)} questions (expected >= 60)")
                    failed += 1
                    continue

                # Verify all stems are unique
                stems = [q["question"] for q in qs]
                if len(set(stems)) != len(stems):
                    errors.append(f"{err_prefix}: Duplicate questions found ({len(set(stems))} unique of {len(stems)})")
                    failed += 1
                    continue

                # Verify each question structure
                malformed = False
                for idx, q in enumerate(qs):
                    opts = q.get("options", [])
                    if len(opts) != 4:
                        errors.append(f"{err_prefix} Q#{idx}: {len(opts)} options (expected 4)")
                        malformed = True
                        break
                    correct_count = sum(1 for o in opts if o.get("is_correct"))
                    if correct_count != 1:
                        errors.append(f"{err_prefix} Q#{idx}: {correct_count} correct answers (expected 1)")
                        malformed = True
                        break
                    opt_texts = [str(o.get("text", "")).strip() for o in opts]
                    if len(set(opt_texts)) != 4:
                        errors.append(f"{err_prefix} Q#{idx}: Duplicate options {opt_texts}")
                        malformed = True
                        break
                    if not q.get("explanation"):
                        errors.append(f"{err_prefix} Q#{idx}: Empty explanation")
                        malformed = True
                        break

                if malformed:
                    failed += 1
                else:
                    passed += 1
                    print(f"  OK: '{topic}' -> {len(qs)} unique verified questions (4 options, 1 correct)")

    print(f"\n==========================================")
    print(f"VERIFICATION RESULTS: {passed} passed, {failed} failed")
    print(f"==========================================")

    if errors:
        print("\nERRORS:")
        for e in errors[:30]:
            print("  *", e)
        sys.exit(1)
    else:
        print("ALL TOPICS ACROSS ALL SECTIONS AND SUBJECTS SUCCESSFULLY GENERATE AT LEAST 60 QUESTIONS!")


if __name__ == "__main__":
    verify_all()
