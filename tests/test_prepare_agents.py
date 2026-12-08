from types import SimpleNamespace

import pytest

import prepare_agents


def test_model_selection_requires_an_unambiguous_chat_deployment():
    project = SimpleNamespace(deployments=SimpleNamespace(list=lambda: [
        SimpleNamespace(name="embed", capabilities={"embeddings": "true"}),
        SimpleNamespace(name="chat", capabilities={"chat_completion": "true"}),
    ]))
    assert prepare_agents.choose_model(project, None) == "chat"
    with pytest.raises(ValueError, match="指定模型"):
        prepare_agents.choose_model(project, "embed")
    project.deployments.list = lambda: [
        SimpleNamespace(name="chat1", capabilities={"chat_completion": "true"}),
        SimpleNamespace(name="chat2", capabilities={"chat_completion": "true"}),
    ]
    with pytest.raises(ValueError, match="FOUNDRY_MODEL_DEPLOYMENT"):
        prepare_agents.choose_model(project, None)


def test_project_resolution_checks_endpoint_not_just_project_name(monkeypatch):
    def fake_az(*args):
        if args[:2] == ("resource", "list"):
            return [{"name": "a/project", "id": "/a"}, {"name": "b/project", "id": "/b"}]
        resource_id = args[3]
        return {
            "id": resource_id,
            "endpoint": f"https://{resource_id[1:]}.test/api/projects/project",
        }

    monkeypatch.setattr(prepare_agents, "az_json", fake_az)
    assert prepare_agents.resolve_project_id("https://b.test/api/projects/project") == "/b"
    with pytest.raises(ValueError, match="唯一確認"):
        prepare_agents.resolve_project_id("https://other.test/api/projects/project")


def test_mcp_creation_requires_existing_https_connection(monkeypatch):
    project = SimpleNamespace(connections=SimpleNamespace(get=lambda **kwargs: SimpleNamespace(
        type="RemoteTool", target="http://insecure.test/mcp",
    )))
    monkeypatch.delenv("FOUNDRY_MCP_CONNECTION", raising=False)
    with pytest.raises(ValueError, match="FOUNDRY_MCP_CONNECTION"):
        prepare_agents.prepare(project, "model", ["04"], "suffix", "https://project", None)
    monkeypatch.setenv("FOUNDRY_MCP_CONNECTION", "conn")
    with pytest.raises(ValueError, match="HTTPS"):
        prepare_agents.prepare(project, "model", ["04"], "suffix", "https://project", None)


PROJECT = "/subscriptions/test/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/a/projects/p"
PRINCIPAL = "00000000-0000-0000-0000-000000000123"
ROLE_ID = "53ca6127-db72-4b80-b1b0-d745d6d5456d"


@pytest.mark.parametrize("condition", [None, "existing authorization condition"])
def test_a2a_project_role_does_not_duplicate_or_override_existing_grants(monkeypatch, condition):
    calls = []

    def az(*args):
        calls.append(args)
        return [{"role": f"/roleDefinitions/{ROLE_ID}", "scope": PROJECT, "condition": condition}]

    monkeypatch.setattr(prepare_agents, "az_json", az)
    if condition:
        with pytest.raises(PermissionError, match="未覆寫"):
            prepare_agents.ensure_agent_project_user(PROJECT, PRINCIPAL)
    else:
        assert prepare_agents.ensure_agent_project_user(PROJECT, PRINCIPAL)["created"] is False
    assert len(calls) == 1 and calls[0][:3] == ("role", "assignment", "list")


def test_a2a_project_role_assignment_denied_includes_an_exact_scoped_admin_command(monkeypatch):
    def az(*args):
        if args[:3] == ("role", "assignment", "list"):
            return []
        assert args[args.index("--scope") + 1] == PROJECT
        assert args[args.index("--assignee-object-id") + 1] == PRINCIPAL
        assert args[args.index("--assignee-principal-type") + 1] == "ServicePrincipal"
        raise RuntimeError("AuthorizationFailed")

    monkeypatch.setattr(prepare_agents, "az_json", az)
    with pytest.raises(RuntimeError, match="roleAssignments/write") as error:
        prepare_agents.ensure_agent_project_user(PROJECT, PRINCIPAL)
    assert f"--scope {PROJECT}" in str(error.value)
    assert f"--assignee-object-id {PRINCIPAL}" in str(error.value)
    assert f"--role {ROLE_ID}" in str(error.value)


@pytest.mark.parametrize("scope,principal", [
    ("/subscriptions/test", PRINCIPAL),
    (PROJECT, "not-a-principal-id"),
])
def test_a2a_project_role_rejects_broad_scopes_and_invalid_principals_before_azure(monkeypatch, scope, principal):
    monkeypatch.setattr(prepare_agents, "az_json", lambda *args: pytest.fail("unexpected Azure operation"))
    with pytest.raises(ValueError):
        prepare_agents.ensure_agent_project_user(scope, principal)


def test_preparation_uses_configured_name_prefixes_without_replacing_existing_agents(monkeypatch):
    prefixes = {f"FOUNDRY_AGENT_{case}": f"lesson-{case}" for case in ("01", "02", "03", "05", "06")}
    for key, value in prefixes.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("FOUNDRY_REPORT_SKILL_NAME", "report-skill")
    definitions = {}

    def create_agent(*, agent_name, definition):
        definitions[agent_name] = definition
        return SimpleNamespace(name=agent_name, version="1")

    project = SimpleNamespace(
        agents=SimpleNamespace(
            create_version=create_agent, update_details=lambda **kwargs: None,
            get=lambda **kwargs: SimpleNamespace(instance_identity=SimpleNamespace(principal_id="principal")),
        ),
        beta=SimpleNamespace(skills=SimpleNamespace(
            create_from_files=lambda name, **kwargs: SimpleNamespace(name=name, version="2"),
        )),
        connections=SimpleNamespace(get=lambda name: SimpleNamespace(id=f"/connections/{name}")),
        toolboxes=SimpleNamespace(
            create_version=lambda name, **kwargs: SimpleNamespace(name=name, version="1"),
        ),
    )
    monkeypatch.setattr(prepare_agents, "create_connection", lambda *args: None)
    monkeypatch.setattr(prepare_agents, "ensure_agent_project_user", lambda *args: None)
    result = prepare_agents.prepare(project, "model", ["01", "02", "03", "05", "06"],
                                    "unique", "https://project", "/verified-project")
    assert {key: result[key] for key in prefixes} == {key: f"{value}-unique" for key, value in prefixes.items()}
    assert result["FOUNDRY_REPORT_SKILL_NAME"] == "report-skill-unique"
    assert definitions[result["FOUNDRY_AGENT_02"]].skills[0].name == result["FOUNDRY_REPORT_SKILL_NAME"]
    assert not set(prefixes.values()) & definitions.keys()


def test_az_json_retries_transient_ssl_eof_and_fails_immediately_on_non_transient(monkeypatch):
    import subprocess

    attempts = []

    def fake_run(command, **kwargs):
        attempts.append(command)
        if len(attempts) == 1:
            raise subprocess.CalledProcessError(
                1,
                command,
                stderr="ERROR: SSLError(SSLEOFError(8, '[SSL: UNEXPECTED_EOF_WHILE_READING]'))",
            )
        return SimpleNamespace(stdout='{"ok": true}')

    monkeypatch.setattr(prepare_agents.subprocess, "run", fake_run)
    monkeypatch.setattr(prepare_agents.time, "sleep", lambda _: None)

    assert prepare_agents.az_json("account", "show") == {"ok": True}
    assert len(attempts) == 2

    def fake_auth_fail(command, **kwargs):
        raise subprocess.CalledProcessError(1, command, stderr="ERROR: AuthorizationFailed")

    monkeypatch.setattr(prepare_agents.subprocess, "run", fake_auth_fail)
    with pytest.raises(RuntimeError, match="AuthorizationFailed"):
        prepare_agents.az_json("account", "show")
