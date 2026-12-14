import pytest
from django.test import Client
from apps.exambank.services.simulator import calculate_waec_grade, get_simulator_questions


def test_calculate_waec_grade_scale():
    assert calculate_waec_grade(88.0)["grade"] == "A1"
    assert calculate_waec_grade(88.0)["remark"] == "Excellent"

    assert calculate_waec_grade(72.5)["grade"] == "B2"
    assert calculate_waec_grade(66.0)["grade"] == "B3"
    assert calculate_waec_grade(61.0)["grade"] == "C4"
    assert calculate_waec_grade(56.0)["grade"] == "C5"
    assert calculate_waec_grade(51.0)["grade"] == "C6"
    assert calculate_waec_grade(46.0)["grade"] == "D7"
    assert calculate_waec_grade(41.0)["grade"] == "E8"
    assert calculate_waec_grade(32.0)["grade"] == "F9"
    assert calculate_waec_grade(32.0)["remark"] == "Fail"


@pytest.mark.django_db
def test_get_simulator_questions_payload():
    questions = get_simulator_questions(exam_tier="WASSCE", subject="Mathematics", count=5)
    assert len(questions) > 0
    q = questions[0]
    assert "question" in q
    assert "options" in q
    assert len(q["options"]) >= 2
    assert any(opt.get("is_correct") is True for opt in q["options"])
    assert "explanation" in q
    assert "strand" in q


@pytest.mark.django_db
def test_exam_simulator_ui_view_default():
    client = Client()
    resp = client.get('/exams/practice/')
    assert resp.status_code == 200
    content = resp.content.decode('utf-8')
    assert "National Exam CBT Practice Simulator" in content
    assert "WASSCE (SSS 3)" in content
    assert "Question Palette" in content


@pytest.mark.django_db
def test_exam_simulator_ui_view_bece_practice_mode():
    client = Client()
    resp = client.get('/exams/practice/?tier=BECE&subject=Integrated%20Science&mode=practice')
    assert resp.status_code == 200
    content = resp.content.decode('utf-8')
    assert "BECE" in content
    assert "Integrated Science" in content
    assert "Untimed Study Mode" in content


@pytest.mark.django_db
def test_exam_simulator_alias_route():
    client = Client()
    resp = client.get('/curriculum/exam-practice/')
    assert resp.status_code == 200
    assert "National Exam CBT Practice Simulator" in resp.content.decode('utf-8')
