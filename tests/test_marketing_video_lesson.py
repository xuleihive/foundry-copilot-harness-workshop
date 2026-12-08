import ast
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import nbformat
import pytest

import workshop_config
from workshop_runtime import parse_json


NOTEBOOK = workshop_config.ROOT / "notebooks/use_cases/03a_marketing_video.ipynb"


def cells():
    return {cell.id: cell for cell in nbformat.read(NOTEBOOK, 4).cells}


def sample_storyboard():
    policy = json.loads((workshop_config.ROOT / "data/video_policy.json").read_text())
    return {"scenes": [
        {"asset": policy["approved_assets"][claim], "duration": 2,
         "description": policy["approved_descriptions"][claim],
         "caption": policy["approved_claims"][claim], "claim_ids": [claim]}
        for claim in policy["allowed_claim_ids"]
    ]}


def approved_request(storyboard):
    digest = hashlib.sha256(json.dumps(storyboard, sort_keys=True, ensure_ascii=False,
                                      separators=(",", ":")).encode()).hexdigest()
    return {"run_nonce": "unit-test-request", "storyboard": deepcopy(storyboard),
            "approval": {"approved": True, "storyboard_sha256": digest}}


def test_main_flow_exposes_sdk_calls_and_keeps_failure_demo_optional():
    notebook = cells()
    for cell in notebook.values():
        if cell.cell_type != "code":
            continue
        tree = ast.parse(cell.source)
        calls = {node.func.id for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        assert "run_cloud_job" not in calls
        if "run_cloud_validation" in calls:
            assert cell.metadata["workshop_role"] == "optional"
    assert notebook["video-show-script-execution"].source.index("skill_calls") >= 0


def test_storyboard_call_uses_explicit_agent_client_and_conversation():
    expected = {"marketing_text": [], **sample_storyboard()}
    response = SimpleNamespace(status="completed", output_text=json.dumps(expected))
    planner = SimpleNamespace(
        conversations=SimpleNamespace(create=Mock(return_value=SimpleNamespace(id="plan-conversation"))),
        responses=SimpleNamespace(create=Mock(return_value=response)),
    )
    get_client = Mock(return_value=nullcontext(planner))
    project = SimpleNamespace(get_openai_client=get_client)
    namespace = {
        "json": json, "requirements": {"product": "synthetic"},
        "DefaultAzureCredential": lambda: nullcontext("credential"),
        "AIProjectClient": lambda **kwargs: nullcontext(project),
        "endpoint": "https://configured.test/api/projects/p", "planner_agent": "planner",
        "parse_json": parse_json, "LESSON": "lesson", "RUNS": [],
        "run_record": lambda *args, **kwargs: kwargs, "show_record": lambda record: None,
    }
    exec(compile(cells()["video-plan-request"].source, "storyboard", "exec"), namespace)
    get_client.assert_called_once_with(agent_name="planner")
    assert planner.responses.create.call_args.kwargs["conversation"] == "plan-conversation"
    assert "previous_response_id" not in planner.responses.create.call_args.kwargs
    assert namespace["storyboard"] == {"scenes": expected["scenes"]}


def test_approval_is_inert_by_default_and_snapshots_the_reviewed_storyboard(capsys):
    cell = cells()["video-approve-storyboard"]
    namespace = {"render_response": object(), "downloaded": {"old": "file"}, "movie_path": "old.mp4"}
    exec(compile(cell.source, cell.id, "exec"), namespace)
    assert namespace["render_request"] is None
    assert namespace["render_response"] is None and namespace["downloaded"] == {} and namespace["movie_path"] is None
    assert "等待" in capsys.readouterr().out

    storyboard = sample_storyboard()
    source = cell.source.replace("HUMAN_REVIEWED_AND_APPROVED = False",
                                 "HUMAN_REVIEWED_AND_APPROVED = True", 1)
    namespace = {"hashlib": hashlib, "json": json, "deepcopy": deepcopy,
                 "uuid4": uuid4, "storyboard": storyboard}
    exec(compile(source, cell.id, "exec"), namespace)
    payload = namespace["render_request"]
    assert payload["approval"]["storyboard_sha256"] == approved_request(storyboard)["approval"]["storyboard_sha256"]
    storyboard["scenes"][0]["caption"] = "Edited after review"
    assert payload["storyboard"]["scenes"][0]["caption"] != "Edited after review"


def test_render_without_approval_never_connects_to_azure():
    namespace = {"render_request": None,
                 "DefaultAzureCredential": lambda: pytest.fail("unexpected credential")}
    exec(compile(cells()["video-render-request"].source, "render", "exec"), namespace)
    assert namespace["render_response"] is None


def test_changed_storyboard_is_rejected_before_upload(tmp_path):
    original = sample_storyboard()
    edited = deepcopy(original)
    edited["scenes"][0]["duration"] = 3
    namespace = {
        "render_request": approved_request(original), "storyboard": edited,
        "hashlib": hashlib, "json": json, "OUT": tmp_path,
        "DefaultAzureCredential": lambda: pytest.fail("unexpected credential"),
    }
    with pytest.raises(ValueError, match="重新確認"):
        exec(compile(cells()["video-render-request"].source, "render", "exec"), namespace)
    assert not list(tmp_path.iterdir())


def test_render_sdk_uploads_input_file_and_invokes_only_the_renderer_agent(tmp_path):
    storyboard = sample_storyboard()
    payload = approved_request(storyboard)
    uploaded_requests = []

    def upload(*, file, purpose):
        uploaded_requests.append((json.load(file), purpose))
        return SimpleNamespace(id="uploaded-request")

    response = SimpleNamespace(
        status="completed", output_text="Files are ready",
        model_dump_json=lambda **kwargs: '{"id":"render-response"}',
    )
    files_client = SimpleNamespace(files=SimpleNamespace(create=upload))
    renderer = SimpleNamespace(
        conversations=SimpleNamespace(create=Mock(return_value=SimpleNamespace(id="render-conversation"))),
        responses=SimpleNamespace(create=Mock(return_value=response)),
    )
    clients = []

    def get_client(*, agent_name=None):
        clients.append(agent_name)
        return nullcontext(files_client if agent_name is None else renderer)

    project = SimpleNamespace(get_openai_client=get_client)
    namespace = {
        "render_request": payload, "storyboard": storyboard, "hashlib": hashlib, "json": json,
        "OUT": tmp_path, "DefaultAzureCredential": lambda: nullcontext("credential"),
        "AIProjectClient": lambda **kwargs: nullcontext(project),
        "endpoint": "https://configured.test/api/projects/p", "renderer_agent": "cloud-renderer",
        "config": {"skill": "render-skill"}, "LESSON": "lesson", "RUNS": [],
        "run_record": lambda *args, **kwargs: kwargs, "show_record": lambda record: None,
    }
    exec(compile(cells()["video-render-request"].source, "render", "exec"), namespace)
    assert uploaded_requests == [(payload, "assistants")]
    assert clients == [None, "cloud-renderer"]
    request = renderer.responses.create.call_args.kwargs
    assert request["conversation"] == "render-conversation" and "previous_response_id" not in request
    assert request["input"][0]["content"][1] == {"type": "input_file", "file_id": "uploaded-request"}
    assert "render_video.py" in request["input"][0]["content"][0]["text"]
    assert namespace["RUNS"][0]["agent_name"] == "cloud-renderer"
    assert (tmp_path / payload["run_nonce"] / "response.json").is_file()


def test_failure_demo_does_not_run_during_normal_run_all(capsys):
    namespace = {}
    cell = cells()["video-optional-failure"]
    exec(compile(cell.source, cell.id, "exec"), namespace)
    assert namespace["RUN_OPTIONAL_FAILURE_DEMO"] is False
    assert "不發送額外 Azure 請求" in capsys.readouterr().out


@pytest.mark.parametrize("with_script_event", [False, True])
def test_actual_skill_and_script_events_are_required_before_playback(with_script_event):
    skill = SimpleNamespace(type="function_call", name="skill", status="completed",
                            arguments='{"skill":"render-skill"}')
    shell = SimpleNamespace(type="shell_call", status="completed", action=SimpleNamespace(
        commands=["python /cloud/skills/render-skill/scripts/render_video.py --input request.json"],
    ))
    namespace = {
        "render_response": SimpleNamespace(output=[skill, shell] if with_script_event else []),
        "parse_json": parse_json, "config": {"skill": "render-skill", "skill_version": "1"},
        "render_dir": Path("/not-used"), "display": lambda *args: None,
        "FileLink": lambda *args, **kwargs: None,
    }
    notebook = list(nbformat.read(NOTEBOOK, 4).cells)
    evidence_index = next(i for i, cell in enumerate(notebook) if cell.id == "video-show-script-execution")
    playback_index = next(i for i, cell in enumerate(notebook) if cell.id == "video-play-result")
    assert evidence_index < playback_index
    source = notebook[evidence_index].source
    if with_script_event:
        exec(compile(source, "evidence", "exec"), namespace)
    else:
        with pytest.raises(AssertionError, match="Skill"):
            exec(compile(source, "evidence", "exec"), namespace)
