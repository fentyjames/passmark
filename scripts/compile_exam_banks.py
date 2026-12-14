"""
Compiles all subject topic banks into a unified master file:
  apps/curriculum/data/exam_topic_banks.json
Validates:
- Every tier and subject has all strands populated.
- Every strand has at least 65 questions.
- Every question has 4 unique options, a valid answer, explanation, and strand.
"""
import json
from pathlib import Path


def compile_and_validate():
    data_dir = Path("apps/curriculum/data")
    bank_files = [
        data_dir / "exam_bank_science.json",
        data_dir / "exam_bank_social.json",
        data_dir / "exam_bank_english.json",
        data_dir / "exam_bank_maths.json",
    ]

    master = {"NPSE": {}, "BECE": {}, "WASSCE": {}}

    for bf in bank_files:
        assert bf.exists(), f"File {bf} does not exist!"
        content = json.loads(bf.read_text(encoding="utf-8"))
        for tier, subjs in content.items():
            if tier not in master:
                master[tier] = {}
            for subj, strands in subjs.items():
                if subj not in master[tier]:
                    master[tier][subj] = {}
                for strand, questions in strands.items():
                    master[tier][subj][strand] = questions

    # Comprehensive validation
    total_questions = 0
    total_strands = 0
    errors = []

    for tier, subjs in master.items():
        for subj, strands in subjs.items():
            for strand, questions in strands.items():
                total_strands += 1
                count = len(questions)
                total_questions += count
                if count < 65:
                    errors.append(f"{tier} {subj} - {strand}: only {count} questions (expected >= 65)")
                for idx, q in enumerate(questions):
                    stem = q.get("q", "").strip()
                    ans = q.get("a", "").strip()
                    wrongs = q.get("w", [])
                    exp = q.get("e", "").strip()
                    s = q.get("s", "").strip()
                    
                    if not stem:
                        errors.append(f"{tier} {subj} {strand} Q#{idx}: empty stem")
                    if not ans:
                        errors.append(f"{tier} {subj} {strand} Q#{idx}: empty answer")
                    if len(wrongs) != 3:
                        errors.append(f"{tier} {subj} {strand} Q#{idx}: {len(wrongs)} wrongs (expected 3)")
                    opts = [ans] + wrongs
                    if len(set(opts)) != 4:
                        errors.append(f"{tier} {subj} {strand} Q#{idx}: duplicate options {opts}")
                    if not exp:
                        errors.append(f"{tier} {subj} {strand} Q#{idx}: empty explanation")
                    if not s:
                        errors.append(f"{tier} {subj} {strand} Q#{idx}: empty strand")

    if errors:
        print(f"Validation failed with {len(errors)} errors:")
        for err in errors[:20]:
            print("  -", err)
        raise ValueError("Topic bank validation failed!")

    out_file = data_dir / "exam_topic_banks.json"
    out_file.write_text(json.dumps(master, indent=2), encoding="utf-8")
    print(f"Successfully compiled and validated {total_questions} questions across {total_strands} strands into {out_file}!")
    for tier in ["NPSE", "BECE", "WASSCE"]:
        subjs = master.get(tier, {})
        print(f"{tier}: {len(subjs)} subjects")
        for subj, strands in subjs.items():
            print(f"  - {subj}: {len(strands)} strands")


if __name__ == "__main__":
    compile_and_validate()
