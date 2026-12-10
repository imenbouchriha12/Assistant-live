"""Filesystem configuration tests (frozen builds and data-dir overrides)."""

from __future__ import annotations

import sys

from config import paths


def test_data_dir_respects_environment_override(monkeypatch, tmp_path):
    target = tmp_path / "custom_data"
    monkeypatch.setenv("INTERVIEW_COPILOT_DATA_DIR", str(target))
    assert paths.data_dir() == target
    assert target.is_dir()


def test_frozen_app_dir_is_the_executable_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "InterviewCopilot.exe"))
    assert paths.app_dir() == tmp_path


def test_source_app_dir_is_the_project_root(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert paths.app_dir() == paths.project_root()
