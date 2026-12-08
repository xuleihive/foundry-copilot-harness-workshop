from contextlib import nullcontext
from copy import deepcopy
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import nbformat
import pytest

from experiments import completed_calls
from live_client import ApprovalRequest, TurnResult
from workshop_runtime import run_record
import workshop_config


NOTEBOOK = workshop_config.ROOT / "notebooks/fundamentals/03_mcp_approval.ipynb"
SERVER = "microsoft_learn"
TOOL = "microsoft_docs_search"
QUERY = "exact classroom query"
URL = "https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness"


def cells():
    return {cell.id: cell for cell in nbformat.read(NOTEBOOK, 4).cells}


def approval_request(*, name=f"{SERVER}___{TOOL}", arguments=None, request_id="approval-1"):
    return ApprovalRequest(
        id=request_id, name=name,
        arguments=json.dumps({"query": QUERY} if arguments is None else arguments),
    )


def turn(*, requests=(), calls=(), payload=None):
    text = json.dumps(payload) if payload is not None else None
    response = SimpleNamespace(id="response-1", status="completed", output=[
        *calls,
        *[SimpleNamespace(type="mcp_approval_request", id=request.id,
                          name=request.name, arguments=request.arguments) for request in requests],
    ], output_text=text)
    return TurnResult(
        response=response, status="completed",
        text=text,
        approval_requests=tuple(requests),
    )


def successful_call():
    return SimpleNamespace(
        type="mcp_call", status="completed", name=f"{SERVER}___{TOOL}",
        error=None, output="Actual Microsoft Learn result",
    )


def flow_namespace():
    notebook_cell = cells()["public-mcp-flow-functions"]
    namespace = {
        "json": json, "urlsplit": urlsplit, "parse_json": json.loads,
        "completed_calls": completed_calls, "run_record": run_record,
        "show_record": lambda record: None, "display": lambda *args: None,
        "mcp_agent": "independent-agent", "LESSON": "test lesson", "RUNS": [],
        "SERVER_LABEL": SERVER, "TOOL_NAME": TOOL, "SEARCH_QUERY": QUERY,
        "EXPECTED_ARGUMENTS": {"query": QUERY},
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(openai=object())),
    }
    exec(compile(notebook_cell.source, notebook_cell.id, "exec"), namespace)
    return namespace


def pending_run(expected_decision=True):
    return {
        "label": "test", "conversation": "original-conversation", "request": approval_request(),
        "responses": [], "state": "pending", "payload": None, "expected_decision": expected_decision,
    }


@pytest.mark.parametrize("agent_prefix", ["", "preset-learn", None], ids=["blank", "custom", "example"])
def test_public_mcp_agent_is_created_and_reused_without_case_agent_or_private_connection(
    tmp_path, monkeypatch, agent_prefix,
):
    from azure.ai import projects
    from azure.core.exceptions import HttpResponseError, ResourceNotFoundError
    import azure.identity
    import prepare_agents

    env_file = tmp_path / ".env"
    contents = (workshop_config.ROOT / ".env.example").read_text()
    contents += "\nFOUNDRY_PROJECT_ENDPOINT=https://configured.test/api/projects/p\n"
    if agent_prefix is not None:
        contents += f"FOUNDRY_MCP_LEARN_AGENT_NAME={agent_prefix}\n"
    env_file.write_text(contents)
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    initial_settings = workshop_config.load_env()
    agent_prefix = initial_settings["FOUNDRY_MCP_LEARN_AGENT_NAME"]
    monkeypatch.chdir(NOTEBOOK.parent)
    monkeypatch.setattr(prepare_agents, "az_json", lambda *args: pytest.fail("No ARM role or connection setup"))
    agents, created = {}, []

    def create_agent(*, agent_name, definition):
        created.append(agent_name)
        agents[agent_name] = SimpleNamespace(
            name=agent_name, versions=SimpleNamespace(latest=SimpleNamespace(definition=definition, version="1")),
        )
        return SimpleNamespace(name=agent_name, version="1")

    def get_agent(*, agent_name):
        if agent_name not in agents:
            raise ResourceNotFoundError("Agent does not exist")
        return agents[agent_name]

    class Project:
        def __init__(self, *, endpoint, **kwargs):
            assert endpoint == "https://configured.test/api/projects/p"
            self.deployments = SimpleNamespace(list=lambda: [
                SimpleNamespace(name="available-model", capabilities={"chat_completion": "true"}),
            ])
            self.agents = SimpleNamespace(create_version=create_agent, get=get_agent)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class Credential:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(projects, "AIProjectClient", Project)
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", Credential)
    notebook = cells()
    namespace = {}
    exec(compile(notebook["mcp-independent-setup"].source, "setup", "exec"), namespace)
    source = notebook["create-public-mcp-agent"].source
    exec(compile(source, "create", "exec"), namespace)
    assert len(created) == 1
    if agent_prefix:
        assert created[0].startswith(f"{agent_prefix}-")
    definition = agents[created[0]].versions.latest.definition
    assert definition.harness.type == "microsoft_copilot_preview"
    tool = definition.tools[0]
    assert tool.server_url == "https://learn.microsoft.com/api/mcp"
    assert tool.allowed_tools == [TOOL] and tool.require_approval == "always"
    assert not tool.project_connection_id and not tool.authorization and not tool.headers
    saved = workshop_config.load_env()
    assert saved["FOUNDRY_MCP_LEARN_AGENT_NAME"] == created[0]
    assert saved["FOUNDRY_AGENT_04"] == initial_settings["FOUNDRY_AGENT_04"]
    assert saved["FOUNDRY_MCP_CONNECTION"] == initial_settings["FOUNDRY_MCP_CONNECTION"]
    exec(compile(source, "reuse", "exec"), namespace)
    assert len(created) == 1
    tool.require_approval = "never"
    with pytest.raises(ValueError, match="審批"):
        exec(compile(source, "invalid-config", "exec"), namespace)

    def denied_get(**kwargs):
        raise HttpResponseError("Access denied")

    monkeypatch.setattr(Project, "__enter__", lambda self: SimpleNamespace(
        deployments=self.deployments,
        agents=SimpleNamespace(get=denied_get, create_version=create_agent),
    ))
    with pytest.raises(HttpResponseError, match="Access denied"):
        exec(compile(source, "denied", "exec"), namespace)
    assert len(created) == 1


@pytest.mark.parametrize("requests", [
    (),
    (approval_request(name="other_tool"),),
    (approval_request(arguments={"query": "different query"}),),
    (approval_request(arguments={"query": QUERY, "unexpected": True}),),
    (approval_request(), approval_request(request_id="approval-2")),
])
def test_only_the_expected_tool_and_complete_arguments_are_eligible_for_human_decision(requests):
    namespace = flow_namespace()
    with pytest.raises(ValueError):
        namespace["checked_approval"](turn(requests=requests))


def test_requesting_two_tests_never_submits_a_decision_and_continuation_keeps_original_conversation():
    namespace = flow_namespace()
    conversations = iter(["approve-conversation", "deny-conversation"])
    submitted = []
    namespace["new_conversation"] = lambda client: SimpleNamespace(id=next(conversations))
    namespace["submit_turn"] = lambda client, conversation, prompt: turn(
        requests=[approval_request(request_id=f"{conversation}-approval")],
    )

    def decide(client, conversation, request_id, *, approve):
        submitted.append((conversation, request_id, approve))
        return turn(
            calls=[successful_call()] if approve else [],
            payload={"tool_called": True, "answer": "From actual tool output", "source_urls": [URL]}
            if approve else {"tool_called": False, "answer": None, "source_urls": []},
        )

    namespace["continue_mcp_approval"] = decide
    approved = namespace["request_search"]("approve", True)
    denied = namespace["request_search"]("deny", False)
    assert submitted == []
    namespace["decide_search"](approved, True)
    namespace["decide_search"](denied, False)
    assert submitted == [
        ("approve-conversation", "approve-conversation-approval", True),
        ("deny-conversation", "deny-conversation-approval", False),
    ]
    assert approved["state"] == "approved_verified" and denied["state"] == "denied_verified"
    with pytest.raises(RuntimeError, match="重送"):
        namespace["decide_search"](approved, True)
    assert len(submitted) == 2


def test_new_followup_request_requires_another_explicit_human_decision():
    namespace = flow_namespace()
    submitted = []

    def decide(*args, **kwargs):
        submitted.append(kwargs["approve"])
        return turn(requests=[approval_request(request_id="new-approval")])

    namespace["continue_mcp_approval"] = decide
    run = pending_run()
    assert namespace["decide_search"](run, True) is None
    assert run["state"] == "pending" and run["request"].id == "new-approval"
    assert submitted == [True]


def test_uncertain_submission_cannot_be_resent():
    namespace = flow_namespace()
    calls = []

    def fail(*args, **kwargs):
        calls.append(True)
        raise TimeoutError("service timeout")

    namespace["continue_mcp_approval"] = fail
    run = pending_run()
    with pytest.raises(TimeoutError):
        namespace["decide_search"](run, True)
    assert run["state"] == "submission_uncertain" and run["request"] is None
    with pytest.raises(RuntimeError, match="重送"):
        namespace["decide_search"](run, True)
    assert len(calls) == 1


@pytest.mark.parametrize("problem", ["no-call", "tool-error", "wrong-source"])
def test_approval_is_not_success_without_real_tool_result_and_expected_source(problem):
    namespace = flow_namespace()
    call = successful_call()
    if problem == "tool-error":
        call.error = "upstream failure"
    namespace["continue_mcp_approval"] = lambda *args, **kwargs: turn(
        calls=[] if problem == "no-call" else [call],
        payload={"tool_called": True, "answer": "answer",
                 "source_urls": ["https://example.test/"] if problem == "wrong-source" else [URL]},
    )
    run = pending_run()
    with pytest.raises(ValueError):
        namespace["decide_search"](run, True)
    assert run["state"] != "approved_verified"


@pytest.mark.parametrize("executed", [False, True])
def test_denial_does_not_accept_executed_calls_or_unverified_answer(executed):
    namespace = flow_namespace()
    namespace["continue_mcp_approval"] = lambda *args, **kwargs: turn(
        calls=[successful_call()] if executed else [],
        payload={"tool_called": False, "answer": None if executed else "invented answer", "source_urls": []},
    )
    run = pending_run(False)
    with pytest.raises(ValueError, match="拒絕驗收"):
        namespace["decide_search"](run, False)
    assert run["state"] != "denied_verified"


@pytest.mark.parametrize("notice", ["", "Tool approval was denied by the user."])
def test_denial_accepts_the_returned_json_after_the_known_notice(notice):
    namespace = flow_namespace()
    payload = {"tool_called": False, "answer": None, "source_urls": []}
    response = turn(payload=payload).response
    response.output_text = notice + json.dumps(payload)
    namespace["continue_mcp_approval"] = lambda *args, **kwargs: TurnResult(
        response=response, status="completed", text=response.output_text, approval_requests=(),
    )
    run = pending_run(False)

    assert namespace["decide_search"](run, False) == payload
    assert run["state"] == "denied_verified"


@pytest.mark.parametrize("notice", ["", "Tool approval was denied by the user."])
def test_existing_denial_response_can_be_rechecked_without_submitting_a_decision(notice):
    namespace = flow_namespace()
    payload = {"tool_called": False, "answer": None, "source_urls": []}
    response = turn(payload=payload).response
    response.output_text = notice + json.dumps(payload)
    run = pending_run(False)
    run.update(state="validation_failed", request=None, responses=[response])
    namespace["connect"] = lambda **kwargs: pytest.fail("No new Azure connection")
    namespace["continue_mcp_approval"] = lambda *args, **kwargs: pytest.fail("No repeated decision")

    exec(cells()["public-mcp-deny-recheck"].source, {**namespace, "deny_run": run})

    assert run["state"] == "denied_verified" and run["payload"] == payload
    assert run["responses"] == [response] and run["request"] is None


@pytest.mark.parametrize("problem", [
    "executed-tool", "pending-approval", "incomplete-response", "unverified-answer",
    "non-boolean", "extra-text", "missing-json", "uncertain-submission",
])
def test_denial_notice_does_not_bypass_result_checks(problem):
    namespace = flow_namespace()
    payload = {"tool_called": False, "answer": None, "source_urls": []}
    if problem == "unverified-answer":
        payload["answer"] = "Unverified product details"
    if problem == "non-boolean":
        payload["tool_called"] = 0
    response = turn(
        payload=payload,
        calls=[successful_call()] if problem == "executed-tool" else [],
        requests=[approval_request()] if problem == "pending-approval" else [],
    ).response
    response.output_text = "Tool approval was denied by the user." + json.dumps(payload)
    if problem == "incomplete-response":
        response.status = "incomplete"
    if problem == "extra-text":
        response.output_text += "Additional unverified answer"
    if problem == "missing-json":
        response.output_text = "Tool approval was denied by the user."
    run = pending_run(False)
    run.update(state="validation_failed", request=None, responses=[response])
    if problem == "uncertain-submission":
        run["state"] = "submission_uncertain"

    with pytest.raises(ValueError):
        namespace["verify_denied_search"](run)

    assert run["state"] != "denied_verified"


def test_approved_search_displays_compact_tool_result_and_preserves_returned_payload(monkeypatch):
    namespace = flow_namespace()
    call = successful_call()
    call.output = "Microsoft Foundry 官方文件。" * 500
    payload = {"tool_called": True, "answer": "依據本次工具結果的回答", "source_urls": [URL]}
    namespace["continue_mcp_approval"] = lambda *args, **kwargs: turn(calls=[call], payload=payload)
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)
    run = pending_run()

    assert namespace["decide_search"](run, True) == payload

    assert run["state"] == "approved_verified"
    assert len(shown) == 1
    summary, details = shown[0].data.split("<details>", 1)
    assert call.name in summary and "已完成" in summary
    assert "Microsoft Foundry 官方文件。" in summary
    assert call.output not in summary and call.output in details
    assert "<details open" not in shown[0].data


@pytest.mark.parametrize("approve", [True, False])
@pytest.mark.parametrize("valid_json", [True, False])
def test_final_agent_text_is_displayed_before_result_validation(approve, valid_json, capsys):
    namespace = flow_namespace()
    payload = (
        {"tool_called": True, "answer": "Agent 根據工具結果回覆的原文", "source_urls": [URL]}
        if approve else {"tool_called": False, "answer": None, "source_urls": []}
    )
    text = json.dumps(payload, ensure_ascii=False) if valid_json else "Agent 的非 JSON 最終回應"
    if not approve and valid_json:
        text = "Tool approval was denied by the user." + text
    response = turn(payload=payload, calls=[successful_call()] if approve else []).response
    response.output_text = text
    namespace["continue_mcp_approval"] = lambda *args, **kwargs: TurnResult(
        response=response, status="completed", text=text, approval_requests=(),
    )
    run = pending_run(approve)

    if valid_json:
        namespace["decide_search"](run, approve)
    else:
        with pytest.raises(ValueError):
            namespace["decide_search"](run, approve)

    output = capsys.readouterr().out
    assert "Agent 最終回應（原文）：" in output and text in output
    assert response.output_text == text


def test_saved_final_responses_can_be_displayed_without_another_request(capsys):
    approved = pending_run()
    denied = pending_run(False)
    approved_text = '{"tool_called":true,"answer":"既有回答","source_urls":[]}'
    denied_text = 'Tool approval was denied by the user.{"tool_called":false,"answer":null,"source_urls":[]}'
    for run, state, text in (
        (approved, "approved_verified", approved_text),
        (denied, "denied_verified", denied_text),
    ):
        response = turn().response
        response.output_text = text
        run.update(state=state, request=None, responses=[response])
    before = deepcopy((approved, denied))

    def unexpected_request(*args, **kwargs):
        pytest.fail("The final-response viewer must not submit another request")

    namespace = {
        "approve_run": approved, "deny_run": denied, "connect": unexpected_request,
        "continue_mcp_approval": unexpected_request, "submit_turn": unexpected_request,
        "new_conversation": unexpected_request,
    }
    exec(cells()["public-mcp-final-responses"].source, namespace)

    output = capsys.readouterr().out
    assert approved_text in output and denied_text in output
    assert "Notebook 驗收狀態： approved_verified" in output
    assert "Notebook 驗收狀態： denied_verified" in output
    assert (approved, denied) == before


@pytest.mark.parametrize("state", ["pending", "submission_uncertain"])
def test_final_response_viewer_does_not_label_pending_turns_as_final(state, capsys):
    run = pending_run()
    response = turn().response
    response.output_text = "待審回合文字"
    run.update(state=state, responses=[response])

    exec(cells()["public-mcp-final-responses"].source, {"approve_run": run, "deny_run": run})

    output = capsys.readouterr().out
    assert "尚未收到完成的 Agent 回應" in output
    assert "待審回合文字" not in output and "Agent 最終回應（原文）：" not in output
    assert run["state"] == state
