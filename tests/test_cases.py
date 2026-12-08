import csv
import json
import shutil
import subprocess
from decimal import Decimal

import pytest
from docx import Document

import cases


def report_payload():
    payload = cases.load_json(cases.DATA / "report_evidence.json")
    payload["report"] = {
        "title": "工作坊銷售報告",
        "summary": {"text": "合成訂單銷售額為 300000，銷售 9 件。", "evidence_ids": ["E1", "E2"]},
        "metrics": [
            {"name": "銷售額", "value": "300000", "evidence_ids": ["E1"]},
            {"name": "銷售件數", "value": "9", "evidence_ids": ["E2"]},
            {"name": "退貨件數", "value": "2", "evidence_ids": ["E3"]},
        ],
        "findings": [{"text": "合成資料記錄 2 件退貨。", "evidence_ids": ["E3"]}],
        "recommendations": [{"text": "建議人工檢視退貨原因。", "evidence_ids": ["E3"]}],
        "missing_information": [{"text": "待補資料：退貨原因。", "evidence_ids": ["E3"]}],
    }
    return payload


def storyboard_fixture():
    policy = cases.load_json(cases.DATA / "video_policy.json")
    return {"scenes": [
        {"asset": policy["approved_assets"][claim_id], "duration": 2,
         "description": policy["approved_descriptions"][claim_id],
         "caption": policy["approved_claims"][claim_id], "claim_ids": [claim_id]}
        for claim_id in policy["allowed_claim_ids"]
    ]}


def test_sales_against_independent_expected_results(tmp_path):
    result = cases.case_sales(cases.DATA / "sales.csv", tmp_path)
    expected = cases.load_json(cases.DATA / "sales_expected.json")
    assert result["reconciled"] is True
    for key in ("units", "returns", "net_units"):
        assert result[key] == expected[key]
    assert result["revenue"] == Decimal(expected["revenue"])
    with result["summary_csv"].open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == len(expected["groups"])
    for actual, wanted in zip(rows, expected["groups"]):
        assert actual == {k: str(v) for k, v in wanted.items()}
    chart = result["chart"].read_text(encoding="utf-8")
    assert "<svg" in chart and "120000" in chart and "DEMO-LAPTOP-001" in chart


@pytest.mark.parametrize("contents", [
    "sku,channel,units,revenue,returns\nA,線上,1,100,2\n",
    "sku,channel,units,revenue,returns\nA,線上,1,NaN,0\n",
    "sku,channel,units,revenue,returns\nA,線上,-1,100,0\n",
    "sku,channel\nA,線上\n",
    "sku,channel,units,revenue,returns\n",
])
def test_sales_rejects_bad_inputs(tmp_path, contents):
    file = tmp_path / "input.csv"
    file.write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError):
        cases.case_sales(file, tmp_path)


def test_report_evidence_and_deterministic_template(tmp_path):
    payload = report_payload()
    cases.validate_evidence(payload)
    first = cases.case_report(payload, tmp_path / "first.docx")
    second = cases.case_report(payload, tmp_path / "second.docx")
    assert first.read_bytes() == second.read_bytes()
    document = Document(first)
    text = "\n".join(p.text for p in document.paragraphs)
    assert all(heading in text for heading in ("摘要", "指標", "發現", "建議", "來源"))
    assert "[E1, E2]" in text and "E3：" in text and "2026-01-15" in text
    assert "待補資料：退貨原因" in text
    assert len(document.tables) == 1
    assert [cell.text for cell in document.tables[0].rows[1].cells] == ["銷售額", "300000", "E1"]
    assert "{{" not in text


@pytest.mark.parametrize("mutation", [
    lambda p: p["evidence"].pop(),
    lambda p: p["report"]["summary"].update(evidence_ids=["E999"]),
    lambda p: p["report"]["findings"][0].update(evidence_ids=[]),
    lambda p: p["report"]["metrics"][0].update(value="999"),
    lambda p: p["evidence"][0].update(date="2026-02-30"),
    lambda p: p["report"].update(recommendations=[]),
    lambda p: p["report"].update(missing_information=[]),
    lambda p: p["report"]["metrics"][0].update(evidence_ids=["E2"]),
])
def test_report_rejects_unsupported_or_missing_evidence(tmp_path, mutation):
    payload = report_payload()
    mutation(payload)
    with pytest.raises(ValueError):
        cases.case_report(payload, tmp_path / "bad.docx")
    assert not (tmp_path / "bad.docx").exists()


def test_report_rejects_template_without_required_headings(tmp_path):
    template = tmp_path / "bad.docx"
    Document().save(template)
    with pytest.raises(ValueError, match="模板"):
        cases.case_report(report_payload(), tmp_path / "out.docx", template)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="Optional renderer unit check; notebook Agents render in the cloud",
)
def test_video_real_playable_output_and_captions(tmp_path):
    storyboard = storyboard_fixture()
    result = cases.case_video(storyboard, tmp_path, human_confirmed=True)
    assert result["duration"] == 4
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration:stream=codec_type,width,height,r_frame_rate", "-of", "json",
                            str(result["video"])], capture_output=True, text=True, check=True)
    metadata = json.loads(probe.stdout)
    assert abs(float(metadata["format"]["duration"]) - 4) <= .1
    video = next(s for s in metadata["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"], video["r_frame_rate"]) == (640, 360, "25/1")
    assert any(s["codec_type"] == "subtitle" for s in metadata["streams"])
    subtitles = subprocess.run(["ffmpeg", "-v", "error", "-i", str(result["video"]), "-map", "0:s:0",
                                "-f", "srt", "-"], capture_output=True, text=True, check=True).stdout
    assert all(scene["caption"] in subtitles for scene in storyboard["scenes"])
    assert "00:00:02,000 --> 00:00:04,000" in subtitles
    frame = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(result["video"]),
                            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "ppm", "-"],
                           capture_output=True, check=True).stdout
    _, pixels = frame.split(b"\n255\n", 1)
    row = pixels[(310 * 640 + 200) * 3:(310 * 640 + 440) * 3]
    assert len({row[i:i + 3] for i in range(0, len(row), 3)}) > 5


@pytest.mark.parametrize("mutation", [
    lambda p: p["scenes"][0].update(asset="../x.mp4"),
    lambda p: p["scenes"][0].update(asset="green"),
    lambda p: p["scenes"][0].update(asset=[]),
    lambda p: p["scenes"][0].update(duration=1.01),
    lambda p: p["scenes"][0].update(duration=1),
    lambda p: p["scenes"][0].update(description=" "),
    lambda p: p["scenes"][0].update(description="保證全市場效能第一"),
    lambda p: p["scenes"][0].update(claim_ids=["UNAUTHORIZED"]),
    lambda p: p["scenes"][0].update(caption="Unapproved claim."),
    lambda p: p["scenes"][0].update(caption="虛構字幕"),
])
def test_storyboard_rejects_untrusted_inputs(mutation):
    storyboard = storyboard_fixture()
    mutation(storyboard)
    with pytest.raises(ValueError):
        cases.validate_storyboard(storyboard)


def test_confirmation_required_before_video(tmp_path):
    story = storyboard_fixture()
    with pytest.raises(PermissionError):
        cases.case_video(story, tmp_path)
    assert not list(tmp_path.iterdir())


def test_missing_ffmpeg_fails_clearly(tmp_path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("missing")
    monkeypatch.setattr(cases.subprocess, "run", missing)
    with pytest.raises(RuntimeError, match="FFmpeg"):
        cases.case_video(storyboard_fixture(), tmp_path, human_confirmed=True)
    assert not (tmp_path / "storyboard.mp4").exists()


def test_research_compare_fields_sources_and_missing():
    sample = {"description": "測試資料", "records": [
        {"product": "A", "field": "memory", "value": 16,
         "source_url": "https://example.test/a", "accessed_date": "2026-01-15"},
        {"product": "B", "field": "memory", "value": None,
         "source_url": None, "accessed_date": None},
    ]}
    result = cases.validate_research(sample)
    missing = next(r for r in result["records"] if r["value"] is None)
    assert missing["display_value"] == "待確認"
    assert all(r["source_url"].startswith("https://") and r["accessed_date"] for r in result["records"] if r["value"] is not None)
    sample["records"][0]["source_url"] = ""
    with pytest.raises(ValueError):
        cases.validate_research(sample)
    sample["records"][0]["source_url"] = "https://example.test/a"
    sample["records"][1].pop("value")
    with pytest.raises(ValueError):
        cases.validate_research(sample)
