"""Resume tailoring: apply agent-generated edits to a PPTX copy.

Reads resume_recommendation.md from an application output directory, copies
the base resume PPTX, and applies replace/reorder edits with formatting
preserved. Flags anything that might have overflowed for a quick visual
check. A human review pass over the tailored PPTX is still expected — this
removes the mechanical toil, not the judgment.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pptx import Presentation

MOVE_FIRST = "__FIRST__"
OVERFLOW_HEADROOM = 1.1  # flag a text frame that grows more than 10%


# ---------------------------------------------------------------------------
# Recommendation parsing and stable editable targets
# ---------------------------------------------------------------------------

RESUME_JSON_FENCE = "job-agent-resume-edits"
GROUNDING_JSON_FENCE = "job-agent-grounding"


def _fenced_json(text: str, label: str) -> dict | None:
    m = re.search(r"```json " + re.escape(label) + r"\s*\n(.*?)\n```", text or "", re.S)
    if not m:
        return None
    return json.loads(m.group(1))


def parse_recommendation(md_text: str) -> tuple[str | None, list[dict]]:
    """Parse a v2 ID-based recommendation.

    Legacy free-text recommendations are refused rather than fuzzy-matched:
    that fallback wrote introductions into short sidebar fields. Regenerate
    the packet so edits carry stable target IDs and expected originals.
    """
    data = _fenced_json(md_text, RESUME_JSON_FENCE)
    if data is None:
        raise ValueError(
            "legacy resume recommendation has no stable target IDs; "
            "regenerate materials before tailoring")
    if data.get("schema_version") != 2:
        raise ValueError("unsupported resume recommendation schema; regenerate materials")
    return None, list(data.get("edits") or [])


def grounding_status(text: str) -> dict | None:
    try:
        return _fenced_json(text, GROUNDING_JSON_FENCE)
    except (ValueError, json.JSONDecodeError):
        return None


def _slug_id(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-") or "section"


def _strip_md(text: str) -> str:
    return text.strip().strip("*").strip()


def editable_targets_from_markdown(resume_text: str) -> list[dict]:
    """Stable logical paragraph targets from the resume mirror.

    IDs are structural (section/subsection/index), never model-invented.
    Headline and tech-stack values repeat on both pages of the reference
    deck, so they are marked duplicate_ok; every other target must resolve
    to exactly one PPTX paragraph.
    """
    targets: list[dict] = []
    section = ""
    subsection = ""
    counters: dict[str, int] = {}
    header_seen = 0

    def add(target_id, sec, original, budget=None, duplicate_ok=False, kind="paragraph"):
        original = original.strip()
        if not original or any(t["target_id"] == target_id for t in targets):
            return
        targets.append({
            "target_id": target_id, "section": sec, "original": original,
            "budget": budget if budget is not None else len(original),
            "duplicate_ok": duplicate_ok, "kind": kind,
            # Compatibility for callers that still call these budgets.
            "locator": target_id,
        })

    for raw in (resume_text or "").splitlines():
        line = raw.strip()
        if line.startswith("## "):
            section = line[3:].strip(); subsection = ""; continue
        if line.startswith("### "):
            subsection = line[4:].split("|")[0].strip(); continue
        if not line or line.startswith((">", "# ")):
            continue
        sec_id = _slug_id(section)
        if section == "Header" and line.startswith("**"):
            header_seen += 1
            if header_seen == 2:
                text = _strip_md(line)
                add("header.headline", section, text, budget=max(42, len(text)),
                    duplicate_ok=True, kind="headline")
            continue
        if section == "Introduction" and not line.startswith(("-", "*")):
            counters[sec_id] = counters.get(sec_id, 0) + 1
            add(f"introduction.p{counters[sec_id]}", section, line, kind="introduction")
            continue
        if section in ("Work Experience", "Early Career"):
            sub = _slug_id(subsection)
            if line.startswith("- "):
                key = f"{sec_id}.{sub}.bullet"
                counters[key] = counters.get(key, 0) + 1
                add(f"{key}{counters[key]}", f"{section} | {subsection}",
                    line[2:].strip(), kind="bullet")
            elif line.startswith("**Tech:**"):
                text = "Tech: " + line[len("**Tech:**"):].strip()
                add(f"{sec_id}.{sub}.tech", f"{section} | {subsection}", text,
                    budget=len(text) + 20, kind="tech")
            continue
        if section.startswith("Tech Stack") and line.startswith("- **"):
            m = re.match(r"- \*\*(.+?):\*\*\s*(.+)", line)
            if m:
                label, value = m.groups()
                add(f"tech-stack.{_slug_id(label)}", section, value,
                    budget=len(value) + 20, duplicate_ok=True, kind="tech_stack")
            continue
        if section == "Selected Project":
            counters[sec_id] = counters.get(sec_id, 0) + 1
            add(f"selected-project.p{counters[sec_id]}", section, _strip_md(line),
                kind="project")
            continue
        if section == "Education" and not line.startswith("**"):
            counters[sec_id] = counters.get(sec_id, 0) + 1
            add(f"education.p{counters[sec_id]}", section, line, kind="education")
    return targets


def budgets_from_markdown(resume_text: str) -> list[dict]:
    """Backward-compatible name; now returns full stable targets."""
    return editable_targets_from_markdown(resume_text)


# ---------------------------------------------------------------------------
# PPTX editing
# ---------------------------------------------------------------------------

def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _iter_paragraphs(prs):
    for slide in prs.slides:
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            for para in shape.text_frame.paragraphs:
                yield shape, para


def _replace_paragraph_text(para, new_text: str) -> None:
    """Replace paragraph text, keeping the first run's font formatting."""
    font = None
    for run in para.runs:
        if run.text.strip():
            font = run.font
            break
    para.text = new_text
    if font is None or not para.runs:
        return
    new_font = para.runs[0].font
    try:
        if font.size is not None:
            new_font.size = font.size
        if font.bold is not None:
            new_font.bold = font.bold
        if font.italic is not None:
            new_font.italic = font.italic
        if font.name is not None:
            new_font.name = font.name
        rgb = font.color.rgb
        if rgb is not None:
            new_font.color.rgb = rgb
    except Exception:
        pass


def _move_paragraph_after(para, para_after, text_frame) -> None:
    """Move para to directly after para_after (or first if para_after is None)."""
    txBody = text_frame._txBody
    p_el = para._p
    txBody.remove(p_el)
    if para_after is None:
        first_p = next((el for el in txBody if el.tag.endswith("}p")), None)
        if first_p is not None:
            first_p.addprevious(p_el)
        else:
            txBody.append(p_el)
    else:
        para_after._p.addnext(p_el)


def _paragraph_records(prs):
    records = []
    for slide_idx, slide in enumerate(prs.slides):
        for shape_idx, shape in enumerate(slide.shapes):
            if not shape.has_text_frame:
                continue
            for para_idx, para in enumerate(shape.text_frame.paragraphs):
                records.append({
                    "slide": slide_idx, "shape_index": shape_idx,
                    "shape_id": shape.shape_id, "para_index": para_idx,
                    "shape": shape, "para": para,
                    "shape_key": (slide_idx, shape_idx, shape.shape_id),
                })
    return records


def _resolve_exact(prs, expected: str, duplicate_ok: bool = False):
    target = _norm(expected)
    if not target:
        return [], "missing expected original text"
    found = [r for r in _paragraph_records(prs) if _norm(r["para"].text) == target]
    if not found:
        return [], "expected original text not found exactly"
    if len(found) > 1 and not duplicate_ok:
        return [], f"ambiguous target: {len(found)} exact paragraphs"
    return found, ""


def _apply_replace(prs, edit: dict) -> dict:
    expected = (edit.get("expected_original") or edit.get("original") or "").strip()
    suggested = (edit.get("suggested") or "").strip()
    if not edit.get("target_id"):
        return {"status": "skipped", "detail": "missing stable target_id"}
    if not suggested:
        return {"status": "skipped", "detail": "empty suggested text"}
    budget = edit.get("budget")
    if budget is not None and len(suggested) > int(budget):
        return {"status": "skipped",
                "detail": f"suggested text exceeds layout budget ({len(suggested)} > {budget})"}
    found, error = _resolve_exact(prs, expected, bool(edit.get("duplicate_ok")))
    if error:
        return {"status": "skipped", "detail": error}
    for record in found:
        _replace_paragraph_text(record["para"], suggested)
    return {"status": "applied", "detail": f"replaced {len(found)} exact paragraph(s)",
            "shape_keys": [r["shape_key"] for r in found]}


def _apply_reorder(prs, edit: dict) -> dict:
    if not edit.get("target_id"):
        return {"status": "skipped", "detail": "missing stable target_id"}
    expected = (edit.get("expected_original") or edit.get("original") or "").strip()
    found, error = _resolve_exact(prs, expected, False)
    if error:
        return {"status": "skipped", "detail": error}
    record = found[0]
    if edit.get("position") == "first" or edit.get("suggested") == MOVE_FIRST:
        _move_paragraph_after(record["para"], None, record["shape"].text_frame)
        return {"status": "applied", "detail": "moved to first in its text frame",
                "shape_keys": [record["shape_key"]]}
    if not edit.get("after_target_id"):
        return {"status": "skipped", "detail": "reorder needs after_target_id or position=first"}
    anchor_text = (edit.get("after_expected_original") or "").strip()
    anchors, error = _resolve_exact(prs, anchor_text, False)
    if error:
        return {"status": "skipped", "detail": f"anchor {error}"}
    anchor = anchors[0]
    if anchor["shape_key"] != record["shape_key"]:
        return {"status": "skipped", "detail": "anchor is not in the same text frame"}
    _move_paragraph_after(record["para"], anchor["para"], record["shape"].text_frame)
    return {"status": "applied", "detail": "moved after explicit anchor",
            "shape_keys": [record["shape_key"]]}


def _shape_snapshot(prs) -> dict:
    snap = {}
    for slide_idx, slide in enumerate(prs.slides):
        for shape_idx, shape in enumerate(slide.shapes):
            if shape.has_text_frame:
                snap[(slide_idx, shape_idx, shape.shape_id)] = [
                    p.text for p in shape.text_frame.paragraphs]
    return snap


def apply_edits(pptx_path: Path | str, edits: list[dict],
                output_path: Path | str, dry_run: bool = False) -> dict:
    """Apply ID-based edits fail-closed and verify the saved deck.

    Only shapes named by successful edits may differ from the base. The
    reopened file must also match the in-memory result exactly.
    """
    pptx_path, output_path = Path(pptx_path), Path(output_path)
    prs = Presentation(str(pptx_path))
    before = _shape_snapshot(prs)
    from . import layout_check
    layout_before = layout_check.snapshot_lines(prs)
    applied, skipped, flagged = [], [], []
    intended: set = set()
    for edit in edits:
        op = edit.get("operation", "replace")
        result = _apply_reorder(prs, edit) if op == "reorder" else _apply_replace(prs, edit)
        intended.update(result.pop("shape_keys", []))
        result.update({"section": edit.get("section", ""), "operation": op,
                       "target_id": edit.get("target_id", "")})
        (applied if result["status"] == "applied" else
         flagged if result["status"] == "flagged" else skipped).append(result)
    flagged.extend(layout_check.flags_from_snapshot(prs, layout_before))
    after = _shape_snapshot(prs)
    readback_errors = []
    for key, texts in before.items():
        if key not in intended and after.get(key) != texts:
            readback_errors.append(f"unintended paragraph change in shape {key}")
    if not dry_run:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(output_path))
        reopened = _shape_snapshot(Presentation(str(output_path)))
        if reopened != after:
            readback_errors.append("saved deck does not match the verified in-memory result")
    for error in readback_errors:
        flagged.append({"section": "", "operation": "read-back", "status": "flagged",
                        "detail": error, "target_id": ""})
    return {"output_path": str(output_path), "applied": applied, "skipped": skipped,
            "flagged": flagged, "dry_run": dry_run,
            "ok": not skipped and not flagged, "readback_errors": readback_errors}


# ---------------------------------------------------------------------------
# Google Drive: base download + tailored upload
# ---------------------------------------------------------------------------

def _tailoring_cfg(profile: dict) -> dict:
    return profile.get("tailoring") or {}


def download_base_pptx(profile: dict, dest: Path) -> Path:
    """Download the static base resume as PPTX (tailoring.base_pptx_drive_id).

    Handles both native .pptx files and Google Slides docs (exported as PPTX).
    """
    from .drive_sync import get_google_services
    from googleapiclient.http import MediaIoBaseDownload

    file_id = _tailoring_cfg(profile).get("base_pptx_drive_id")
    if not file_id:
        raise ValueError("tailoring.base_pptx_drive_id is not set in theo.yaml")
    drive, _ = get_google_services(profile)
    meta = drive.files().get(fileId=file_id, fields="mimeType,name").execute()
    if meta.get("mimeType") == "application/vnd.google-apps.presentation":
        request = drive.files().export_media(
            fileId=file_id,
            mimeType="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
    else:
        request = drive.files().get_media(fileId=file_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as f:
        downloader = MediaIoBaseDownload(f, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return dest


def _find_or_create_folder(drive, name: str, parent_id: str) -> str:
    """Return the Drive folder id for `name` under parent, creating it if needed."""
    q = (f"name='{name}' and '{parent_id}' in parents "
         f"and mimeType='application/vnd.google-apps.folder' and trashed=false")
    resp = drive.files().list(q=q, fields="files(id, name)", pageSize=10).execute()
    files = resp.get("files", [])
    if files:
        return files[0]["id"]
    created = drive.files().create(
        body={"name": name, "mimeType": "application/vnd.google-apps.folder",
              "parents": [parent_id]},
        fields="id",
    ).execute()
    return created["id"]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]


def upload_tailored_pptx(profile: dict, local_path: Path, output_dir: Path) -> dict:
    """Upload the tailored resume to the current YYYY_MM folder in Drive.

    The edited PPTX is converted to a native Google Slides doc on upload
    (the create body carries the Slides MIME type), so tailored copies
    always land as Slides regardless of the base format.

    Returns {file_id, web_link, folder_id, filename}. Company/date for the
    filename come from score.json in the output dir when available.
    """
    from .drive_sync import get_google_services
    from googleapiclient.http import MediaFileUpload
    from datetime import datetime

    cfg = _tailoring_cfg(profile)
    parent_id = cfg.get("output_parent_folder_id")
    if not parent_id:
        raise ValueError("tailoring.output_parent_folder_id is not set in theo.yaml")

    company, datestr = "resume", datetime.now().strftime("%Y-%m-%d")
    score_path = Path(output_dir) / "score.json"
    if score_path.exists():
        try:
            import json
            score = json.loads(score_path.read_text())
            company = _slug(score.get("company", "resume")) or "resume"
        except Exception:
            pass

    drive, _ = get_google_services(profile)
    month = datetime.now().strftime("%Y_%m")
    folder_id = _find_or_create_folder(drive, month, parent_id)
    filename = f"TheoKelly_CV_{company}_{datestr}"
    media = MediaFileUpload(str(local_path),
                            mimetype="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                            resumable=True)
    created = drive.files().create(
        body={"name": filename, "parents": [folder_id],
              "mimeType": "application/vnd.google-apps.presentation"},
        media_body=media,
        fields="id, webViewLink",
    ).execute()
    return {"file_id": created["id"],
            "web_link": created.get("webViewLink", ""),
            "folder_id": folder_id,
            "filename": filename}


def _grounding_filter(edits: list[dict], profile: dict) -> tuple[list[dict], list[dict]]:
    """Backstop: block replace edits whose numbers aren't grounded in the
    profile source materials (protects recommendation files written before
    the generation gate existed, or edited by hand).

    Returns (kept_edits, skip_entries). Text edits fail closed when the
    grounding corpus is unavailable; reorders add no claims and may proceed.
    """
    try:
        from .config import ensure_profile_fresh, load_profile_files
        from .generation.claim_check import build_corpus, check_edit
        ensure_profile_fresh(profile)
        files = load_profile_files()
        corpus = build_corpus(list(files.values()))
        if not corpus.index:
            raise ValueError("grounding corpus is empty")
        kept, skips = [], []
        for edit in edits:
            flags = []
            if edit.get("operation", "replace") != "reorder":
                probe = dict(edit)
                probe["original"] = edit.get("expected_original") or edit.get("original") or ""
                if edit.get("operation") in ("substitute", "headline", "project", "tech_stack"):
                    probe["original"] = ""
                flags = check_edit(probe, corpus, require_quote=False)
            if flags:
                skips.append({
                    "section": edit.get("section", ""),
                    "operation": edit.get("operation", "replace"),
                    "status": "skipped",
                    "detail": f"grounding check: {flags[0]}",
                })
            else:
                kept.append(edit)
        return kept, skips
    except Exception as e:
        kept, skips = [], []
        for edit in edits:
            if edit.get("operation", "replace") == "reorder":
                kept.append(edit)
            else:
                skips.append({"section": edit.get("section", ""),
                              "operation": edit.get("operation", "replace"),
                              "status": "skipped",
                              "detail": f"grounding check unavailable: {e}"})
        return kept, skips


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def tailor_from_output_dir(output_dir: Path | str, profile: dict,
                           dry_run: bool = False,
                           upload: bool | None = None,
                           allow_ungrounded: bool = False) -> dict:
    """Run the full tailor flow for one application output directory.

    Always writes resume_tailored.pptx locally. When upload is enabled (or
    tailoring.upload_to_drive is true and output_parent_folder_id is set),
    also uploads to the current YYYY_MM folder in Drive.
    """
    import tempfile

    output_dir = Path(output_dir)
    rec_path = output_dir / "resume_recommendation.md"
    if not rec_path.exists():
        raise FileNotFoundError(f"No resume_recommendation.md in {output_dir}")
    _version, edits = parse_recommendation(rec_path.read_text())
    grounding_path = output_dir / "grounding_check.md"
    grounding = grounding_status(grounding_path.read_text()) if grounding_path.exists() else None
    if not allow_ungrounded and (not grounding or grounding.get("status") != "completed"):
        raise ValueError(
            "grounding check did not complete; regenerate materials or pass "
            "the explicit ungrounded override")
    edits_found = len(edits)
    edits, grounding_skips = _grounding_filter(edits, profile)

    cfg = _tailoring_cfg(profile)
    if not cfg.get("base_pptx_drive_id"):
        raise ValueError(
            "tailoring.base_pptx_drive_id is not set — the live Drive base "
            "is the only resume source.")
    tmp_base = Path(tempfile.mkdtemp(prefix="tailor_base_")) / "base.pptx"
    pptx_path = download_base_pptx(profile, tmp_base)
    source_desc = f"Drive base ({cfg['base_pptx_drive_id']})"

    out_path = output_dir / "resume_tailored.pptx"
    report = apply_edits(pptx_path, edits, out_path, dry_run=dry_run)
    if grounding_skips:
        report["skipped"] = grounding_skips + report["skipped"]
        report["ok"] = False
    report["source_pptx"] = source_desc
    report["edits_found"] = edits_found

    if tmp_base and tmp_base.exists():
        tmp_base.unlink()

    want_upload = cfg.get("upload_to_drive", False) if upload is None else upload
    if want_upload and not dry_run and not report.get("ok", False):
        report["drive_upload_blocked"] = (
            "matching, layout, grounding, or read-back checks failed; "
            "local PPTX retained for inspection")
    elif want_upload and not dry_run:
        if cfg.get("output_parent_folder_id"):
            try:
                report["drive_upload"] = upload_tailored_pptx(profile, out_path, output_dir)
            except Exception as e:
                report["drive_upload_error"] = str(e)
        else:
            report["drive_upload_error"] = "tailoring.output_parent_folder_id is not set"
    return report


def format_report(report: dict) -> str:
    """Human-readable summary of a tailor run."""
    lines = [
        f"Tailored resume: {report['output_path']}{' (dry run — not written)' if report['dry_run'] else ''}",
        f"Source: {report['source_pptx']}  ({report['edits_found']} edits found)",
        "",
    ]
    if report.get("drive_upload"):
        up = report["drive_upload"]
        lines.append(f"Drive: uploaded as {up['filename']}")
        if up.get("web_link"):
            lines.append(f"       {up['web_link']}")
        lines.append("")
    if report.get("drive_upload_error"):
        lines.append(f"Drive upload failed: {report['drive_upload_error']}")
        lines.append("")
    if report.get("drive_upload_blocked"):
        lines.append(f"Drive upload blocked: {report['drive_upload_blocked']}")
        lines.append("")
    if report["applied"]:
        lines.append("Applied:")
        for r in report["applied"]:
            lines.append(f"  [{r['operation']}] {r['section']}: {r['detail']}")
    if report["flagged"]:
        lines.append("Needs your eye:")
        for r in report["flagged"]:
            sec = f"{r['section']}: " if r["section"] else ""
            lines.append(f"  ! {sec}{r['detail']}")
    if report["skipped"]:
        lines.append("Skipped:")
        for r in report["skipped"]:
            lines.append(f"  - [{r['operation']}] {r['section']}: {r['detail']}")
    if not report["applied"] and not report["flagged"] and not report["skipped"]:
        lines.append("No edits found in the recommendation.")
    return "\n".join(lines)
