import ast
import json
from copy import deepcopy
from pathlib import Path

import nbformat
import pytest

import cases
import workshop_config


ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = sorted((ROOT / "notebooks").rglob("*.ipynb"))


@pytest.mark.parametrize("path", [path for path in NOTEBOOKS if path.name[2:4] == "b_"],
                         ids=lambda path: path.stem)
def test_b_lessons_have_matching_a_without_unsuffixed_duplicate(path):
    number = path.name[:2]
    assert len(list(path.parent.glob(f"{number}a_*.ipynb"))) == 1
    assert not list(path.parent.glob(f"{number}_*.ipynb"))


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda path: path.stem)
def test_notebooks_are_executable_experiment_manuals(path):
    notebook = nbformat.read(path, 4)
    nbformat.validate(notebook)
    experiments = {
        cell.metadata["workshop_experiment"]
        for cell in notebook.cells if cell.cell_type == "markdown"
        and "workshop_experiment" in cell.metadata
    }
    actions = {
        cell.metadata["workshop_experiment"]
        for cell in notebook.cells if cell.cell_type == "code"
        and "workshop_experiment" in cell.metadata
    }
    assert experiments, "Each lesson needs a substantive runnable experiment, not a cell-count quota"
    assert experiments.issubset(actions), "Every experiment needs runnable cells"
    assert "https://learn.microsoft.com/" in notebook.cells[0].source
    assert not any("workshop_expansion" in cell.metadata for cell in notebook.cells)
    setup = next(cell for cell in notebook.cells if cell.cell_type == "code")
    assert setup.source.count("settings = load_env()") == 1 and "ENV_FILE" in setup.source
    if notebook.metadata.get("workshop_rehearsal", {}).get("executed"):
        assert all(cell.execution_count is not None for cell in notebook.cells if cell.cell_type == "code")
    for cell in notebook.cells:
        if cell.cell_type != "code":
            continue
        compile(cell.source, str(path), "exec")
        tree = ast.parse(cell.source)
        assert not any(
            isinstance(node, ast.keyword) and node.arg == "previous_response_id"
            for node in ast.walk(tree)
        )
        assert not any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                       and node.func.id == "input" for node in ast.walk(tree))
        assert "onboarding" not in cell.source
        assert "offline_replay" not in cell.source and "mode_from_environment" not in cell.source
        assert not cell.outputs or cell.execution_count is not None


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda path: path.stem)
def test_initialization_reads_env_without_connecting_to_azure(path, tmp_path, monkeypatch):
    import cloud_artifacts
    import live_client
    import workshop_runtime

    env_file = tmp_path / ".env"
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://configured.test/api/projects/p\n")
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    for name in workshop_config.SETTING_NAMES:
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://inherited.test/api/projects/wrong")
    monkeypatch.setattr(live_client, "connect", lambda **kwargs: pytest.fail("unexpected Azure connection"))
    monkeypatch.setattr(workshop_runtime, "preflight", lambda *args: pytest.fail("unexpected Azure preflight"))
    monkeypatch.setattr(cloud_artifacts, "prepare_cloud_agent", lambda: pytest.fail("unexpected Azure provisioning"))
    monkeypatch.chdir(path.parent)
    notebook = nbformat.read(path, 4)
    setup = next(cell for cell in notebook.cells if cell.cell_type == "code")
    namespace = {}
    exec(compile(setup.source, str(path), "exec"), namespace)
    assert namespace["ENV_FILE"] == env_file
    assert namespace["settings"]["FOUNDRY_PROJECT_ENDPOINT"] == "https://configured.test/api/projects/p"


@pytest.mark.parametrize("path", [
    ROOT / "notebooks/fundamentals/03_mcp_approval.ipynb",
    ROOT / "notebooks/use_cases/04_mcp_product_lookup.ipynb",
    ROOT / "notebooks/use_cases/03a_marketing_video.ipynb",
])
def test_human_decisions_default_to_no_operation(path, capsys):
    notebook = nbformat.read(path, 4)
    cells = [cell for cell in notebook.cells if cell.cell_type == "code"
             and cell.metadata.get("workshop_role") == "human"]
    assert cells
    for cell in cells:
        exec(compile(cell.source, str(path), "exec"), {})
    assert "等待" in capsys.readouterr().out


def test_research_default_review_never_marks_unchecked_facts_verified():
    path = ROOT / "notebooks/use_cases/06_web_research.ipynb"
    notebook = nbformat.read(path, 4)
    cell = next(cell for cell in notebook.cells if cell.cell_type == "code"
                and cell.metadata.get("workshop_role") == "human")
    research = {
        "description": "test",
        "records": [
            {"product": product, "field": "memory", "value": "16 GB",
             "source_url": "https://example.com/specs", "accessed_date": "2026-01-15"}
            for product in ("A", "B")
        ],
    }
    before = deepcopy(research)
    namespace = {
        "deepcopy": deepcopy, "cases": cases, "research": research,
        "expected_pairs": {("A", "memory"), ("B", "memory")},
        "display": lambda *args: None, "Markdown": str, "render_table": lambda records: str(records),
    }
    exec(compile(cell.source, str(path), "exec"), namespace)
    assert all(row["value"] is None for row in namespace["reviewed"]["records"])
    assert research == before


@pytest.mark.parametrize("initial_default", ["1", "3"])
def test_skill_default_promotion_reads_back_without_publishing_new_version(initial_default):
    from contextlib import nullcontext
    from types import SimpleNamespace

    notebook = nbformat.read(ROOT / "notebooks/fundamentals/04a_skill.ipynb", 4)
    cell = next(cell for cell in notebook.cells if cell.id == "skill-promote-default")
    state = {"default": initial_default}
    updates = []
    reads = []

    def get_skill(*, name):
        reads.append(name)
        return SimpleNamespace(default_version=state["default"], latest_version="3")

    def update_skill(*, name, default_version):
        updates.append((name, default_version))
        state["default"] = default_version

    skills = SimpleNamespace(
        get=get_skill, update=update_skill,
        get_version=lambda **kwargs: SimpleNamespace(version="3"),
    )
    agent = SimpleNamespace(versions=SimpleNamespace(latest=SimpleNamespace(
        definition=SimpleNamespace(skills=[SimpleNamespace(name="lab-skill", version="3")]),
    )))
    client = SimpleNamespace(project=SimpleNamespace(
        beta=SimpleNamespace(skills=skills),
        agents=SimpleNamespace(get=lambda **kwargs: agent),
    ))
    shown = []
    namespace = {"connect": lambda **kwargs: nullcontext(client), "skill_agent": "lab-agent",
                 "skill_name": "lab-skill", "skill_v2": "3", "display": shown.append}
    exec(compile(cell.source, cell.id, "exec"), namespace)
    assert reads == ["lab-skill", "lab-skill"]
    assert updates == ([] if initial_default == "3" else [("lab-skill", "3")])
    assert shown[0]["default_after"] == "3"


@pytest.mark.parametrize("valid_report", [True, False])
def test_skill_load_evidence_is_visible_even_when_report_validation_fails(valid_report, capsys):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from experiments import completed_calls, validate_report
    from workshop_runtime import parse_json

    notebook = nbformat.read(ROOT / "notebooks/fundamentals/04a_skill.ipynb", 4)
    cell = next(cell for cell in notebook.cells if cell.cell_type == "code"
                and "def generate_report(" in cell.source)
    evidence = cases.load_json(ROOT / "data/report_script_input.json")
    report = deepcopy(evidence["report"])
    if not valid_report:
        report["title"] = {"text": "invalid title object"}
    call = SimpleNamespace(
        type="function_call", name="skill", status="completed", arguments='{"skill":"test-skill"}',
    )
    turn = SimpleNamespace(text=json.dumps(report), response=SimpleNamespace(output=[call]))
    shown = []
    namespace = {
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(openai=object())),
        "new_conversation": lambda *args: SimpleNamespace(id="conversation"),
        "submit_turn": lambda *args: turn, "record_turn": lambda *args: None,
        "skill_agent": "agent", "skill_name": "test-skill", "json": json,
        "completed_calls": completed_calls, "parse_json": parse_json, "validate_report": validate_report,
        "display": shown.append,
    }
    exec(compile(cell.source, cell.id, "exec"), namespace)
    if valid_report:
        assert namespace["generate_report"](evidence, "Skill test")["report"] == report
    else:
        with pytest.raises(ValueError, match="標題"):
            namespace["generate_report"](evidence, "Skill test")
    assert shown == [[{"tool": "skill", "status": "completed", "arguments": call.arguments}]]
    output = capsys.readouterr().out
    assert "已確認本次載入指定 Skill" in output
    assert ("報告結構與證據檢查通過" in output) is valid_report


@pytest.mark.parametrize("agent_prefix", ["", "preset-first", None], ids=["blank", "custom", "example"])
def test_first_agent_setup_creates_and_reuses_named_resources(tmp_path, monkeypatch, agent_prefix):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from azure.ai import projects
    from azure.core.exceptions import ResourceNotFoundError
    import azure.identity

    env_file = tmp_path / ".env"
    contents = (ROOT / ".env.example").read_text()
    contents += ("\nFOUNDRY_PROJECT_ENDPOINT=https://configured.test/api/projects/p\n"
                 "FOUNDRY_MODEL_DEPLOYMENT=available-model\n")
    if agent_prefix is not None:
        contents += f"FOUNDRY_AGENT_01={agent_prefix}\nFOUNDRY_AGENT_NAME=\n"
    env_file.write_text(contents)
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    initial_settings = workshop_config.load_env()
    agent_prefix = initial_settings["FOUNDRY_AGENT_01"] or initial_settings["FOUNDRY_AGENT_NAME"]
    agents, created = {}, []

    def create_agent(*, agent_name, definition):
        created.append(agent_name)
        agents[agent_name] = SimpleNamespace(versions=SimpleNamespace(
            latest=SimpleNamespace(definition=definition, version="1"),
        ))
        return SimpleNamespace(name=agent_name, version="1")

    def get_agent(*, agent_name):
        if agent_name not in agents:
            raise ResourceNotFoundError("Agent does not exist")
        return agents[agent_name]

    project = SimpleNamespace(
        deployments=SimpleNamespace(list=lambda: [
            SimpleNamespace(name="available-model", capabilities={"chat_completion": "true"}),
        ]),
        agents=SimpleNamespace(create_version=create_agent, get=get_agent),
    )
    monkeypatch.setattr(projects, "AIProjectClient", lambda **kwargs: nullcontext(project))
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", lambda: nullcontext(object()))
    namespace = {
        "load_env": workshop_config.load_env, "require_setting": workshop_config.require_setting,
        "save_settings": workshop_config.save_settings, "ENV_FILE": env_file,
        "display": lambda *args: None,
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(project=project)),
    }
    notebook = workspace_cells()
    for _ in range(2):
        for cell_id in ("312af451", "5881549c"):
            exec(compile(notebook[cell_id].source, cell_id, "exec"), namespace)
    assert len(created) == 1
    if agent_prefix:
        assert created[0].startswith(f"{agent_prefix}-")
    assert workshop_config.load_env()["FOUNDRY_AGENT_01"] == created[0]


def workspace_cells():
    notebook = nbformat.read(ROOT / "notebooks/fundamentals/01_environment_agent.ipynb", 4)
    return {cell.id: cell for cell in notebook.cells if cell.cell_type == "code"}


def shell_turn(expected):
    from types import SimpleNamespace

    return SimpleNamespace(
        text=json.dumps(expected), pending_approval=False,
        response=SimpleNamespace(output=[
            SimpleNamespace(type="shell_call", status="completed", call_id="shell-1"),
            SimpleNamespace(type="shell_call_output", call_id="shell-1", output=[
                SimpleNamespace(outcome=SimpleNamespace(exit_code=0),
                                stdout=json.dumps(expected) + "\n<shellId: 1 completed>"),
            ]),
        ]),
    )


def workspace_namespace():
    from experiments import completed_calls

    return {
        "json": json, "completed_calls": completed_calls, "parse_json": json.loads,
        "preflight": lambda case, **kwargs: None,
        "LESSON": "基礎 01｜建立 Harness Agent，完成第一個雲端工作區任務",
    }


def test_tools_calculations_display_one_named_record_per_response(monkeypatch):
    from types import SimpleNamespace
    import live_client
    import workshop_runtime
    from experiments import completed_calls

    path = ROOT / "notebooks/fundamentals/02a_harness_tools.ipynb"
    notebook = nbformat.read(path, 4)
    setup = next(cell for cell in notebook.cells if cell.cell_type == "code")
    function = next(node for node in ast.parse(setup.source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "record_turn")
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    records, conversations, requests = [], [], []

    def new_conversation(openai):
        conversation = f"conversation-{len(conversations) + 1}"
        conversations.append(conversation)
        return SimpleNamespace(id=conversation)

    def submit(openai, conversation, prompt, *, file_ids):
        numbers = json.loads(prompt.split("數列：", 1)[1])
        requests.append(conversation)
        return SimpleNamespace(
            text=json.dumps({"sum": sum(numbers)}),
            response=SimpleNamespace(
                id=f"response-{len(requests)}", status="completed",
                output=[SimpleNamespace(type="shell_call", status="completed")],
            ),
        )

    monkeypatch.setattr(workshop_runtime, "agent_name_for", lambda case: "same-agent")
    monkeypatch.setattr(workshop_runtime, "check_case_configuration", lambda *args: "1")
    monkeypatch.setattr(workshop_runtime, "show_record", records.append)
    monkeypatch.setattr(live_client, "connect", lambda **kwargs: SimpleNamespace(
        openai=object(), project=object(), close=lambda: None,
    ))
    monkeypatch.setattr(live_client, "new_conversation", new_conversation)
    monkeypatch.setattr(live_client, "submit_turn", submit)
    namespace = {
        "RUNS": [], "LESSON": "基礎 02｜Harness Tools", "agent": "same-agent",
        "run_record": workshop_runtime.run_record, "show_record": records.append,
        "live_start": workshop_runtime.live_start, "parse_json": json.loads, "json": json,
        "completed_calls": completed_calls, "display": lambda *args: None,
    }
    exec(compile(module, "record_turn", "exec"), namespace)
    cell = next(cell for cell in notebook.cells if cell.id == "4b89c0e0")
    exec(compile(cell.source, str(path), "exec"), namespace)
    assert len(requests) == len(records) == len(namespace["RUNS"]) == 3
    assert len({record["response ID"] for record in records}) == 3
    assert all(record["課程"] == "基礎 02｜Harness Tools" for record in records)
    assert all(record["步驟"].startswith("實驗 1｜Shell 計算（輸入 [") for record in records)
    assert all(record["Agent"] == "same-agent" for record in records)
    assert all("模式" not in record and "案例" not in record for record in records)


def test_workspace_continuation_uses_cloud_file_without_resending_original_input():
    from contextlib import nullcontext
    from types import SimpleNamespace

    calls, records, conversations = [], [], []
    namespace = workspace_namespace()

    def submit(client, conversation_id, text):
        calls.append((conversation_id, text))
        expected = namespace["initial_expected" if len(calls) == 1 else "updated_expected"]
        return shell_turn(expected)

    def create_conversation(client):
        conversations.append("cloud-workspace-conversation")
        return SimpleNamespace(id=conversations[-1])

    namespace.update({
        "uuid4": lambda: SimpleNamespace(hex="0123456789abcdef"),
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(openai=object())),
        "new_conversation": create_conversation,
        "submit_turn": submit, "parse_json": json.loads, "agent": "agent",
        "record_turn": lambda label, agent, conversation, turn: records.append(label),
        "display": lambda *args: None,
    })
    cells = workspace_cells()
    for cell_id in ("verify-workspace-turn", "first-cloud-workspace", "continue-cloud-workspace"):
        cell = cells[cell_id]
        exec(compile(cell.source, cell.id, "exec"), namespace)
    assert conversations == ["cloud-workspace-conversation"]
    assert [conversation for conversation, _ in calls] == conversations * 2
    assert json.dumps(namespace["initial_contents"]) in calls[0][1]
    assert json.dumps(namespace["initial_contents"]) not in calls[1][1]
    assert namespace["workspace_input"] in calls[1][1]
    assert namespace["initial_expected"]["total"] == 5
    assert namespace["updated_expected"]["total"] == 12
    assert records == ["01-雲端建立與計算", "01-雲端工作區續接"]


@pytest.mark.parametrize("scenario", [
    "no-shell-call", "unrelated-output", "failed-process", "wrong-stdout",
    "wrong-final-answer", "pending-approval",
])
def test_workspace_check_requires_corresponding_successful_cloud_execution(scenario):
    expected = {"total": 5, "sha256": "expected"}
    turn = shell_turn(expected)
    if scenario == "no-shell-call":
        turn.response.output = turn.response.output[1:]
    elif scenario == "unrelated-output":
        turn.response.output[1].call_id = "another-call"
    elif scenario == "failed-process":
        turn.response.output[1].output[0].outcome.exit_code = 1
    elif scenario == "wrong-stdout":
        turn.response.output[1].output[0].stdout = '{"total":999}'
    elif scenario == "wrong-final-answer":
        turn.text = '{"total":999}'
    else:
        turn.pending_approval = True
    namespace = workspace_namespace()
    cell = workspace_cells()["verify-workspace-turn"]
    exec(compile(cell.source, cell.id, "exec"), namespace)
    with pytest.raises((ValueError, RuntimeError)):
        namespace["verify_workspace_turn"](turn, expected)


def test_workspace_check_accepts_real_shell_json_despite_non_json_tool_trailer():
    expected = {"total": 5, "sha256": "expected"}
    turn = shell_turn(expected)
    namespace = workspace_namespace()
    cell = workspace_cells()["verify-workspace-turn"]
    exec(compile(cell.source, cell.id, "exec"), namespace)
    assert namespace["verify_workspace_turn"](turn, expected) == [
        {"tool": "shell_call", "call_id": "shell-1", "status": "completed"},
    ]


def tools_download_namespace(tmp_path, *, contents=b"original\nfourth\n", output=None, pending=False):
    import hashlib
    import os
    from contextlib import nullcontext
    from types import SimpleNamespace

    calls = {"requests": [], "downloads": [], "links": []}
    response = SimpleNamespace(
        id="response-exported",
        output=output if output is not None else [
            {"type": "file_path", "file_id": "file-exported", "filename": "workspace.txt"},
        ],
        output_text="",
    )

    def content(file_id):
        calls["downloads"].append(file_id)
        return contents

    def submit(client, conversation_id, text):
        calls["requests"].append((conversation_id, text))
        return SimpleNamespace(response=response, text="file returned", pending_approval=pending)

    def file_link(path, **kwargs):
        calls["links"].append(path)
        return path

    namespace = {
        "ROOT": tmp_path, "Path": Path, "os": os, "hashlib": hashlib, "agent": "agent",
        "workspace_conversation": "original-workspace-conversation", "workspace_file": "workspace.txt",
        "workspace_text": "original\n", "suffix": "fourth\n",
        "updated": {"sha256": hashlib.sha256(b"original\nfourth\n").hexdigest()},
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(
            openai=object(), project_files=SimpleNamespace(files=SimpleNamespace(content=content)),
        )),
        "submit_turn": submit, "record_turn": lambda *args: None,
        "display": lambda *args: None, "FileLink": file_link,
    }
    notebook = nbformat.read(ROOT / "notebooks/fundamentals/02a_harness_tools.ipynb", 4)
    cells = {cell.id: cell for cell in notebook.cells if cell.cell_type == "code"}
    return namespace, calls, cells


def test_tools_download_exports_same_cloud_file_and_verifies_bytes(tmp_path, capsys):
    namespace, calls, cells = tools_download_namespace(tmp_path)
    for cell_id in ("export-workspace-file", "verify-downloaded-workspace-file"):
        cell = cells[cell_id]
        exec(compile(cell.source, cell.id, "exec"), namespace)
    assert len(calls["requests"]) == 1
    conversation, prompt = calls["requests"][0]
    assert conversation == "original-workspace-conversation"
    assert "workspace.txt" in prompt and "不要修改、重建" in prompt
    assert "original\nfourth\n" not in prompt
    assert calls["downloads"] == ["file-exported"]
    assert namespace["downloaded_workspace_file"].read_bytes() == b"original\nfourth\n"
    assert namespace["workspace_file_id"] == "file-exported"
    assert len(calls["links"]) == 1
    printed = capsys.readouterr().out
    assert "Portal 的內容預覽／下載入口尚未核實" in printed
    assert "View details" not in printed and "Search datasets" not in printed


@pytest.mark.parametrize("principal", ["agent-principal", None])
def test_tools_file_return_identity_is_read_only_and_requires_ready_principal(principal):
    from contextlib import nullcontext
    from types import SimpleNamespace

    notebook = nbformat.read(ROOT / "notebooks/fundamentals/02a_harness_tools.ipynb", 4)
    cell = next(cell for cell in notebook.cells if cell.id == "inspect-file-return-identity")
    shown = []
    namespace = {
        "agent": "agent", "display": shown.append,
        "require_setting": lambda name: "https://configured.test/api/projects/p",
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(project=SimpleNamespace(
            agents=SimpleNamespace(get=lambda **kwargs: SimpleNamespace(
                instance_identity=SimpleNamespace(principal_id=principal),
            )),
        ))),
    }
    if principal:
        exec(compile(cell.source, cell.id, "exec"), namespace)
        assert shown[0]["Agent instance principal ID"] == principal
        assert shown[0]["所需角色"] == "Foundry User"
    else:
        with pytest.raises(RuntimeError, match="尚未取得"):
            exec(compile(cell.source, cell.id, "exec"), namespace)
        assert not shown


@pytest.mark.parametrize("output, pending", [
    ([], False),
    ([{"type": "file_path", "file_id": "file-other", "filename": "other.txt"}], False),
    ([{"type": "file_path", "file_id": "file-1", "filename": "workspace.txt"},
      {"type": "file_path", "file_id": "file-2", "filename": "workspace.txt"}], False),
    ([{"type": "container_file_citation", "file_id": "file-1", "filename": "workspace.txt",
       "container_id": "container-1"}], False),
    (None, True),
])
def test_tools_download_rejects_missing_or_unexpected_reference_before_download(tmp_path, output, pending):
    namespace, calls, cells = tools_download_namespace(tmp_path, output=output, pending=pending)
    cell = cells["export-workspace-file"]
    with pytest.raises((ValueError, RuntimeError)):
        exec(compile(cell.source, cell.id, "exec"), namespace)
    assert calls["downloads"] == [] and calls["links"] == []


@pytest.mark.parametrize("cloud_hash_matches", [False, True])
def test_tools_download_link_is_not_shown_for_changed_contents(tmp_path, cloud_hash_matches):
    import hashlib

    changed = b"original\nfourth"
    namespace, calls, cells = tools_download_namespace(tmp_path, contents=changed)
    if cloud_hash_matches:
        namespace["updated"]["sha256"] = hashlib.sha256(changed).hexdigest()
    cell = cells["export-workspace-file"]
    exec(compile(cell.source, cell.id, "exec"), namespace)
    cell = cells["verify-downloaded-workspace-file"]
    with pytest.raises(ValueError, match="SHA-256|換行"):
        exec(compile(cell.source, cell.id, "exec"), namespace)
    assert calls["links"] == []


@pytest.mark.parametrize("first_output", ["bad_quote", "malformed_json"])
def test_a2a_quote_feedback_redelegates_in_original_conversation(first_output):
    from types import SimpleNamespace
    from experiments import validate_review

    notebook = nbformat.read(ROOT / "notebooks/fundamentals/05_a2a_delegation.ipynb", 4)
    cell = next(cell for cell in notebook.cells if cell.cell_type == "code"
                and "def delegate(" in cell.source)
    text = "這台筆電保證人人都成功。"
    bad = {"issues": [{"quote": "保準人人都成功", "explanation": "問題", "suggestion": "移除保證"}]}
    good = {"issues": [{"quote": "保證人人都成功", "explanation": "問題", "suggestion": "移除保證"}]}
    turns = [SimpleNamespace(response=object(), text=json.dumps(review), pending_approval=False)
             for review in (bad, good)]
    if first_output == "malformed_json":
        turns[0].text = '已完成委派。\\n```json\\n{"issues":[]}\\n```'
    calls, closed = [], []
    client = SimpleNamespace(project=object(), openai=object(), close=lambda: closed.append(True))

    def submit(openai, conversation, prompt):
        calls.append((conversation, prompt))
        return turns[len(calls) - 1]

    namespace = {
        "review_rule": "禁止無證據絕對保證", "agent": "agent",
        "connect": lambda **kwargs: client,
        "new_conversation": lambda *args: SimpleNamespace(id="original-conversation"),
        "a2a_review_evidence": lambda project, agent, response: {
            "target_review": bad if first_output == "bad_quote" and response is turns[0].response else good,
        },
        "submit_turn": submit, "parse_json": json.loads, "validate_review": validate_review,
        "record_turn": lambda *args: None, "display": lambda *args: None,
    }
    exec(compile(cell.source, "delegate", "exec"), namespace)
    result = namespace["delegate"](text, ("保證人人都成功",), "test")
    assert result["target"]["target_review"] == good
    assert len(calls) == 2 and {call[0] for call in calls} == {"original-conversation"}
    assert "重新委派" in calls[1][1]
    assert closed == [True]


