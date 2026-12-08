"""Prepare workshop agents and the in-project A2A review connection."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import (
    A2AProtocolConfiguration,
    A2AProtocolVersion,
    A2AToolboxTool,
    AgentCard,
    AgentCardSkill,
    AgentEndpointConfig,
    CreateSkillVersionFromFilesBody,
    MCPTool,
    MicrosoftCopilotHarness,
    PromptAgentDefinition,
    ProtocolConfiguration,
    ResponsesProtocolConfiguration,
    SkillReference,
    WebSearchTool,
)
from azure.identity import DefaultAzureCredential
from workshop_config import load_env, require_setting, save_settings

ROOT = Path(__file__).resolve().parents[1]
INSTRUCTIONS = {
    "01": "協助使用者完成工作區與資料分析任務，如實回報工具使用和產物。",
    "02": "遵守報告 Skill 與使用者的證據及 JSON 格式。",
    "03": "嚴格遵循使用者給出的核准政策，只輸出要求的行銷文案與分鏡 JSON。",
    "04": "你是產品規格查詢助理，必須使用 lookup_product_spec 工具查詢，對拒絕或缺失資料不得猜測。",
    "05": "你是品牌審查協調者。必須使用已配置 Toolbox 將審查委派給品牌審查 Agent。工具失敗時明確說明審查未完成，絕不自行冒充已委派。只按使用者指定格式回覆。",
    "06": "使用 Web Search 查證公開產品資料，據來源回答並遵守要求的 JSON 格式。",
}


_TRANSIENT_AZ_ERRORS = (
    "SSLEOFError",
    "UNEXPECTED_EOF_WHILE_READING",
    "SSLError",
    "ConnectionResetError",
    "RemoteDisconnected",
    "Max retries exceeded",
    "ConnectionError",
    "ReadTimeout",
    "ConnectTimeout",
)


def az_json(*args: str, retries: int = 3) -> object:
    command = ["az", *args, "--output", "json", "--only-show-errors"]

    for attempt in range(retries):
        try:
            result = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
            )
            return json.loads(result.stdout) if result.stdout.strip() else None
        except FileNotFoundError as exc:
            raise RuntimeError("此資源／權限操作需要 Azure CLI；請安裝並執行 az login。") from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").strip()
            is_transient = any(marker in stderr for marker in _TRANSIENT_AZ_ERRORS)
            if is_transient and attempt + 1 < retries:
                time.sleep(attempt + 1)
                continue
            raise RuntimeError(f"Azure CLI 操作失敗：{stderr}") from exc


def resolve_project_id(endpoint: str) -> str:
    """Resolve and verify the management resource against the supplied endpoint."""
    project_name = urlsplit(endpoint.rstrip("/")).path.rsplit("/", 1)[-1]
    resources = az_json(
        "resource",
        "list",
        "--resource-type",
        "Microsoft.CognitiveServices/accounts/projects",
        "--query",
        "[].{id:id,name:name}",
    )

    matches = []
    for resource in resources:
        if resource["name"].rsplit("/", 1)[-1].lower() != project_name.lower():
            continue

        details = az_json(
            "resource",
            "show",
            "--ids",
            resource["id"],
            "--api-version",
            "2025-06-01",
            "--query",
            '{id:id,endpoint:properties.endpoints."AI Foundry API"}',
        )
        if (details.get("endpoint") or "").rstrip("/").lower() == endpoint.rstrip("/").lower():
            matches.append(details["id"])

    if len(matches) != 1:
        raise ValueError("無法在 Azure CLI 目前訂閱中唯一確認 Project Endpoint；請檢查登入、訂閱與讀取權限。")

    return matches[0]


def create_connection(project_id: str, name: str, category: str, target: str) -> None:
    body = {
        "properties": {
            "authType": "UserEntraToken",
            "category": category,
            "target": target,
            "isSharedToAll": True,
            "audience": "https://ai.azure.com",
            "metadata": {"ApiType": "Azure"},
        }
    }
    az_json(
        "rest",
        "--method",
        "put",
        "--url",
        f"https://management.azure.com{project_id}/connections/{name}?api-version=2025-04-01-preview",
        "--body",
        json.dumps(body),
    )


def ensure_agent_project_user(project_id: str, principal_id: str) -> dict:
    """Grant only the documented project-scoped Agent role, or return an existing grant."""
    project_pattern = (
        r"/subscriptions/[^/]+/resourceGroups/[^/]+/providers/"
        r"Microsoft\.CognitiveServices/accounts/[^/]+/projects/[^/]+"
    )
    if not re.fullmatch(project_pattern, project_id, re.IGNORECASE):
        raise ValueError("角色授權僅接受已核實的 Foundry 專案 ARM resource ID，不接受訂閱或資源群組 scope。")

    principal_id = str(uuid.UUID(principal_id))
    role_id = "53ca6127-db72-4b80-b1b0-d745d6d5456d"
    assignment_name = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{project_id}/{principal_id}/Foundry User"))

    create_args = (
        "role",
        "assignment",
        "create",
        "--name",
        assignment_name,
        "--assignee-object-id",
        principal_id,
        "--assignee-principal-type",
        "ServicePrincipal",
        "--role",
        role_id,
        "--scope",
        project_id,
    )
    command = shlex.join(("az", *create_args))

    try:
        assignments = az_json(
            "role",
            "assignment",
            "list",
            "--scope",
            project_id,
            "--include-inherited",
            "--query",
            f"[?principalId=='{principal_id}'].{{role:roleDefinitionId,scope:scope,condition:condition}}",
        )
    except RuntimeError as exc:
        raise RuntimeError(
            f"無法核對 Agent 的角色配置。Agent principal：{principal_id}；專案：{project_id}。"
            f"\n請具備目標專案授權權限的管理員核對，授權命令為：\n{command}"
        ) from exc

    matching = [item for item in assignments if item["role"].lower().endswith("/" + role_id)]
    if any(item.get("condition") for item in matching):
        raise PermissionError("Agent 現有 Foundry User 角色含授權條件；請管理員審核，未覆寫或擴大權限。")

    created = not matching
    if created:
        try:
            result = az_json(*create_args)
        except RuntimeError as exc:
            raise RuntimeError(
                f"尚未完成 Agent 的專案角色指派；執行者需有 roleAssignments/write 權限。"
                f"\nAgent principal：{principal_id}\n專案：{project_id}"
                f"\n請交給有權限的管理員執行，完成後重跑此步驟：\n{command}"
            ) from exc

        result_valid = (
            result.get("principalId", "").lower() == principal_id
            and result.get("scope", "").lower() == project_id.lower()
            and result.get("roleDefinitionId", "").lower().endswith("/" + role_id)
        )
        if not result_valid:
            raise RuntimeError("角色指派回應與預期 Agent、專案或角色不符；請管理員核對實際結果。")

    return {
        "principal_id": principal_id,
        "scope": project_id,
        "role": "Foundry User",
        "created": created,
        "admin_command": command,
    }


def prepare_a2a(
    project: AIProjectClient,
    endpoint: str,
    project_id: str,
    model: str,
    suffix: str,
) -> str:
    # 1. 建立獨立品牌審查 Agent 並開啟 incoming A2A
    reviewer_name = f"foundry-review-{suffix}"
    project.agents.create_version(
        agent_name=reviewer_name,
        definition=PromptAgentDefinition(
            model=model,
            instructions=(
                "你是獨立的品牌文案審查者。根據提交的規則逐項辨認文案問題，引用原文，提供說明和修訂建議。"
                "修訂不得新增未提供證據支持的評價、百分比、保證、調查或其他事實；"
                "只能使用輸入中已有且符合規則的資訊，資料不足時明確要求補充。"
            ),
        ),
    )

    project.agents.update_details(
        agent_name=reviewer_name,
        agent_endpoint=AgentEndpointConfig(
            protocol_configuration=ProtocolConfiguration(
                responses=ResponsesProtocolConfiguration(),
                a2a=A2AProtocolConfiguration(),
            )
        ),
        agent_card=AgentCard(
            version="1.0",
            description="審查品牌文案是否違反提供的品牌規則，引用原文並給修訂建議。",
            skills=[
                AgentCardSkill(
                    id="brand-review",
                    name="品牌文案審查",
                    description="依品牌規則審查文案並指出違規原文與修訂建議。",
                )
            ],
        ),
    )

    # 2. 建立 RemoteA2A 連線、Toolbox 與 RemoteTool 入口連線
    target = f"{endpoint}/agents/{reviewer_name}/endpoint/protocols/a2a"
    a2a_name = f"foundry-a2a-{suffix}"
    create_connection(project_id, a2a_name, "RemoteA2A", target)
    connection = project.connections.get(name=a2a_name)

    toolbox = project.toolboxes.create_version(
        name=f"foundry-a2a-toolbox-{suffix}",
        description="Foundry workshop brand review A2A",
        tools=[
            A2AToolboxTool(
                name="brand-review",
                a2a_version=A2AProtocolVersion.V1_0,
                project_connection_id=connection.id,
            )
        ],
    )

    toolbox_url = (
        f"{endpoint}/toolboxes/{toolbox.name}/versions/{toolbox.version}/mcp?api-version=v1"
    )
    toolbox_connection = f"foundry-toolbox-{suffix}"
    create_connection(project_id, toolbox_connection, "RemoteTool", toolbox_url)

    # 3. 建立掛載 Toolbox 的主 Harness Agent
    agent_prefix = os.environ.get("FOUNDRY_AGENT_05", "").strip() or "foundry-workshop-05"
    agent_name = f"{agent_prefix}-{suffix}"
    agent = project.agents.create_version(
        agent_name=agent_name,
        definition=PromptAgentDefinition(
            model=model,
            instructions=INSTRUCTIONS["05"],
            harness=MicrosoftCopilotHarness(),
            tools=[
                MCPTool(
                    server_label="brand_review_toolbox",
                    server_url=toolbox_url,
                    require_approval="never",
                    project_connection_id=toolbox_connection,
                )
            ],
        ),
    )

    print(f"已建立案例 05 Agent {agent.name}、審查 Agent {reviewer_name} 與 Toolbox {toolbox.name}。")
    return agent.name


def choose_model(project: AIProjectClient, requested: str | None) -> str:
    deployments = [
        item.name
        for item in project.deployments.list()
        if str((item.capabilities or {}).get("chat_completion", "")).lower() == "true"
    ]

    if requested:
        if requested not in deployments:
            raise ValueError(f"指定模型 {requested!r} 未出現在專案的 chat_completion 部署中：{deployments}")
        return requested

    if len(deployments) != 1:
        raise ValueError(
            "請在 .env 的 FOUNDRY_MODEL_DEPLOYMENT 指定可供 Harness 使用的模型部署；"
            f"可見 chat_completion 部署：{deployments}"
        )

    return deployments[0]


def prepare(
    project: AIProjectClient,
    model: str,
    cases: list[str],
    suffix: str,
    endpoint: str,
    project_id: str | None,
) -> dict[str, str]:
    result: dict[str, str] = {}

    # 1. 若含案例 04，預先檢查已部署的遠端 MCP 連線
    mcp_connection = None
    if "04" in cases:
        connection_name = os.environ.get("FOUNDRY_MCP_CONNECTION", "").strip()
        if not connection_name:
            raise ValueError("案例 04 需要設定 FOUNDRY_MCP_CONNECTION 為已準備的 RemoteTool project connection 名稱。")

        mcp_connection = project.connections.get(name=connection_name)
        is_https_remote = (
            getattr(mcp_connection, "type", None) == "RemoteTool"
            and urlsplit(getattr(mcp_connection, "target", "") or "").scheme == "https"
        )
        if not is_https_remote:
            raise ValueError("案例 04 的連線必須為指向 HTTPS MCP 服務的 RemoteTool。")

    # 2. 若含案例 02，發布獨立名稱的報告 Skill
    skill = None
    if "02" in cases:
        skill_prefix = os.environ.get("FOUNDRY_REPORT_SKILL_NAME", "").strip() or "foundry-evidence"
        skill_name = f"{skill_prefix}-{suffix}"
        content = (ROOT / "data/skills/evidence-review/SKILL.md").read_text(encoding="utf-8")
        content = content.replace("name: evidence-review\n", f"name: {skill_name}\n", 1)

        skill = project.beta.skills.create_from_files(
            name=skill_name,
            content=CreateSkillVersionFromFilesBody(
                files=[("SKILL.md", content.encode("utf-8"))]
            ),
        )
        result["FOUNDRY_REPORT_SKILL_NAME"] = skill.name
        result["FOUNDRY_REPORT_SKILL_VERSION"] = str(skill.version)
        print(f"已建立報告 Skill {skill.name}，版本 {skill.version}。")

    # 3. 逐案建立對應的 Harness Prompt Agent
    for case in cases:
        if case == "05":
            if not project_id:
                raise ValueError("案例 05 需要已核實的專案 resource ID。")
            result["FOUNDRY_AGENT_05"] = prepare_a2a(project, endpoint, project_id, model, suffix)
            continue

        name_prefix = os.environ.get(f"FOUNDRY_AGENT_{case}", "").strip() or f"foundry-workshop-{case}"
        name = f"{name_prefix}-{suffix}"

        if case == "06":
            tools = [WebSearchTool()]
        elif case == "04":
            tools = [
                MCPTool(
                    server_label="product_catalog",
                    server_url=mcp_connection.target,
                    require_approval="always",
                    allowed_tools=["lookup_product_spec"],
                    project_connection_id=mcp_connection.name,
                )
            ]
        else:
            tools = []

        skills = (
            [SkillReference(name=skill.name, version=str(skill.version))]
            if case == "02" and skill
            else []
        )

        definition = PromptAgentDefinition(
            model=model,
            instructions=INSTRUCTIONS[case],
            harness=MicrosoftCopilotHarness(),
            tools=tools,
            skills=skills,
        )
        agent = project.agents.create_version(agent_name=name, definition=definition)
        result[f"FOUNDRY_AGENT_{case}"] = agent.name
        print(f"已建立案例 {case} Agent {agent.name}，版本 {agent.version}。")

        if case in ("01", "04"):
            details = project.agents.get(agent_name=agent.name)
            identity = getattr(details, "instance_identity", None)
            principal = getattr(identity, "principal_id", None)
            client_id = getattr(identity, "client_id", None)

            if case == "01":
                print(
                    f"案例 01 的 Agent instance principal ID：{principal or '未取得'}；"
                    "請依 README 授予專案 Foundry User，否則檔案交換可能失敗。"
                )
            else:
                print(
                    f"案例 04 的 Agent instance client ID：{client_id or '未取得'}；"
                    "請依 MCP 服務驗證設定授權此身分後再執行。"
                )

    return result


def main() -> None:
    settings = load_env()
    parser = argparse.ArgumentParser(description="在 Foundry 專案建立工作坊 Harness Agent 與 A2A 設定。")
    parser.add_argument(
        "--cases",
        nargs="+",
        choices=tuple(INSTRUCTIONS),
        default=["01", "02", "03", "05", "06"],
    )
    args = parser.parse_args()

    endpoint = settings["FOUNDRY_PROJECT_ENDPOINT"]
    model_name = require_setting("FOUNDRY_MODEL_DEPLOYMENT")

    with DefaultAzureCredential() as credential, AIProjectClient(
        endpoint=endpoint,
        credential=credential,
        allow_preview=True,
    ) as project:
        model = choose_model(project, model_name)
        project_id = resolve_project_id(endpoint) if "05" in args.cases else None
        print(f"將在指定專案建立案例 {', '.join(args.cases)} 的 Agent，使用模型 {model}。")

        values = prepare(
            project,
            model,
            args.cases,
            uuid.uuid4().hex[:8],
            endpoint,
            project_id,
        )

    save_settings(values)
    print("\n已將下列非秘密設定寫入工作坊 .env：")
    for key, value in values.items():
        print(f'{key}="{value}"')

    print("案例 04 另需準備遠端 MCP 服務、連線、身分和權限；請依 README 完成。")


if __name__ == "__main__":
    main()
