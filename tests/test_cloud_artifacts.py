import ast
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from zipfile import ZipFile
import io

import nbformat
import pytest

import cloud_artifacts
import workshop_config
import workshop_runtime


ROOT = Path(__file__).resolve().parents[1]


def test_cloud_agent_uses_complete_env_settings_without_json_cache(tmp_path, monkeypatch):
    from contextlib import nullcontext

    env_file = tmp_path / ".env"
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    for name in workshop_config.SETTING_NAMES:
        monkeypatch.setenv(name, "")
    fingerprint = cloud_artifacts.sha256(
        cloud_artifacts.bundle_zip(cloud_artifacts.bundle_files("foundry-cloud-artifacts")),
    )
    env_file.write_text(
        "FOUNDRY_PROJECT_ENDPOINT=https://example.test/api/projects/p\n"
        "FOUNDRY_CLOUD_AGENT_NAME=env-agent\nFOUNDRY_CLOUD_SKILL_NAME=env-skill\n"
        "FOUNDRY_CLOUD_SKILL_VERSION=3\n"
        f"FOUNDRY_CLOUD_BUNDLE_FINGERPRINT={fingerprint}\n"
    )
    requested = []
    definition = SimpleNamespace(
        harness=SimpleNamespace(type="microsoft_copilot_preview"),
        skills=[SimpleNamespace(name="env-skill", version="3")],
    )
    agent = SimpleNamespace(versions=SimpleNamespace(latest=SimpleNamespace(definition=definition, version="4")))
    client = SimpleNamespace(project=SimpleNamespace(agents=SimpleNamespace(
        get=lambda **kwargs: agent,
    )))

    def connect(**kwargs):
        requested.append(kwargs)
        return nullcontext(client)

    monkeypatch.setattr(cloud_artifacts, "connect", connect)
    result = cloud_artifacts.prepare_cloud_agent()
    assert requested == [{"agent_name": "env-agent"}]
    assert result["agent"] == "env-agent" and result["agent_version"] == "4"
    assert result["skill"] == "env-skill" and result["skill_version"] == "3"
    assert result["manifest_sha256"] == cloud_artifacts.sha256(
        cloud_artifacts.bundle_files("env-skill")["manifest.json"],
    )
    assert list(tmp_path.iterdir()) == [env_file]


@pytest.mark.parametrize("name_prefix", ["", "preset-cloud", None], ids=["blank", "custom", "example"])
def test_cloud_agent_creates_from_name_prefixes_and_saves_generated_settings(tmp_path, monkeypatch, name_prefix):
    from contextlib import nullcontext
    from azure.ai import projects
    import azure.identity
    import prepare_agents

    env_file = tmp_path / ".env"
    contents = (ROOT / ".env.example").read_text()
    contents += ("\nFOUNDRY_PROJECT_ENDPOINT=https://example.test/api/projects/p\n"
                 "FOUNDRY_MODEL_DEPLOYMENT=available-model\n")
    if name_prefix is not None:
        contents += (f"FOUNDRY_CLOUD_AGENT_NAME={name_prefix + '-agent' if name_prefix else ''}\n"
                     f"FOUNDRY_CLOUD_SKILL_NAME={name_prefix}\n")
    env_file.write_text(contents)
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    initial_settings = workshop_config.load_env()
    mutations, agents = [], {}

    def create_skill(*, name, **kwargs):
        mutations.append(("skill", name))
        return SimpleNamespace(name=name, version="3")

    def create_agent(*, agent_name, definition):
        mutations.append(("agent", agent_name))
        agents[agent_name] = SimpleNamespace(
            versions=SimpleNamespace(latest=SimpleNamespace(definition=definition, version="2")),
            instance_identity=SimpleNamespace(principal_id="principal"),
        )
        return SimpleNamespace(name=agent_name, version="2")

    project = SimpleNamespace(
        deployments=SimpleNamespace(list=lambda: [
            SimpleNamespace(name="available-model", capabilities={"chat_completion": "true"}),
        ]),
        beta=SimpleNamespace(skills=SimpleNamespace(create_from_files=create_skill)),
        agents=SimpleNamespace(create_version=create_agent, get=lambda agent_name: agents[agent_name]),
    )
    monkeypatch.setattr(projects, "AIProjectClient", lambda **kwargs: nullcontext(project))
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", lambda: nullcontext(object()))
    monkeypatch.setattr(prepare_agents, "resolve_project_id", lambda endpoint: "/verified-project")
    monkeypatch.setattr(prepare_agents, "az_json", lambda *args: mutations.append(("role", args)))
    monkeypatch.setattr(cloud_artifacts, "connect", lambda **kwargs: nullcontext(SimpleNamespace(project=project)))
    result = cloud_artifacts.prepare_cloud_agent()
    assert [kind for kind, _ in mutations] == ["skill", "agent", "role"]
    if initial_settings["FOUNDRY_CLOUD_AGENT_NAME"]:
        assert result["agent"].startswith(f"{initial_settings['FOUNDRY_CLOUD_AGENT_NAME']}-")
        assert result["skill"].startswith(f"{initial_settings['FOUNDRY_CLOUD_SKILL_NAME']}-")
    saved = workshop_config.load_env()
    assert saved["FOUNDRY_CLOUD_AGENT_NAME"] == result["agent"]
    assert saved["FOUNDRY_CLOUD_SKILL_NAME"] == result["skill"]
    assert saved["FOUNDRY_CLOUD_SKILL_VERSION"] == "3"
    assert saved["FOUNDRY_CLOUD_BUNDLE_FINGERPRINT"] == result["bundle_fingerprint"]
    first_mutations = list(mutations)
    assert cloud_artifacts.prepare_cloud_agent()["agent"] == result["agent"]
    assert mutations == first_mutations


@pytest.mark.parametrize("configured", [
    "FOUNDRY_CLOUD_AGENT_NAME=partial-agent\n",
    "FOUNDRY_CLOUD_AGENT_NAME=agent\nFOUNDRY_CLOUD_SKILL_NAME=skill\nFOUNDRY_CLOUD_SKILL_VERSION=1\n",
    "FOUNDRY_CLOUD_SKILL_VERSION=1\nFOUNDRY_CLOUD_BUNDLE_FINGERPRINT=fingerprint\n",
    "FOUNDRY_CLOUD_AGENT_NAME=agent\nFOUNDRY_CLOUD_SKILL_NAME=skill\n"
    "FOUNDRY_CLOUD_SKILL_VERSION=1\nFOUNDRY_CLOUD_BUNDLE_FINGERPRINT=outdated\n",
])
def test_invalid_cloud_env_stops_before_connect(tmp_path, monkeypatch, configured):
    env_file = tmp_path / ".env"
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    for name in workshop_config.SETTING_NAMES:
        monkeypatch.setenv(name, "")
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://example.test/api/projects/p\n" + configured)
    monkeypatch.setattr(cloud_artifacts, "connect", lambda **kwargs: pytest.fail("unexpected Azure connection"))
    with pytest.raises(ValueError, match=r"\.env|FOUNDRY_CLOUD"):
        cloud_artifacts.prepare_cloud_agent()


def unpack_bundle(path):
    files = cloud_artifacts.bundle_files("unit-test-cloud-skill")
    with ZipFile(io.BytesIO(cloud_artifacts.bundle_zip(files))) as archive:
        archive.extractall(path)
    return files


def test_bundle_contains_original_scripts_templates_and_valid_manifest(tmp_path):
    files = unpack_bundle(tmp_path)
    manifest = json.loads(files["manifest.json"])
    assert {"scripts/build_report.py", "scripts/validate_evidence.py", "scripts/render_video.py",
            "assets/report_template.docx", "assets/video_policy.json", "lib/workshop_cases.py"}.issubset(files)
    assert all(cloud_artifacts.sha256(files[name]) == digest for name, digest in manifest.items())
    reordered = dict(reversed(list(files.items())))
    assert cloud_artifacts.bundle_zip(files) == cloud_artifacts.bundle_zip(reordered)


def test_bundled_validator_runs_without_host_rendering_and_rejects_missing_evidence(tmp_path):
    unpack_bundle(tmp_path / "skill")
    payload = json.loads((ROOT / "data/report_script_input.json").read_text())
    payload["run_nonce"] = "unit-test-nonce"
    source, output = tmp_path / "request.json", tmp_path / "validated.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    command = [sys.executable, str(tmp_path / "skill/scripts/validate_evidence.py"),
               "--input", str(source), "--output", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["validated"] is True
    assert json.loads(output.read_text())["run_nonce"] == payload["run_nonce"]
    output.unlink()
    payload["evidence"] = [row for row in payload["evidence"] if row["id"] != "E1"]
    source.write_text(json.dumps(payload), encoding="utf-8")
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 2 and "必要證據" in result.stderr
    assert not output.exists()


def test_cloud_video_requires_approval_before_dependency_install_or_render(tmp_path):
    unpack_bundle(tmp_path / "skill")
    policy = json.loads((ROOT / "data/video_policy.json").read_text())
    scenes = [
        {"asset": policy["approved_assets"][claim], "duration": 2,
         "description": policy["approved_descriptions"][claim],
         "caption": policy["approved_claims"][claim], "claim_ids": [claim]}
        for claim in policy["allowed_claim_ids"]
    ]
    source = tmp_path / "request.json"
    source.write_text(json.dumps({"run_nonce": "unit-test-nonce", "storyboard": {"scenes": scenes}}))
    result = subprocess.run(
        [sys.executable, str(tmp_path / "skill/scripts/render_video.py"), "--input", str(source),
         "--output", str(tmp_path / "video.mp4"), "--receipt", str(tmp_path / "receipt.json")],
        capture_output=True, text=True,
    )
    assert result.returncode == 2 and "Human approval" in result.stderr
    assert not (tmp_path / "video.mp4").exists()
    assert not (tmp_path / ".foundry-cloud-dependencies").exists()


def test_modified_skill_source_is_rejected_before_execution(tmp_path):
    unpack_bundle(tmp_path / "skill")
    script = tmp_path / "skill/scripts/build_report.py"
    script.write_text(script.read_text() + "\n# modified\n")
    payload = json.loads((ROOT / "data/report_script_input.json").read_text())
    payload["run_nonce"] = "unit-test-nonce"
    source = tmp_path / "request.json"
    source.write_text(json.dumps(payload))
    result = subprocess.run(
        [sys.executable, str(tmp_path / "skill/scripts/validate_evidence.py"), "--input", str(source),
         "--output", str(tmp_path / "validated.json")],
        capture_output=True, text=True,
    )
    assert result.returncode == 2 and "checksum mismatch" in result.stderr


@pytest.mark.parametrize("path", sorted((ROOT / "notebooks").rglob("*.ipynb")), ids=lambda path: path.stem)
def test_no_notebook_exposes_host_renderers_as_agent_capabilities(path):
    notebook = nbformat.read(path, 4)
    for cell in notebook.cells:
        if cell.cell_type != "code":
            continue
        tree = ast.parse(cell.source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(alias.name != "subprocess" for alias in node.names), path
            if isinstance(node, ast.ImportFrom):
                assert node.module != "subprocess", path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {"case_report", "case_video", "system", "popen"}, path


def test_video_preflight_never_probes_host_native_tools(monkeypatch):
    from contextlib import nullcontext
    import live_client
    import shutil

    monkeypatch.setattr(shutil, "which", lambda *args: pytest.fail("host native tool probe"))
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("host subprocess"))
    monkeypatch.setattr(workshop_runtime, "agent_name_for", lambda case: "agent")
    monkeypatch.setattr(workshop_runtime, "version", lambda package: "2.9.0")
    monkeypatch.setattr(workshop_runtime, "find_spec", lambda module: object())
    monkeypatch.setattr(workshop_runtime, "check_case_configuration", lambda *args: "1")
    monkeypatch.setattr(live_client, "connect", lambda **kwargs: nullcontext(SimpleNamespace(project=object())))
    workshop_runtime.preflight("03")


@pytest.mark.parametrize("separator", [":", "="])
@pytest.mark.parametrize("label", ["EXIT", "EXIT_CODE"])
def test_validator_uses_actual_script_output_and_captured_exit_status(separator, label):
    script = "/home/session/.harness/skills/example/scripts/validate_evidence.py"
    response = SimpleNamespace(
        output=[
            SimpleNamespace(type="shell_call", status="completed", call_id="call-1",
                            action=SimpleNamespace(commands=[f'python {script} --input input.json; echo "{label}{separator}$?"'])),
            SimpleNamespace(type="shell_call_output", call_id="call-1", output=[
                SimpleNamespace(outcome=SimpleNamespace(exit_code=0), stderr="",
                                stdout='{"validation_failed":true,"reason":"missing evidence"}\n'
                                       f'{label}{separator}2\n<shellId: 1 completed with exit code 0>'),
            ]),
        ],
        output_text='{"validated":true}',
    )
    result = cloud_artifacts.validation_results(response, "validate_evidence.py")
    assert result == [{"result": {"validation_failed": True, "reason": "missing evidence"},
                       "exit_code": 2, "call_id": "call-1"}]


def test_model_summary_cannot_substitute_for_script_json():
    response = SimpleNamespace(
        output=[SimpleNamespace(type="shell_call", status="completed", call_id="call-1",
                                action=SimpleNamespace(commands=["python render_video.py --validate-only"])),
                SimpleNamespace(type="shell_call_output", call_id="call-1", output=[
                    SimpleNamespace(outcome=SimpleNamespace(exit_code=0), stderr="", stdout="no JSON"),
                ])],
        output_text='{"validated":true}',
    )
    assert cloud_artifacts.validation_results(response, "render_video.py") == []
