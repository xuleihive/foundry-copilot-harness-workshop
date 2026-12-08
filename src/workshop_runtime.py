"""Notebook 共用預檢、執行記錄與 Foundry 呼叫入口。"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from workshop_config import ROOT, load_env

CASE_FILES = {
    "tools": (),
    "skill": ("data/report_evidence.json", "data/skills/evidence-review/SKILL.md"),
    "01": ("data/sales.csv", "data/sales_expected.json"),
    "02": (
        "data/report_evidence.json",
        "data/templates/report_template.docx",
        "data/skills/evidence-review/SKILL.md",
    ),
    "03": ("data/video_policy.json",),
    "04": ("data/mcp_catalog.json",),
    "05": ("data/a2a_brief.json",),
    "06": ("data/research_brief.json",),
}

CASE_LABELS = {
    "tools": "Harness Shell 工具",
    "skill": "報告 Skill",
    "01": "CSV 銷售資料分析",
    "02": "Word 報告",
    "03": "行銷分鏡與影片",
    "04": "MCP 產品查詢",
    "05": "A2A 品牌審查",
    "06": "公開資料研究",
}


def agent_name_for(case: str) -> str:
    settings = load_env()
    agent_case = {"tools": "01", "skill": "02"}.get(case, case)
    name = settings.get(f"FOUNDRY_AGENT_{agent_case}") or settings["FOUNDRY_AGENT_NAME"]

    if not name or not name.strip():
        raise ValueError(f"請在 .env 填入 FOUNDRY_AGENT_{agent_case} 或 FOUNDRY_AGENT_NAME")

    return name.strip()


def run_record(
    step: str,
    mode: str,
    *,
    lesson: str | None = None,
    agent_name: str | None = None,
    conversation_id: str | None = None,
    response: Any = None,
    preflight_version: str | None = None,
) -> dict:
    if mode != "live":
        raise ValueError("本工作坊僅支援真實 Foundry 呼叫")

    record = {"課程": lesson} if lesson else {}
    record.update(
        {
            "步驟": step,
            "Agent": agent_name if agent_name else "未取得",
            "Agent 版本": "未取得",
            "UTC": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "response ID": getattr(response, "id", None) or "未取得",
            "conversation ID": conversation_id or "未取得",
        }
    )

    output_items = getattr(response, "output", None) or []
    if any(getattr(item, "type", None) == "mcp_approval_request" for item in output_items):
        record["回應狀態"] = "等待人工審批"
    elif getattr(response, "status", None):
        status_labels = {
            "completed": "Agent 回應完成",
            "failed": "Agent 回應失敗",
            "incomplete": "Agent 回應未完成",
            "cancelled": "已取消",
            "in_progress": "執行中",
            "queued": "排隊中",
        }
        record["回應狀態"] = status_labels.get(response.status, response.status)

    metadata = getattr(response, "metadata", None)
    if isinstance(metadata, dict) and metadata.get("agent_version"):
        record["Agent 版本"] = str(metadata["agent_version"])

    references = set()
    for item in output_items:
        ref = getattr(item, "agent_reference", None)
        name = ref.get("name") if isinstance(ref, dict) else getattr(ref, "name", None)
        ref_version = ref.get("version") if isinstance(ref, dict) else getattr(ref, "version", None)
        if name == agent_name and ref_version:
            references.add(str(ref_version))

    if record["Agent 版本"] == "未取得" and len(references) == 1:
        record["Agent 版本"] = references.pop()

    if preflight_version:
        record["呼叫前查得 Agent 版本"] = preflight_version

    for attribute, label in (("trace_id", "trace ID"), ("correlation_id", "correlation ID")):
        value = getattr(response, attribute, None)
        if value:
            record[label] = str(value)

    return record


def show_record(record: dict) -> None:
    from html import escape

    from IPython.display import HTML, display

    detail_keys = {
        "response ID",
        "conversation ID",
        "trace ID",
        "correlation ID",
        "呼叫前查得 Agent 版本",
    }

    def rows(items):
        return "".join(
            '<tr><th scope="row" style="text-align:left;vertical-align:top;white-space:nowrap;'
            'padding:4px 12px 4px 0">'
            f'{escape("時間（UTC）" if key == "UTC" else str(key))}</th>'
            '<td style="text-align:left;overflow-wrap:anywhere;'
            f'padding:4px 0">{escape(str(value))}</td></tr>'
            for key, value in items
        )

    preferred_order = {
        key: index
        for index, key in enumerate(("課程", "步驟", "Agent", "Agent 版本", "回應狀態", "UTC"))
    }
    summary = rows(
        sorted(
            ((key, value) for key, value in record.items() if key not in detail_keys),
            key=lambda item: preferred_order.get(item[0], len(preferred_order)),
        )
    )
    details = rows((key, value) for key, value in record.items() if key in detail_keys)

    html = f'<section><strong>執行記錄</strong><table style="text-align:left"><tbody>{summary}</tbody></table>'
    if details:
        html += (
            "<details><summary>Portal 識別值（展開核對同一次執行）</summary>"
            f'<table style="text-align:left"><tbody>{details}</tbody></table></details>'
        )

    display(HTML(html + "</section>"))


def parse_json(text: str | None, *, allow_fenced_note: bool = False) -> dict:
    if not text:
        raise ValueError("Agent 沒有回傳 JSON；請檢查 Agent 及工具設定")

    text = text.strip()
    fenced = re.fullmatch(
        r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if fenced:
        text = fenced.group(1)
    elif allow_fenced_note:
        fenced_with_note = re.fullmatch(
            r"```(?:json)?[ \t]*\r?\n((?:(?!```)[\s\S])*)\r?\n```([\s\S]*)",
            text,
            re.IGNORECASE,
        )
        if fenced_with_note and "```" not in fenced_with_note.group(2):
            if fenced_with_note.group(2).strip():
                print("Agent 在 JSON 後附有說明；僅驗證並套用 JSON 內容，完整回應已顯示。")
            text = fenced_with_note.group(1)

    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Agent 回應不是有效 JSON；請檢查輸出格式") from exc

    if not isinstance(value, dict):
        raise ValueError("Agent 必須回傳 JSON 物件")

    return value


def _toolbox_versions(project: Any, tools: list) -> list:
    """Resolve same-project Toolbox attachments through the authenticated SDK."""
    project_url = urlsplit(os.environ["FOUNDRY_PROJECT_ENDPOINT"].rstrip("/"))
    versions = []

    for tool in tools:
        if getattr(tool, "type", None) != "mcp":
            continue

        url = urlsplit(getattr(tool, "server_url", "") or "")
        if (url.scheme, url.netloc) != (project_url.scheme, project_url.netloc):
            continue

        prefix = project_url.path.rstrip("/") + "/toolboxes/"
        if not url.path.startswith(prefix):
            continue

        parts = url.path[len(prefix) :].split("/")
        if len(parts) == 2 and parts[1] == "mcp":
            toolbox_name = unquote(parts[0])
            toolbox_version = project.toolboxes.get(name=toolbox_name).default_version
        elif len(parts) == 4 and parts[1] == "versions" and parts[3] == "mcp":
            toolbox_name, toolbox_version = unquote(parts[0]), unquote(parts[2])
        else:
            continue

        versions.append(
            project.toolboxes.get_version(name=toolbox_name, version=toolbox_version)
        )

    return versions


def _require_harness_tools(tools: list, required: tuple[str, ...]) -> None:
    configs = [
        tool
        for tool in tools
        if getattr(tool, "type", None) == "microsoft_copilot_toolset_preview"
    ]
    if len(configs) > 1:
        raise ValueError("Agent 的 Harness 工具設定重複")
    if not configs:
        return

    toolset = configs[0]
    default = getattr(getattr(toolset, "default_config", None), "enabled", None)
    default = True if default is None else default

    overrides = {
        getattr(item, "name", None): getattr(item, "enabled", None)
        for item in (getattr(toolset, "configs", None) or [])
    }
    disabled = [
        name
        for name in required
        if not (default if overrides.get(name) is None else overrides[name])
    ]
    if disabled:
        raise ValueError(f"Agent 須啟用 Harness 工具：{', '.join(disabled)}")


def mcp_request_matches(project: Any, agent_name: str, request: Any, sku: str) -> bool:
    """Match the exact tool name emitted by Harness against the configured server label."""
    tools = project.agents.get(agent_name=agent_name).versions.latest.definition.tools or []
    mcp = [tool for tool in tools if getattr(tool, "type", None) == "mcp"]
    if len(mcp) != 1 or not getattr(mcp[0], "server_label", None):
        return False

    names = {"lookup_product_spec", f"{mcp[0].server_label}___lookup_product_spec"}
    try:
        args = (
            json.loads(request.arguments)
            if isinstance(request.arguments, str)
            else request.arguments
        )
    except (TypeError, json.JSONDecodeError):
        return False

    return request.name in names and isinstance(args, dict) and args == {"sku": sku}


def a2a_review_evidence(project: Any, agent_name: str, response: Any) -> dict:
    """Extract completed A2A reviewer output from the actual configured Toolbox call."""
    tools = project.agents.get(agent_name=agent_name).versions.latest.definition.tools or []
    toolboxes = _toolbox_versions(project, tools)

    labels = {
        getattr(tool, "server_label", "")
        for tool in tools
        if getattr(tool, "type", None) == "mcp"
    }
    connections = {
        tool.project_connection_id.rstrip("/").rsplit("/", 1)[-1]
        for toolbox in toolboxes
        for tool in (getattr(toolbox, "tools", None) or [])
        if getattr(tool, "type", None) == "a2a"
        and getattr(tool, "a2a_version", None) == "1.0"
        and getattr(tool, "project_connection_id", None)
    }
    expected_names = {
        f"{label}___{connection}___SendMessage"
        for label in labels
        for connection in connections
    }

    for item in getattr(response, "output", None) or []:
        if (
            getattr(item, "type", None) != "mcp_call"
            or getattr(item, "name", None) not in expected_names
            or getattr(item, "status", None) != "completed"
        ):
            continue

        try:
            results = json.loads(item.output)
            for result in results:
                task = json.loads(result["text"])
                if task.get("status", {}).get("state") != "TASK_STATE_COMPLETED":
                    continue

                for artifact in task.get("artifacts", []):
                    for part in artifact.get("parts", []):
                        if part.get("text"):
                            return {
                                "tool_name": item.name,
                                "target_review": parse_json(part["text"]),
                            }
        except (AttributeError, KeyError, TypeError, json.JSONDecodeError, ValueError):
            continue

    raise ValueError("本次回應沒有可核對的已完成 Toolbox A2A 目標審查結果。")


def check_case_configuration(project: Any, case: str, name: str) -> str | None:
    """Read the saved agent configuration; never treat it as proof of a tool invocation."""
    if case not in CASE_FILES:
        raise ValueError(f"未知案例：{case}")

    expected_name = os.environ.get("FOUNDRY_REPORT_SKILL_NAME", "").strip()
    expected_version = os.environ.get("FOUNDRY_REPORT_SKILL_VERSION", "").strip()
    if case in ("02", "skill") and (not expected_name or not expected_version):
        raise ValueError("02 須設定 FOUNDRY_REPORT_SKILL_NAME 與 FOUNDRY_REPORT_SKILL_VERSION")

    agent = project.agents.get(agent_name=name)
    if getattr(agent, "state", None) not in (None, "enabled"):
        raise ValueError("Agent 已停用，請先啟用 Agent")

    latest = agent.versions.latest
    definition = latest.definition
    if getattr(latest, "status", None) not in (None, "active"):
        raise ValueError("Agent 最新版本尚未啟用")

    is_harness_prompt = (
        getattr(definition, "kind", None) == "prompt"
        and getattr(getattr(definition, "harness", None), "type", None)
        == "microsoft_copilot_preview"
    )
    if not is_harness_prompt:
        raise ValueError("Agent 必須是啟用 Microsoft Copilot Harness 的 Prompt Agent")

    if not getattr(definition, "model", None):
        raise ValueError("Agent 未配置模型部署")

    tools = getattr(definition, "tools", None) or []
    if case == "01":
        _require_harness_tools(tools, ("filesystem_read", "filesystem_write", "shell"))
    elif case == "tools":
        _require_harness_tools(tools, ("shell",))

    if case in ("02", "skill"):
        skills = getattr(definition, "skills", None) or []
        skill_matched = any(
            getattr(skill, "name", None) == expected_name
            and getattr(skill, "version", None) == expected_version
            for skill in skills
        )
        if not skill_matched:
            raise ValueError("02 Agent 最新版本未連結指定的 Skill 版本")

    elif case == "04":
        mcp_tools = [tool for tool in tools if getattr(tool, "type", None) == "mcp"]
        allowed = getattr(mcp_tools[0], "allowed_tools", None) if len(mcp_tools) == 1 else None
        if not isinstance(allowed, list):
            allowed = getattr(allowed, "tool_names", None)

        if (
            len(mcp_tools) != 1
            or allowed != ["lookup_product_spec"]
            or getattr(mcp_tools[0], "require_approval", None) != "always"
            or not getattr(mcp_tools[0], "project_connection_id", None)
        ):
            raise ValueError(
                "04 Agent 需連接一個雲端產品目錄 MCP，allowed_tools 只填 lookup_product_spec（查詢產品規格），"
                "設定 project connection，並以 require_approval='always' 要求每次由本人批准；尚未送出請求"
            )

    elif case == "05":
        toolboxes = _toolbox_versions(project, tools)
        a2a = [
            tool
            for toolbox in toolboxes
            for tool in (getattr(toolbox, "tools", None) or [])
            if getattr(tool, "type", None) == "a2a"
            and getattr(tool, "a2a_version", None) == "1.0"
            and getattr(tool, "project_connection_id", None)
            and not getattr(tool, "base_url", None)
        ]
        if not a2a:
            raise ValueError("05 Agent 必須附加包含 A2A 1.0 project connection 的 Toolbox；不得同時設定 base_url")

        for tool in a2a:
            connection_name = tool.project_connection_id.rstrip("/").rsplit("/", 1)[-1]
            connection = project.connections.get(name=connection_name)
            if (
                getattr(connection, "type", None) != "RemoteA2A"
                or urlsplit(getattr(connection, "target", "") or "").scheme != "https"
            ):
                raise ValueError("05 A2A project connection 必須指向 HTTPS 的 RemoteA2A 目標")

    elif case == "06":
        search_types = {"web_search", "web_search_2025_08_26"}
        search = [tool for tool in tools if getattr(tool, "type", None) in search_types]
        if not search:
            search = [
                tool
                for toolbox in _toolbox_versions(project, tools)
                for tool in (getattr(toolbox, "tools", None) or [])
                if getattr(tool, "type", None) in search_types
            ]
        if not any(getattr(tool, "external_web_access", None) is not False for tool in search):
            raise ValueError("06 須配置允許即時網路存取的 Foundry Web Search")

    return getattr(latest, "version", None)


def preflight(case: str, *, lesson: str | None = None) -> None:
    """Stop before a case if local or readable Foundry configuration is missing."""
    if case not in CASE_FILES:
        raise ValueError(f"未知案例：{case}")

    name = agent_name_for(case)
    for relative in CASE_FILES[case]:
        if not (ROOT / relative).is_file():
            raise FileNotFoundError(f"{case} 缺少輸入或範本：{relative}")

    try:
        sdk_version = version("azure-ai-projects")
    except PackageNotFoundError as exc:
        raise RuntimeError("缺少 azure-ai-projects，請安裝 config/requirements.txt") from exc

    match = re.match(r"^(\d+)\.(\d+)", sdk_version)
    if not match or tuple(map(int, match.groups())) < (2, 9):
        raise RuntimeError(f"azure-ai-projects {sdk_version} 不支援本工作坊；需要 >=2.9.0")

    modules = ["azure.identity", "IPython"]
    if case == "01":
        modules.append("PIL")

    for module in modules:
        try:
            found = find_spec(module)
        except ModuleNotFoundError:
            found = None
        if found is None:
            raise RuntimeError(f"{case} 缺少 Python 套件 {module}，請安裝 config/requirements.txt")

    from azure.core.exceptions import ClientAuthenticationError, HttpResponseError

    from live_client import connect

    try:
        with connect(agent_name=name) as client:
            agent_version = check_case_configuration(client.project, case, name)
    except ClientAuthenticationError:
        raise RuntimeError("Microsoft Entra 驗證失敗；請確認登入的租戶與憑證，參閱 README") from None
    except HttpResponseError as exc:
        if exc.status_code in (401, 403):
            raise RuntimeError("無權讀取 Foundry Agent 或 Toolbox；請確認租戶、專案存取及角色") from None
        raise

    print(f"設定預檢｜{lesson or CASE_LABELS[case]}")
    print(f"Agent：{name}（讀取到的設定版本：{agent_version or '未取得'}）")
    print("檢查通過：本機依賴及本課所需的 Agent 配置。")
    print("本格僅讀取設定，尚未呼叫模型或執行工具。")


def live_start(case: str, prompt: str, attachment: str | Path | None = None):
    """建立新 conversation 並呼叫；由呼叫端統一顯示一份執行記錄。"""
    from live_client import connect, new_conversation, submit_turn, upload_input_file

    name = agent_name_for(case)
    client = connect(agent_name=name)
    try:
        check_case_configuration(client.project, case, name)
        conversation = new_conversation(client.openai)

        file_ids = []
        if attachment is not None:
            file_ids.append(upload_input_file(client.project_files, attachment).id)

        turn = submit_turn(client.openai, conversation.id, prompt, file_ids=file_ids)
    except Exception:
        client.close()
        raise

    return client, conversation.id, turn
