"""Unit tests for the workspace() context processor (UI Slice 1)."""
from django.conf import settings
from django.test import RequestFactory

from apps.core.context_processors import workspace

rf = RequestFactory()


def test_teach_index_path():
    ctx = workspace(rf.get("/teach/"))
    assert ctx["workspace"] == "teach"
    assert str(ctx["workspace_label"])  # non-empty, translated


def test_teach_subpath():
    assert workspace(rf.get("/teach/grading/"))["workspace"] == "teach"
    assert workspace(rf.get("/teach/courses/algebra/builder/"))["workspace"] == "teach"


def test_admin_tools_path():
    ctx = workspace(rf.get("/admin-tools/demo-accounts/"))
    assert ctx["workspace"] == "admin"
    assert str(ctx["workspace_label"])


def test_learner_paths_are_empty():
    for p in ("/", "/dashboard/", "/courses/", "/lessons/1/", "/library/", "/teaching-materials/"):
        ctx = workspace(rf.get(p))
        assert ctx["workspace"] == ""
        assert ctx["workspace_label"] == ""


def test_registered_in_settings():
    procs = settings.TEMPLATES[0]["OPTIONS"]["context_processors"]
    assert "apps.core.context_processors.workspace" in procs
