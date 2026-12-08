"""工作坊的本機資料核對、報告與影片產生輔助函式。"""

from __future__ import annotations

import csv
import html
import json
import math
import re
import subprocess
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TEMPLATE = DATA / "templates" / "report_template.docx"
ASSETS = {"blue": "0x22577A", "green": "0x2F6B4F", "orange": "0xB65F24"}


def load_json(path: str | Path):
    """讀取 UTF-8 JSON 輸入。"""
    with Path(path).open(encoding="utf-8") as file:
        return json.load(file)


def _text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 必須是非空文字")
    return value.strip()


def _date(value) -> str:
    value = _text(value, "日期")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("日期必須是有效的 ISO 日期 YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError("日期必須是 YYYY-MM-DD")
    return value


def _money(value, label: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{label} 必須是有效金額") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{label} 必須是非負有限金額")
    return result


def _integer(value, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not (isinstance(value, int) or
                                       isinstance(value, str) and value.isdecimal()):
        raise ValueError(f"{label} 必須是整數")
    result = int(value)
    if result < minimum:
        raise ValueError(f"{label} 不可小於 {minimum}")
    return result


def case_sales(csv_path: str | Path, output_dir: str | Path) -> dict:
    """依 SKU 與通路彙總銷售件數、銷售額、退貨件數，核對明細及彙總。"""
    grouped = {}
    source_units = source_returns = 0
    source_revenue = Decimal(0)
    row_count = 0
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        required = {"sku", "channel", "units", "revenue", "returns"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames) or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("CSV 欄位缺漏或重複")
        for row in reader:
            if None in row:
                raise ValueError("CSV 資料欄位過多")
            sku = _text(row.get("sku"), "SKU")
            channel = _text(row.get("channel"), "通路")
            units = _integer(row.get("units"), "銷售件數")
            revenue = _money(row.get("revenue"), "銷售額")
            returns = _integer(row.get("returns"), "退貨件數")
            if returns > units:
                raise ValueError("退貨件數不可超過銷售件數")
            group = grouped.setdefault((sku, channel), {"units": 0, "revenue": Decimal(0), "returns": 0})
            group["units"] += units
            group["revenue"] += revenue
            group["returns"] += returns
            source_units += units
            source_revenue += revenue
            source_returns += returns
            row_count += 1
    if not row_count or sum(x["units"] for x in grouped.values()) != source_units or sum(
        (x["revenue"] for x in grouped.values()), Decimal(0)
    ) != source_revenue or sum(x["returns"] for x in grouped.values()) != source_returns:
        raise ValueError("CSV 無資料或彙總核對失敗")
    groups = [{"sku": sku, "channel": channel, **values,
               "net_units": values["units"] - values["returns"]}
              for (sku, channel), values in sorted(grouped.items())]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    summary = output / "sales_summary.csv"
    with summary.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["sku", "channel", "units", "revenue", "returns", "net_units"])
        writer.writeheader()
        writer.writerows(groups)
    chart = output / "sales_chart.svg"
    height = 60 + len(groups) * 55
    maximum = max(x["revenue"] for x in groups)
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{height}" viewBox="0 0 900 {height}">',
             '<title>合成銷售資料：SKU 與通路銷售額</title>',
             '<rect width="100%" height="100%" fill="white"/>',
             '<text x="20" y="25" font-size="18">SKU / 通路銷售額（合成資料）</text>']
    for index, group in enumerate(groups):
        y = 45 + index * 55
        amount = group["revenue"]
        width = float(amount / maximum * 360) if maximum else 0
        label = html.escape(f'{group["sku"]} / {group["channel"]}')
        lines.extend([f'<text x="20" y="{y + 20}" font-size="15">{label}</text>',
                      f'<rect x="300" y="{y}" width="{width:.2f}" height="28" fill="#22577a"/>',
                      f'<text x="{310 + width:.2f}" y="{y + 20}" font-size="15">{amount}</text>'])
    chart.write_text("\n".join(lines + ["</svg>"]), encoding="utf-8")
    return {"row_count": row_count, "units": source_units, "revenue": source_revenue,
            "returns": source_returns, "net_units": source_units - source_returns,
            "groups": groups, "summary_csv": summary, "chart": chart, "reconciled": True}


def validate_evidence(evidence: dict) -> dict:
    """驗證報告各段對輸入證據的引用；格式驗證不代表事實已查證。"""
    if not isinstance(evidence, dict):
        raise ValueError("證據必須是物件")
    items = evidence.get("evidence")
    if not isinstance(items, list) or not items:
        raise ValueError("至少需要一筆證據")
    indexed = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("證據項目必須是物件")
        identifier = _text(item.get("id"), "證據 ID")
        if identifier in indexed:
            raise ValueError("證據 ID 不可重複")
        indexed[identifier] = {"id": identifier, "value": _text(item.get("value"), "證據值"),
                               "source": _text(item.get("source"), "來源"), "date": _date(item.get("date"))}
    required = evidence.get("required_evidence_ids")
    if not isinstance(required, list) or not required:
        raise ValueError("必須列出必要證據 ID")
    required_ids = [_text(x, "必要證據 ID") for x in required]
    if len(set(required_ids)) != len(required_ids) or not set(required_ids).issubset(indexed):
        raise ValueError("必要證據缺失或重複")
    report = evidence.get("report")
    if not isinstance(report, dict):
        raise ValueError("缺少報告物件")
    used = set()

    def claim(item, *, metric=False):
        if not isinstance(item, dict):
            raise ValueError("報告項目必須是物件")
        refs = item.get("evidence_ids")
        if not isinstance(refs, list) or not refs:
            raise ValueError("報告每個項目必須引用證據 ID")
        refs = [_text(ref, "證據 ID") for ref in refs]
        if len(set(refs)) != len(refs) or not set(refs).issubset(indexed):
            raise ValueError("引用的證據 ID 缺失或重複")
        used.update(refs)
        if metric:
            value = _text(item.get("value"), "指標值")
            if value not in [indexed[ref]["value"] for ref in refs]:
                raise ValueError("指標值與引用證據不符")
            return {"name": _text(item.get("name"), "指標"), "value": value, "evidence_ids": refs}
        return {"text": _text(item.get("text"), "內容"), "evidence_ids": refs}

    clean_report = {"title": _text(report.get("title"), "標題"), "summary": claim(report.get("summary"))}
    for key in ("metrics", "findings", "recommendations", "missing_information"):
        values = report.get(key)
        if not isinstance(values, list) or not values:
            raise ValueError(f"{key} 不可為空")
        clean_report[key] = [claim(item, metric=key == "metrics") for item in values]
    if not set(required_ids).issubset(used):
        raise ValueError("必要證據未被報告引用")
    return {"evidence": list(indexed.values()), "required_evidence_ids": required_ids, "report": clean_report}


def _normalize_docx(path: Path) -> None:
    """固定 ZIP 順序與時間戳，使相同模板和資料產生相同位元組。"""
    with ZipFile(path) as archive:
        entries = [(name, archive.read(name)) for name in sorted(archive.namelist())]
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in entries:
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, content)


def case_report(evidence: dict, output_path: str | Path, template_path: str | Path = TEMPLATE) -> Path:
    """使用 python-docx 套用固定模板；不以語言模型補寫證據。"""
    from docx import Document

    clean = validate_evidence(evidence)
    document = Document(str(template_path))
    report = clean["report"]
    def cite(item):
        return f'{item["text"]} [{", ".join(item["evidence_ids"])}]'
    replacements = {
        "{{title}}": report["title"],
        "{{summary}}": cite(report["summary"]),
        "{{metrics}}": "",
        "{{findings}}": "\n".join(cite(item) for item in report["findings"]),
        "{{recommendations}}": "\n".join(
            cite(item) for item in report["recommendations"] + report["missing_information"]
        ),
        "{{sources}}": "\n".join(
            f'{item["id"]}：{item["source"]}；日期：{item["date"]}；值：{item["value"]}'
            for item in clean["evidence"]),
    }
    headings = {p.text for p in document.paragraphs if p.style.name.startswith("Heading")}
    if not {"摘要", "指標", "發現", "建議", "來源"}.issubset(headings):
        raise ValueError("模板缺少必要標題")
    counts = dict.fromkeys(replacements, 0)
    paragraphs = list(document.paragraphs)
    metric_paragraph = next((p for p in paragraphs if "{{metrics}}" in p.text), None)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)
    for paragraph in paragraphs:
        text = paragraph.text
        for token, value in replacements.items():
            counts[token] += text.count(token)
            text = text.replace(token, value)
        if text != paragraph.text:
            paragraph.text = text
    if any(count != 1 for count in counts.values()):
        raise ValueError("模板必須恰有各一個必要欄位")
    table = document.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, label in zip(table.rows[0].cells, ("指標", "數值", "證據 ID")):
        cell.text = label
    for metric in report["metrics"]:
        cells = table.add_row().cells
        cells[0].text = metric["name"]
        cells[1].text = metric["value"]
        cells[2].text = ", ".join(metric["evidence_ids"])
    metric_paragraph._p.addnext(table._tbl)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output))
    _normalize_docx(output)
    return output


def validate_storyboard(storyboard: dict, *, policy: dict | None = None) -> list[dict]:
    """依可信政策檢查素材、主張 ID、分鏡及總時長，不信任分鏡自帶白名單。"""
    if policy is None:
        policy = load_json(DATA / "video_policy.json")
    if not isinstance(policy, dict) or not isinstance(policy.get("allowed_claim_ids"), list) or not policy["allowed_claim_ids"]:
        raise ValueError("可信主張白名單不可為空")
    allowed = {_text(item, "允許的主張 ID") for item in policy["allowed_claim_ids"]}
    _text(policy.get("marketing_brief"), "行銷簡報")
    _text(policy.get("product"), "虛構產品")
    _text(policy.get("brand_voice"), "品牌語氣")
    approved_claims = policy.get("approved_claims")
    if not isinstance(approved_claims, dict) or set(approved_claims) != allowed:
        raise ValueError("可信政策必須為所有允許的主張提供文字")
    for value in approved_claims.values():
        _text(value, "核准主張文字")
    approved_descriptions = policy.get("approved_descriptions")
    if not isinstance(approved_descriptions, dict) or set(approved_descriptions) != allowed:
        raise ValueError("可信政策必須為所有允許的主張提供畫面描述")
    for value in approved_descriptions.values():
        _text(value, "核准畫面描述")
    approved_assets = policy.get("approved_assets")
    if not isinstance(approved_assets, dict) or set(approved_assets) != allowed or any(
        not isinstance(value, str) or value not in ASSETS for value in approved_assets.values()
    ):
        raise ValueError("可信政策必須為所有允許的主張提供已核准素材")
    expected = policy.get("expected_duration")
    if isinstance(expected, bool) or not isinstance(expected, (int, float)) or not math.isfinite(expected) or expected <= 0:
        raise ValueError("預期時長必須是正的有限數值")
    if not isinstance(storyboard, dict) or not isinstance(storyboard.get("scenes"), list):
        raise ValueError("分鏡必須含 scenes 清單")
    scenes = storyboard["scenes"]
    if not 1 <= len(scenes) <= 10:
        raise ValueError("分鏡數須為 1 至 10")
    cleaned = []
    total_frames = 0
    for scene in scenes:
        if not isinstance(scene, dict) or not isinstance(scene.get("asset"), str) or scene["asset"] not in ASSETS:
            raise ValueError("素材不在白名單")
        duration = scene.get("duration")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration):
            raise ValueError("時長必須是有限數值")
        frames = round(duration * 25)
        if duration <= 0 or duration > 15 or abs(duration * 25 - frames) > 1e-8:
            raise ValueError("每段時長須為 0–15 秒且精確對齊 25 fps")
        caption = _text(scene.get("caption"), "字幕")
        if len(caption) > 120 or not re.fullmatch(r"[A-Za-z0-9 ,.?!-]+", caption):
            raise ValueError("字幕限英文、數字及常用標點，最多 120 字；以確保預設字型可讀")
        description = _text(scene.get("description"), "分鏡描述")
        claims = scene.get("claim_ids")
        if not isinstance(claims, list) or not claims:
            raise ValueError("每個分鏡必須列出主張 ID")
        claims = [_text(claim, "主張 ID") for claim in claims]
        if not set(claims).issubset(allowed):
            raise ValueError("分鏡包含未授權的主張 ID")
        if len(claims) != 1 or caption != approved_claims[claims[0]]:
            raise ValueError("字幕必須完全符合對應的已核准主張文字")
        if description != approved_descriptions[claims[0]]:
            raise ValueError("畫面描述必須完全符合對應的已核准描述")
        if scene["asset"] != approved_assets[claims[0]]:
            raise ValueError("素材必須符合對應的已核准畫面")
        cleaned.append({"asset": scene["asset"], "duration": frames / 25, "caption": caption,
                        "description": description, "claim_ids": claims})
        total_frames += frames
    if total_frames > 1500:
        raise ValueError("總時長不得超過 60 秒")
    if abs(total_frames / 25 - expected) > 1e-8:
        raise ValueError("總時長不符合可信政策的預期時長")
    return cleaned


def _srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    hours, ms = divmod(ms, 3600000)
    minutes, ms = divmod(ms, 60000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def _media_command(args: list[str], *, text: bool = True):
    try:
        return subprocess.run(args, check=True, capture_output=True, text=text)
    except FileNotFoundError as exc:
        raise RuntimeError(f"找不到必要程式 {args[0]}；請安裝 FFmpeg 與 ffprobe") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr if text else exc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"{args[0]} 執行失敗：{detail.strip()}") from exc


def case_video(storyboard: dict, output_dir: str | Path, *, human_confirmed: bool = False,
               policy: dict | None = None) -> dict:
    """需明確人工確認後產出 MP4；色塊白名單與軟字幕均為模擬素材。"""
    if human_confirmed is not True:
        raise PermissionError("必須明確 human_confirmed=True 才可輸出影片")
    scenes = validate_storyboard(storyboard, policy=policy)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    captions = output / "captions.srt"
    video = output / "storyboard.mp4"
    blocks, cursor = [], 0.0
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for index, scene in enumerate(scenes, 1):
        end = cursor + scene["duration"]
        blocks.append(f'{index}\n{_srt_time(cursor)} --> {_srt_time(end)}\n{scene["caption"]}\n')
        cursor = end
        args += ["-f", "lavfi", "-i", f'color=c={ASSETS[scene["asset"]]}:s=640x360:r=25:d={scene["duration"]}']
    captions.write_text("\n".join(blocks), encoding="utf-8")
    filters = []
    for i, scene in enumerate(scenes):
        filters.append(f"[{i}:v]drawtext=text='{scene['caption']}':"
                       "fontcolor=white:fontsize=24:x=(w-text_w)/2:y=h-65:"
                       f"box=1:boxcolor=black@0.7:boxborderw=8[v{i}]")
    filters.append("".join(f"[v{i}]" for i in range(len(scenes))) + f"concat=n={len(scenes)}:v=1:a=0[v]")
    args += ["-i", str(captions), "-filter_complex", ";".join(filters),
             "-map", "[v]", "-map", f"{len(scenes)}:s:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-c:s", "mov_text", "-movflags", "+faststart", str(video)]
    try:
        _media_command(args)
        probe = _media_command(["ffprobe", "-v", "error", "-show_entries",
                                "format=duration:stream=codec_type", "-of", "json", str(video)])
        metadata = json.loads(probe.stdout)
        types = {stream["codec_type"] for stream in metadata["streams"]}
        if not {"video", "subtitle"}.issubset(types) or abs(float(metadata["format"]["duration"]) - cursor) > 0.1:
            raise ValueError("影片串流或總時長驗證失敗")
        decoded = _media_command(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:s:0", "-f", "srt", "-"]).stdout
        expected_blocks = [block.strip() for block in blocks]
        decoded_blocks = [block.strip() for block in decoded.strip().split("\n\n") if block.strip()]
        if decoded_blocks != expected_blocks:
            raise ValueError("影片字幕驗證失敗")
        _media_command(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0", "-f", "null", "-"])
    except Exception:
        video.unlink(missing_ok=True)
        raise
    return {"video": video, "captions": captions, "duration": cursor}


def validate_research(sample: dict) -> dict:
    """Validate an actual research response without claiming source accuracy."""
    if not isinstance(sample, dict):
        raise ValueError("研究回應必須是 JSON 物件")
    description = _text(sample.get("description"), "說明")
    records = sample.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError("研究資料不可為空")
    result = []
    seen = set()
    for item in records:
        if not isinstance(item, dict) or not {"product", "field", "value", "source_url", "accessed_date"}.issubset(item):
            raise ValueError("研究資料必須包含產品、規格、值、來源網址與查閱日期欄位")
        product = _text(item.get("product"), "產品")
        field = _text(item.get("field"), "規格")
        if (product, field) in seen:
            raise ValueError("產品規格不可重複")
        seen.add((product, field))
        value = item.get("value")
        url, accessed = item.get("source_url"), item.get("accessed_date")
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValueError("規格值格式不正確")
            if isinstance(value, str):
                value = _text(value, "規格值")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("規格值必須有限")
            url = _text(url, "來源網址")
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or any(char.isspace() for char in url) or parsed.username or parsed.password:
                raise ValueError("來源必須是 HTTP(S) 網址")
            accessed = _date(accessed)
        elif url is not None or accessed is not None:
            raise ValueError("缺值不應假稱有來源")
        result.append({"product": product, "field": field, "value": value,
                       "display_value": value if value is not None else "待確認",
                       "source_url": url, "accessed_date": accessed})
    if len({item["product"] for item in result}) < 2:
        raise ValueError("比較至少需要兩個產品")
    return {"description": description, "records": result}
