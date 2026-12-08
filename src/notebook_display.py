"""Readable tool-evidence display without network calls or input mutation."""

from __future__ import annotations

from html import escape
import json
from pathlib import Path
from typing import Any


def show_tool_evidence(evidence: list[dict]) -> None:
    """Show tool metadata and decoded text without dumping nested MCP JSON."""
    from IPython.display import HTML, display

    if not isinstance(evidence, list) or not evidence or any(
        not isinstance(item, dict) or not {"tool", "status", "output"}.issubset(item)
        for item in evidence
    ):
        raise ValueError("工具證據必須是包含 tool、status、output 的非空清單")

    def readable(value):
        if isinstance(value, str):
            try:
                decoded, end = json.JSONDecoder().raw_decode(value.lstrip())
            except json.JSONDecodeError:
                return value
            if not isinstance(decoded, (dict, list, str)):
                return value
            text = readable(decoded)
            remainder = value.lstrip()[end:].strip()
            return f"{text}\n\n{remainder}" if remainder else text
        if isinstance(value, list) and value:
            return "\n\n".join(readable(item) for item in value)
        if isinstance(value, dict):
            if isinstance(value.get("results"), list):
                return readable(value["results"])
            if {"title", "content", "contentUrl"}.issubset(value):
                return (
                    f"{readable(value['title'])}\n{readable(value['content'])}\n"
                    f"來源：{readable(value['contentUrl'])}"
                )
            for key in ("resource", "text", "content"):
                if key in value:
                    return readable(value[key])
        return json.dumps(value, ensure_ascii=False, indent=2)

    pre_style = "white-space:pre-wrap;overflow-wrap:anywhere;max-height:24em;overflow:auto"
    parts = [f"<section><strong>工具執行證據（{len(evidence)} 次呼叫）</strong>"]

    for item in evidence:
        text = readable(item["output"])
        preview = " ".join(text.split())
        if len(preview) > 180:
            preview = preview[:180] + "…（完整內容請展開）"

        status = {
            "completed": "已完成",
            "failed": "失敗",
            "in_progress": "執行中",
        }.get(item["status"], item["status"])

        rows = "".join(
            '<tr><th scope="row" style="text-align:left;vertical-align:top;white-space:nowrap;'
            f'padding:4px 12px 4px 0">{escape(label)}</th>'
            f'<td style="text-align:left;overflow-wrap:anywhere;padding:4px 0">{escape(str(value))}</td></tr>'
            for label, value in (
                ("工具名稱", item["tool"]),
                ("工具狀態", status),
                ("返回內容摘要", preview),
            )
        )
        parts.append(
            f'<table style="text-align:left"><tbody>{rows}</tbody></table>'
            f"<details><summary>展開完整工具結果（{len(text)} 字元）</summary>"
            f'<pre style="{pre_style}">{escape(text)}</pre></details>'
        )

    raw = json.dumps(evidence, ensure_ascii=False, indent=2)
    parts.append(
        "<details><summary>原始工具資料（排錯用）</summary>"
        f'<pre style="{pre_style}">{escape(raw)}</pre></details></section>'
    )
    display(HTML("".join(parts)))


def show_response_diagnostics(response: Any, response_path: str | Path) -> None:
    """Link the saved response and show only its actual Shell stdout/stderr."""
    from IPython.display import FileLink, HTML, display

    def field(value, name):
        return value.get(name) if isinstance(value, dict) else getattr(value, name, None)

    path = Path(response_path)
    if not path.is_file():
        raise FileNotFoundError(f"找不到本輪原始回應檔案：{path}")

    saved = json.loads(path.read_text(encoding="utf-8"))
    response_id = field(response, "id")
    if not response_id or not isinstance(saved, dict) or saved.get("id") != response_id:
        raise ValueError("原始回應檔案的 response ID 與本輪結果不符；未顯示連結")

    logs = []
    pip_lines = []
    markers = (
        "Collecting ",
        "Requirement already satisfied",
        "Installing collected packages:",
        "Successfully installed ",
        "ERROR:",
    )

    for item in field(response, "output") or []:
        if field(item, "type") != "shell_call_output":
            continue

        for output in field(item, "output") or []:
            stdout = field(output, "stdout") or ""
            stderr = field(output, "stderr") or ""
            outcome = field(output, "outcome")
            code = field(outcome, "exit_code")

            if field(outcome, "type") == "timeout":
                exit_label = "逾時"
            elif code is not None:
                exit_label = f"命令退出碼：{code}"
            else:
                exit_label = "未提供命令退出碼"

            logs.append((field(item, "call_id"), exit_label, stdout, stderr))
            pip_lines.extend(
                line
                for text in (stdout, stderr)
                for line in text.splitlines()
                if line.startswith(markers)
            )

    display(FileLink(str(path), result_html_prefix="原始 response.json： "))

    style = "white-space:pre-wrap;overflow-wrap:anywhere;max-height:24em;overflow:auto"
    parts = ["<section><strong>依賴安裝與 Shell 日誌</strong>"]

    if pip_lines:
        highlights = [
            line for line in pip_lines if line.startswith(("Successfully installed ", "ERROR:"))
        ]
        highlights = highlights or pip_lines[:8]
        parts.append(
            "<p>以下為本輪 Shell stdout／stderr 中的 pip 安裝日誌：</p>"
            f'<pre style="{style}">{escape(chr(10).join(highlights))}</pre>'
        )
    else:
        parts.append("<p>本次返回中未找到 pip 安裝日誌。</p>")

    if not logs:
        parts.append("<p>原始回應沒有 Shell stdout／stderr；請查看上方 response.json。</p>")

    for index, (call_id, exit_label, stdout, stderr) in enumerate(logs, 1):
        parts.append(
            f"<details><summary>Shell 日誌 {index}（{escape(exit_label)}）</summary>"
            f"<p>call ID：{escape(str(call_id))}</p>"
            f'<strong>stdout</strong><pre style="{style}">{escape(stdout) or "（空）"}</pre>'
            f'<strong>stderr</strong><pre style="{style}">{escape(stderr) or "（空）"}</pre>'
            "</details>"
        )

    display(HTML("".join(parts) + "</section>"))
