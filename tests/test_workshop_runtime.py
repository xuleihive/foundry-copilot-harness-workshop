from types import SimpleNamespace
import json

import pytest
import workshop_config
from notebook_display import show_tool_evidence

from workshop_runtime import (
    a2a_review_evidence, agent_name_for, check_case_configuration, mcp_request_matches,
    live_start, parse_json, preflight, run_record, show_record,
)


def project_for(tools=(), skills=()):
    definition = SimpleNamespace(
        kind="prompt", harness=SimpleNamespace(type="microsoft_copilot_preview"),
        model="model-deployment", tools=list(tools), skills=list(skills),
    )
    latest = SimpleNamespace(status="active", version="7", definition=definition)
    return SimpleNamespace(
        agents=SimpleNamespace(get=lambda **kwargs: SimpleNamespace(
            versions=SimpleNamespace(latest=latest))),
    )


def test_missing_configuration_stops_before_connect(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    for name in workshop_config.SETTING_NAMES:
        monkeypatch.setenv(name, "")
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://example.test/api/projects/p\n")
    with pytest.raises(ValueError, match="FOUNDRY_AGENT_01"):
        preflight("01")
    env_file.write_text("FOUNDRY_AGENT_01=agent\n")
    with pytest.raises(ValueError, match="FOUNDRY_PROJECT_ENDPOINT"):
        agent_name_for("01")


def test_fundamental_lessons_use_corresponding_agent_names(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    for name in workshop_config.SETTING_NAMES:
        monkeypatch.setenv(name, "")
    env_file.write_text(
        "FOUNDRY_PROJECT_ENDPOINT=https://example.test/api/projects/p\n"
        "FOUNDRY_AGENT_01=tools-agent\nFOUNDRY_AGENT_02=skill-agent\n"
    )
    assert agent_name_for("tools") == "tools-agent"
    assert agent_name_for("skill") == "skill-agent"


def test_record_only_contains_observed_identifiers():
    response = SimpleNamespace(id="r1", metadata={"agent_version": "v2"}, trace_id="t1")
    record = run_record("01", "live", agent_name="agent", conversation_id="c1", response=response)
    assert record["Agent 版本"] == "v2"
    assert record["trace ID"] == "t1"
    assert "correlation ID" not in record
    response = SimpleNamespace(id="r2", output=[
        SimpleNamespace(agent_reference=SimpleNamespace(name="agent", version="3")),
        SimpleNamespace(agent_reference={"name": "agent", "version": "3"}),
    ])
    assert run_record("05", "live", agent_name="agent", response=response)["Agent 版本"] == "3"
    with pytest.raises(ValueError, match="真實"):
        run_record("02", "unsupported")


def test_record_distinguishes_course_step_and_pending_approval():
    response = SimpleNamespace(
        id="response-1", status="completed",
        output=[SimpleNamespace(type="mcp_approval_request")],
    )
    record = run_record("實驗 2｜批准測試", "live", lesson="基礎 03｜MCP",
                        agent_name="catalog-agent", conversation_id="conversation-1", response=response)
    assert record["課程"] == "基礎 03｜MCP"
    assert record["步驟"] == "實驗 2｜批准測試"
    assert record["回應狀態"] == "等待人工審批"
    assert "案例" not in record and "模式" not in record
    assert record["response ID"] == "response-1"


def test_record_display_collapses_identifiers_and_escapes_values(monkeypatch):
    rendered = []
    monkeypatch.setattr("IPython.display.display", rendered.append)
    record = run_record("實驗 1｜Shell 計算", "live", lesson="基礎 02｜Harness Tools",
                        agent_name="<agent&name>", conversation_id="conversation-1",
                        response=SimpleNamespace(id="response-1", status="completed"),
                        preflight_version="3")
    show_record(record)
    assert len(rendered) == 1
    markup = rendered[0].data
    summary, details = markup.split("<details>", 1)
    assert "基礎 02｜Harness Tools" in summary and "實驗 1｜Shell 計算" in summary
    assert "&lt;agent&amp;name&gt;" in summary and "<agent&name>" not in markup
    assert "response-1" not in summary and "conversation-1" not in summary
    assert "response-1" in details and "conversation-1" in details
    assert "呼叫前查得 Agent 版本" in details
    assert "<details open" not in markup
    assert "模式" not in markup and "案例" not in markup


def test_tool_evidence_decodes_nested_mcp_text_and_preserves_original_data(monkeypatch):
    from copy import deepcopy

    text = "Foundry 工具箱的說明。\n官方來源：https://learn.microsoft.com/azure/foundry/"
    payload = [{"resource": {"mimeType": "text/plain", "text": text}}]
    evidence = [{"tool": "workshop_toolbox___search", "status": "completed",
                 "output": json.dumps(json.dumps(payload))}]
    before = deepcopy(evidence)
    rendered = []
    monkeypatch.setattr("IPython.display.display", rendered.append)
    show_tool_evidence(evidence)
    assert len(rendered) == 1
    summary, details = rendered[0].data.split("<details>", 1)
    assert "workshop_toolbox___search" in summary and "已完成" in summary
    assert "Foundry 工具箱的說明。" in summary and "\\u" not in summary
    assert text in details
    assert "<details open" not in rendered[0].data
    assert "原始工具資料（排錯用）" in details
    assert evidence == before


@pytest.mark.parametrize("output, expected", [
    ("原本就是中文的文字", "原本就是中文的文字"),
    ('[{"type":"text","text":"第一段"},{"resource":{"text":"第二段"}}]', "第一段\n\n第二段"),
    ({"content": [{"text": "第三段"}]}, "第三段"),
    ({"unknown_result": "保留未識別的結構"}, "保留未識別的結構"),
    ("{不完整的 JSON", "{不完整的 JSON"),
])
def test_tool_evidence_keeps_text_and_unrecognized_results_readable(output, expected, monkeypatch):
    from html import unescape

    rendered = []
    monkeypatch.setattr("IPython.display.display", rendered.append)
    show_tool_evidence([{"tool": "tool", "status": "completed", "output": output}])
    assert expected in unescape(rendered[0].data)


def test_tool_evidence_collapses_full_result_and_escapes_untrusted_content(monkeypatch):
    text = "<script>alert(1)</script>" + "原始內容" * 150
    rendered = []
    monkeypatch.setattr("IPython.display.display", rendered.append)
    show_tool_evidence([{"tool": "<unsafe-tool>", "status": "failed", "output": text}])
    summary, details = rendered[0].data.split("<details>", 1)
    assert "失敗" in summary and "完整內容請展開" in summary
    assert "&lt;unsafe-tool&gt;" in summary and "<unsafe-tool>" not in summary
    assert "<script>" not in rendered[0].data and "&lt;script&gt;" in details
    assert "原始內容" * 150 not in summary and "原始內容" * 150 in details


def test_preflight_names_the_selected_agent_without_exposing_internal_case_key(monkeypatch, capsys):
    from contextlib import nullcontext
    import live_client
    import workshop_runtime

    project = project_for()
    monkeypatch.setattr(workshop_runtime, "agent_name_for", lambda case: "selected-agent")
    monkeypatch.setattr(workshop_runtime, "version", lambda package: "2.11.0")
    monkeypatch.setattr(workshop_runtime, "find_spec", lambda module: object())
    monkeypatch.setattr(live_client, "connect", lambda **kwargs: nullcontext(SimpleNamespace(project=project)))
    preflight("tools", lesson="基礎 02｜Harness Tools")
    output = capsys.readouterr().out
    assert "設定預檢｜基礎 02｜Harness Tools" in output
    assert "Agent：selected-agent" in output and "設定版本：7" in output
    assert "尚未呼叫模型或執行工具" in output
    assert "案例 tools" not in output


def test_live_start_does_not_duplicate_the_callers_display(monkeypatch):
    import live_client
    import workshop_runtime

    calls = []
    client = SimpleNamespace(project=object(), openai=object())
    turn = SimpleNamespace(response=SimpleNamespace(id="response-1"))
    monkeypatch.setattr(workshop_runtime, "agent_name_for", lambda case: "agent")
    monkeypatch.setattr(workshop_runtime, "check_case_configuration", lambda *args: "3")
    monkeypatch.setattr(workshop_runtime, "show_record", lambda *args: pytest.fail("duplicate record"))
    monkeypatch.setattr(live_client, "connect", lambda **kwargs: client)
    monkeypatch.setattr(live_client, "new_conversation", lambda *args: SimpleNamespace(id="conversation-1"))

    def submit(openai, conversation, prompt, *, file_ids):
        calls.append((conversation, prompt, file_ids))
        return turn

    monkeypatch.setattr(live_client, "submit_turn", submit)
    assert live_start("tools", "calculate") == (client, "conversation-1", turn)
    assert calls == [("conversation-1", "calculate", [])]


def test_rejects_non_object_and_invalid_json():
    assert parse_json('{"ok": true}') == {"ok": True}
    assert parse_json('```json\n{"ok": true}\n```') == {"ok": True}
    for text in ("[]", "not json", ""):
        with pytest.raises(ValueError):
            parse_json(text)
    with pytest.raises(ValueError):
        parse_json('```json\n{"ok": true}\n```\n備註')
    assert parse_json('```json\n{"ok": true}\n```\n備註', allow_fenced_note=True) == {"ok": True}
    with pytest.raises(ValueError):
        parse_json('```json\n{"ok": true}\n```\n```json\n{"other": true}\n```',
                   allow_fenced_note=True)


def test_agent_must_enable_harness_and_csv_tools():
    project = project_for()
    definition = project.agents.get().versions.latest.definition
    definition.harness = None
    with pytest.raises(ValueError, match="Harness"):
        check_case_configuration(project, "01", "agent")
    definition.harness = SimpleNamespace(type="microsoft_copilot_preview")
    definition.tools = [SimpleNamespace(
        type="microsoft_copilot_toolset_preview", default_config=SimpleNamespace(enabled=False),
        configs=[SimpleNamespace(name="filesystem_read", enabled=True)],
    )]
    with pytest.raises(ValueError, match="filesystem_write"):
        check_case_configuration(project, "01", "agent")
    definition.tools[0].configs.append(SimpleNamespace(name="shell", enabled=True))
    assert check_case_configuration(project, "tools", "agent") == "7"
    definition.tools[0].configs[-1].enabled = False
    with pytest.raises(ValueError, match="shell"):
        check_case_configuration(project, "tools", "agent")


def test_live_mcp_fails_closed_before_request():
    tool = SimpleNamespace(type="mcp", allowed_tools=["lookup_product_spec"],
                           require_approval="always", project_connection_id="conn")
    project = project_for([tool])
    assert check_case_configuration(project, "04", "agent") == "7"
    tool.allowed_tools = SimpleNamespace(tool_names=["lookup_product_spec"])
    assert check_case_configuration(project, "04", "agent") == "7"
    tool.allowed_tools = ["lookup_product_spec"]
    for field, invalid in (("require_approval", "never"), ("allowed_tools", []),
                           ("project_connection_id", None)):
        original = getattr(tool, field)
        setattr(tool, field, invalid)
        with pytest.raises(ValueError, match="未送出請求"):
            check_case_configuration(project, "04", "agent")
        setattr(tool, field, original)


def test_mcp_approval_matches_configured_label_and_exact_arguments():
    project = project_for([SimpleNamespace(type="mcp", server_label="product_catalog")])
    request = SimpleNamespace(name="product_catalog___lookup_product_spec",
                              arguments='{"sku":"DEMO-LAPTOP-001"}')
    assert mcp_request_matches(project, "agent", request, "DEMO-LAPTOP-001")
    request.name = "other___lookup_product_spec"
    assert not mcp_request_matches(project, "agent", request, "DEMO-LAPTOP-001")
    request.name = "lookup_product_spec"
    request.arguments = '{"sku":"DEMO-LAPTOP-001","extra":true}'
    assert not mcp_request_matches(project, "agent", request, "DEMO-LAPTOP-001")


def test_report_skill_version_must_match(monkeypatch):
    skill = SimpleNamespace(name="evidence-review", version="2")
    project = project_for(skills=[skill])
    monkeypatch.setenv("FOUNDRY_REPORT_SKILL_NAME", "evidence-review")
    monkeypatch.setenv("FOUNDRY_REPORT_SKILL_VERSION", "2")
    assert check_case_configuration(project, "02", "agent") == "7"
    assert check_case_configuration(project, "skill", "agent") == "7"
    monkeypatch.setenv("FOUNDRY_REPORT_SKILL_VERSION", "1")
    with pytest.raises(ValueError, match="Skill"):
        check_case_configuration(project, "02", "agent")


def test_a2a_toolbox_requires_connected_protocol_1(monkeypatch):
    from azure.ai.projects.models import A2AProtocolVersion
    endpoint = "https://example.test/api/projects/p"
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", endpoint)
    attached = SimpleNamespace(type="mcp", server_url=endpoint + "/toolboxes/brand/versions/2/mcp")
    a2a = SimpleNamespace(type="a2a", a2a_version=A2AProtocolVersion.V1_0,
                          base_url=None, project_connection_id="conn")
    project = project_for([attached])
    project.toolboxes = SimpleNamespace(get_version=lambda **kwargs: SimpleNamespace(tools=[a2a]))
    connection = SimpleNamespace(type="RemoteA2A", target="https://target.test")
    project.connections = SimpleNamespace(get=lambda **kwargs: connection)
    assert check_case_configuration(project, "05", "agent") == "7"
    a2a.base_url = "https://target.test"
    with pytest.raises(ValueError, match="base_url"):
        check_case_configuration(project, "05", "agent")
    a2a.base_url = None
    connection.target = "http://target.test"
    with pytest.raises(ValueError, match="HTTPS"):
        check_case_configuration(project, "05", "agent")
    connection.target = "https://target.test"
    a2a.project_connection_id = None
    with pytest.raises(ValueError, match="A2A 1.0"):
        check_case_configuration(project, "05", "agent")


def test_a2a_evidence_requires_completed_configured_tool_and_target(monkeypatch):
    endpoint = "https://example.test/api/projects/p"
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", endpoint)
    mcp = SimpleNamespace(type="mcp", server_label="review",
                          server_url=endpoint + "/toolboxes/brand/versions/1/mcp")
    a2a = SimpleNamespace(type="a2a", a2a_version="1.0", project_connection_id="/connections/brand")
    project = project_for([mcp])
    project.toolboxes = SimpleNamespace(get_version=lambda **kwargs: SimpleNamespace(tools=[a2a]))
    target = {"status": {"state": "TASK_STATE_COMPLETED"}, "artifacts": [
        {"parts": [{"text": '```json\n{"issues":[]}\n```'}]},
    ]}
    call = SimpleNamespace(type="mcp_call", name="review___brand___SendMessage",
                           status="completed", output=json.dumps([{"text": json.dumps(target)}]))
    response = SimpleNamespace(output=[call])
    assert a2a_review_evidence(project, "agent", response)["target_review"] == {"issues": []}
    call.status = "failed"
    with pytest.raises(ValueError, match="沒有可核對"):
        a2a_review_evidence(project, "agent", response)
    call.status = "completed"
    call.name = "other___brand___SendMessage"
    with pytest.raises(ValueError, match="沒有可核對"):
        a2a_review_evidence(project, "agent", response)


def test_web_search_requires_live_access():
    tool = SimpleNamespace(type="web_search", external_web_access=False)
    project = project_for([tool])
    with pytest.raises(ValueError, match="Web Search"):
        check_case_configuration(project, "06", "agent")
    tool.external_web_access = True
    assert check_case_configuration(project, "06", "agent") == "7"
