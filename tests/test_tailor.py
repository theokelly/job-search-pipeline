"""Tests for tailor.py: rec parsing, budgets, PPTX edit application."""
import json

import pytest
from pptx import Presentation
from pptx.util import Inches

from job_agent.tailor import (
    parse_recommendation,
    budgets_from_markdown,
    apply_edits,
    format_report,
)

REC_MD = "**Why:** x\n\n```json job-agent-resume-edits\n" + json.dumps({
    "schema_version": 2, "evidence_map": {}, "edits": [
        {"operation": "replace", "target_id": "work.acme.bullet1",
         "expected_original": "Led migration of batch pipelines to streaming.",
         "suggested": "Led migration of batch pipelines to real-time streaming."},
        {"operation": "reorder", "target_id": "work.acme.bullet3",
         "expected_original": "Third bullet about cost savings.",
         "after_target_id": "work.acme.bullet1",
         "after_expected_original": "First bullet about data pipelines."},
    ]}) + "\n```\n"


def test_parse_recommendation():
    version, edits = parse_recommendation(REC_MD)
    assert version is None
    assert len(edits) == 2
    assert edits[0]["target_id"] == "work.acme.bullet1"
    assert edits[1]["after_target_id"] == "work.acme.bullet1"


def test_legacy_recommendation_refused():
    with pytest.raises(ValueError, match="legacy"):
        parse_recommendation("**S**\n- **Original:** Alpha\n- **Suggested:** Beta")


def test_budgets_from_markdown():
    md = """# Resume

## Introduction

Data leader with ten years of experience.

## Work Experience

### Acme Corp | Chicago, IL | 2020-2024

- Led migration of batch pipelines.
- Built a team of five.
"""
    budgets = budgets_from_markdown(md)
    by_loc = {b["locator"]: b for b in budgets}
    assert by_loc["introduction.p1"]["budget"] == len("Data leader with ten years of experience.")
    assert by_loc["work-experience.acme-corp.bullet1"]["budget"] == len("Led migration of batch pipelines.")
    assert by_loc["work-experience.acme-corp.bullet2"]["budget"] == len("Built a team of five.")


def _make_pptx(path, bullets):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    txBox = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(9), Inches(5))
    tf = txBox.text_frame
    tf.word_wrap = True
    # reuse the default first paragraph for the first bullet
    tf.paragraphs[0].text = bullets[0]
    for b in bullets[1:]:
        tf.add_paragraph().text = b
    prs.save(str(path))
    return path


def _bullets_of(pptx_path):
    prs = Presentation(str(pptx_path))
    out = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                out.extend(p.text for p in shape.text_frame.paragraphs if p.text.strip())
    return out


def test_apply_replace(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["Alpha bullet", "Beta bullet"])
    out = tmp_path / "out.pptx"
    edits = [{"operation": "replace", "section": "S", "target_id": "x.bullet1",
              "expected_original": "Alpha bullet", "suggested": "Alpha revised", "budget": 50}]
    report = apply_edits(src, edits, out)
    assert len(report["applied"]) == 1
    assert report["skipped"] == []
    assert _bullets_of(out) == ["Alpha revised", "Beta bullet"]


def test_apply_replace_no_match(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["Alpha bullet"])
    out = tmp_path / "out.pptx"
    edits = [{"operation": "replace", "section": "S", "target_id": "x.bullet1",
              "expected_original": "Something entirely different", "suggested": "New", "budget": 50}]
    report = apply_edits(src, edits, out)
    assert report["applied"] == []
    assert len(report["skipped"]) == 1
    assert _bullets_of(out) == ["Alpha bullet"]  # unchanged


def test_apply_reorder(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["First", "Second", "Third"])
    out = tmp_path / "out.pptx"
    edits = [{"operation": "reorder", "section": "S", "target_id": "x.bullet3",
              "expected_original": "Third", "after_target_id": "x.bullet1", "after_expected_original": "First"}]
    report = apply_edits(src, edits, out)
    assert len(report["applied"]) == 1
    assert _bullets_of(out) == ["First", "Third", "Second"]


def test_apply_reorder_to_top(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["First", "Second", "Third"])
    out = tmp_path / "out.pptx"
    edits = [{"operation": "reorder", "section": "S", "target_id": "x.bullet3",
              "expected_original": "Third", "position": "first"}]
    report = apply_edits(src, edits, out)
    assert len(report["applied"]) == 1
    assert _bullets_of(out) == ["Third", "First", "Second"]


def test_overflow_flagged(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["Short"])
    out = tmp_path / "out.pptx"
    long_text = "A much longer replacement that far exceeds the original bullet length"
    edits = [{"operation": "replace", "section": "S", "target_id": "x.bullet1",
              "expected_original": "Short", "suggested": long_text, "budget": 5}]
    report = apply_edits(src, edits, out)
    assert len(report["skipped"]) == 1
    assert "layout budget" in report["skipped"][0]["detail"]
    assert report["ok"] is False


def test_dry_run_writes_nothing(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["Alpha"])
    out = tmp_path / "out.pptx"
    edits = [{"operation": "replace", "section": "S", "target_id": "x.bullet1",
              "expected_original": "Alpha", "suggested": "Beta", "budget": 50}]
    report = apply_edits(src, edits, out, dry_run=True)
    assert report["dry_run"] is True
    assert not out.exists()
    assert len(report["applied"]) == 1


def test_format_report():
    report = {
        "output_path": "out.pptx", "source_pptx": "src.pptx",
        "version": "ai_focused", "edits_found": 2, "dry_run": False,
        "applied": [{"operation": "replace", "section": "S", "detail": "ok"}],
        "flagged": [{"operation": "replace", "section": "S2", "detail": "check it"}],
        "skipped": [],
    }
    text = format_report(report)
    assert "out.pptx" in text
    assert "Needs your eye" in text


# ---------------------------------------------------------------------------
# Drive flow (mocked services)
# ---------------------------------------------------------------------------

class _FakeFiles:
    def __init__(self, existing_folders=None):
        self.existing = existing_folders or {}
        self.created = []
        self._resp = {}

    def list(self, q=None, fields=None, pageSize=None):
        self._q = q
        # extract name='...' from query
        import re as _re
        m = _re.search(r"name='([^']+)'", q or "")
        name = m.group(1) if m else ""
        self._resp = {"files": [{"id": self.existing[name]}] if name in self.existing else []}
        return self

    def create(self, body=None, media_body=None, fields=None):
        self.created.append(body)
        self._resp = {"id": "new-file-id", "webViewLink": "https://drive/fake"}
        return self

    def execute(self):
        return self._resp


class _FakeDrive:
    def __init__(self, existing_folders=None):
        self._files = _FakeFiles(existing_folders)

    def files(self):
        return self._files


def test_find_or_create_folder_existing():
    from job_agent.tailor import _find_or_create_folder
    drive = _FakeDrive(existing_folders={"2026_10": "folder-123"})
    fid = _find_or_create_folder(drive, "2026_10", "parent-1")
    assert fid == "folder-123"
    assert drive.files().created == []


def test_find_or_create_folder_creates():
    from job_agent.tailor import _find_or_create_folder
    drive = _FakeDrive()
    fid = _find_or_create_folder(drive, "2026_10", "parent-1")
    assert fid == "new-file-id"
    body = drive.files().created[0]
    assert body["name"] == "2026_10"
    assert body["parents"] == ["parent-1"]
    assert "folder" in body["mimeType"]


def test_upload_tailored_pptx(monkeypatch, tmp_path):
    import json as _json
    from datetime import datetime
    from job_agent import tailor as tailor_mod
    # upload_tailored_pptx files into the CURRENT month folder — key the fake
    # to whatever this month is. (A hardcoded "2026_10" broke this test at the
    # November rollover: the code looked up 2026_11, missed, and created one.)
    month = datetime.now().strftime("%Y_%m")
    drive = _FakeDrive(existing_folders={month: "folder-123"})
    # upload_tailored_pptx imports get_google_services from .drive_sync inside
    # the function, so patch it there.
    import job_agent.drive_sync as ds
    monkeypatch.setattr(ds, "get_google_services", lambda profile: (drive, None))

    out_dir = tmp_path / "app"
    out_dir.mkdir()
    (out_dir / "score.json").write_text(_json.dumps({"company": "Acme Corp"}))
    pptx = tmp_path / "t.pptx"
    pptx.write_bytes(b"fake")
    profile = {"tailoring": {"output_parent_folder_id": "parent-1"},
               "profile_sync": {"credentials_file": "x"}}
    result = tailor_mod.upload_tailored_pptx(profile, pptx, out_dir)
    assert result["folder_id"] == "folder-123"
    assert result["filename"].startswith("TheoKelly_CV_acme-corp_")
    assert not result["filename"].endswith(".pptx")
    body = drive.files().created[0]
    assert body["parents"] == ["folder-123"]
    # The create body carries the Slides MIME type: Drive converts the
    # uploaded PPTX so the copy lands as a native Google Slides doc.
    assert body["mimeType"] == "application/vnd.google-apps.presentation"


def test_tailor_from_output_dir_drive_base(monkeypatch, tmp_path):
    from job_agent import tailor as tailor_mod
    import job_agent.drive_sync as ds

    # fake output dir with a rec
    out_dir = tmp_path / "app"
    out_dir.mkdir()
    (out_dir / "resume_recommendation.md").write_text(
        "```json job-agent-resume-edits\n" + json.dumps({"schema_version": 2, "edits": [
            {"operation": "replace", "target_id": "x.bullet1", "section": "S",
             "expected_original": "Alpha", "suggested": "Beta", "budget": 50}]}) + "\n```\n")
    (out_dir / "grounding_check.md").write_text(
        "```json job-agent-grounding\n" + json.dumps({"status": "completed"}) + "\n```\n")
    src = tmp_path / "base.pptx"
    _make_pptx(src, ["Alpha", "Gamma"])

    def fake_download(profile, dest):
        import shutil as _sh
        _sh.copy(str(src), str(dest))
        return dest
    monkeypatch.setattr(tailor_mod, "download_base_pptx", fake_download)
    monkeypatch.setattr(tailor_mod, "_grounding_filter", lambda edits, profile: (edits, []))

    drive = _FakeDrive()
    monkeypatch.setattr(ds, "get_google_services", lambda profile: (drive, None))

    profile = {"tailoring": {"base_pptx_drive_id": "base-1",
                              "output_parent_folder_id": "parent-1",
                              "upload_to_drive": True},
               "profile_sync": {"credentials_file": "x"}}
    report = tailor_mod.tailor_from_output_dir(out_dir, profile)
    assert "Drive base (base-1)" in report["source_pptx"]
    assert len(report["applied"]) == 1
    assert (out_dir / "resume_tailored.pptx").exists()
    assert not report["drive_upload"]["filename"].endswith(".pptx")


def test_native_substring_never_wins(tmp_path):
    intro = "Workflows become AI-native through adoption."
    src = _make_pptx(tmp_path / "src.pptx", ["Native", intro])
    out = tmp_path / "out.pptx"
    report = apply_edits(src, [{"operation": "replace", "target_id": "introduction.p2",
        "section": "Introduction", "expected_original": intro,
        "suggested": "Revised introduction.", "budget": 100}], out)
    assert report["ok"] is True
    assert _bullets_of(out) == ["Native", "Revised introduction."]


def test_ambiguous_exact_target_fails_closed(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["Same", "Same"])
    report = apply_edits(src, [{"operation": "replace", "target_id": "x.bullet1",
        "expected_original": "Same", "suggested": "New", "budget": 20}], tmp_path / "o.pptx")
    assert report["ok"] is False and "ambiguous" in report["skipped"][0]["detail"]


def test_zero_edits_readback_ok(tmp_path):
    src = _make_pptx(tmp_path / "src.pptx", ["Alpha"])
    report = apply_edits(src, [], tmp_path / "o.pptx")
    assert report["ok"] is True and report["readback_errors"] == []


def _driver_dir(tmp_path, edits, status="completed"):
    out_dir = tmp_path / "app"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "resume_recommendation.md").write_text(
        "```json job-agent-resume-edits\n" + json.dumps(
            {"schema_version": 2, "edits": edits}) + "\n```\n")
    (out_dir / "grounding_check.md").write_text(
        "```json job-agent-grounding\n" + json.dumps({"status": status}) + "\n```\n")
    return out_dir


def _fake_base(monkeypatch, tmp_path):
    from job_agent import tailor as tailor_mod
    src = tmp_path / "base.pptx"
    _make_pptx(src, ["Alpha", "Gamma"])
    def fake_download(profile, dest):
        import shutil
        shutil.copy(str(src), str(dest))
        return dest
    monkeypatch.setattr(tailor_mod, "download_base_pptx", fake_download)
    return tailor_mod


def test_failed_grounding_refused_unless_explicit_override(monkeypatch, tmp_path):
    tailor_mod = _fake_base(monkeypatch, tmp_path)
    out_dir = _driver_dir(tmp_path, [], status="failed")
    profile = {"tailoring": {"base_pptx_drive_id": "base-1"}}
    with pytest.raises(ValueError, match="grounding check did not complete"):
        tailor_mod.tailor_from_output_dir(out_dir, profile, upload=False)
    report = tailor_mod.tailor_from_output_dir(
        out_dir, profile, upload=False, allow_ungrounded=True)
    assert report["ok"] is True and (out_dir / "resume_tailored.pptx").exists()


def test_upload_blocked_on_match_failure(monkeypatch, tmp_path):
    tailor_mod = _fake_base(monkeypatch, tmp_path)
    monkeypatch.setattr(tailor_mod, "_grounding_filter", lambda edits, profile: (edits, []))
    monkeypatch.setattr(tailor_mod, "upload_tailored_pptx",
                        lambda *a: (_ for _ in ()).throw(AssertionError("uploaded")))
    out_dir = _driver_dir(tmp_path, [{
        "operation": "replace", "target_id": "x.bullet1", "section": "S",
        "expected_original": "Missing", "suggested": "New", "budget": 50}])
    profile = {"tailoring": {"base_pptx_drive_id": "base-1",
                              "output_parent_folder_id": "parent-1",
                              "upload_to_drive": True}}
    report = tailor_mod.tailor_from_output_dir(out_dir, profile)
    assert report["ok"] is False and "drive_upload_blocked" in report
    assert (out_dir / "resume_tailored.pptx").exists()
