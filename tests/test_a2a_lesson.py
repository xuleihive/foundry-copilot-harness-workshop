from contextlib import contextmanager, nullcontext
from types import SimpleNamespace

import nbformat
import pytest
from azure.core.exceptions import ClientAuthenticationError, HttpResponseError

import workshop_config


NOTEBOOK = workshop_config.ROOT / "notebooks/fundamentals/05_a2a_delegation.ipynb"
PLAN_STEPS = (
    "a2a-project-session", "a2a-plan-resources", "a2a-select-model",
    "a2a-check-toolbox", "a2a-check-target", "a2a-save-plan",
)
STEPS = (*PLAN_STEPS, "a2a-create-reviewer", "a2a-create-toolbox", "a2a-create-main")


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    from azure.ai import projects
    from azure.core.exceptions import ResourceNotFoundError
    import azure.identity
    import prepare_agents

    endpoint = "https://configured.test/api/projects/p"
    scope = "/subscriptions/test/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/a/projects/p"
    principal = "00000000-0000-0000-0000-000000000123"
    env_file = tmp_path / ".env"
    env_file.write_text(f"FOUNDRY_PROJECT_ENDPOINT={endpoint}\n")
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    monkeypatch.chdir(NOTEBOOK.parent)
    agents, toolboxes, connections, grants, mutations = {}, {}, {}, [], []

    def get(store, name):
        if name not in store:
            raise ResourceNotFoundError("Resource not found")
        return store[name]

    def create_agent(*, agent_name, definition):
        assert agent_name not in agents, "Do not create another version when resuming"
        mutations.append(("agent", agent_name))
        value = SimpleNamespace(
            name=agent_name, state="enabled", agent_card=None, agent_endpoint=None,
            instance_identity=SimpleNamespace(principal_id=principal),
            versions=SimpleNamespace(latest=SimpleNamespace(version="1", definition=definition)),
        )
        agents[agent_name] = value
        return value

    def update_agent(*, agent_name, agent_endpoint, agent_card):
        mutations.append(("card", agent_name))
        agents[agent_name].agent_endpoint = agent_endpoint
        agents[agent_name].agent_card = agent_card
        return agents[agent_name]

    def create_toolbox(*, name, tools, **kwargs):
        assert name not in toolboxes
        mutations.append(("toolbox", name))
        value = SimpleNamespace(name=name, version="1", default_version="1", tools=tools)
        toolboxes[name] = value
        return value

    def connection(project_id, name, category, target):
        assert project_id == scope and name not in connections
        mutations.append(("connection", name))
        connections[name] = SimpleNamespace(name=name, id=f"{scope}/connections/{name}",
                                           type=category, target=target)

    def az_json(*args):
        assert args[args.index("--scope") + 1] == scope
        if args[:3] == ("role", "assignment", "list"):
            return list(grants)
        assert args[:3] == ("role", "assignment", "create")
        assert args[args.index("--assignee-object-id") + 1] == principal
        role = args[args.index("--role") + 1]
        mutations.append(("role", principal))
        grants.append({"role": f"/roleDefinitions/{role}", "scope": scope, "condition": None})
        return {"roleDefinitionId": f"/roleDefinitions/{role}", "scope": scope, "principalId": principal}

    class Project:
        def __init__(self, *, endpoint, **kwargs):
            assert endpoint == "https://configured.test/api/projects/p"
            self.deployments = SimpleNamespace(list=lambda: [
                SimpleNamespace(name="available-model", capabilities={"chat_completion": "true"}),
            ])
            self.agents = SimpleNamespace(
                get=lambda agent_name: get(agents, agent_name),
                create_version=create_agent, update_details=update_agent,
            )
            self.connections = SimpleNamespace(get=lambda name: get(connections, name))
            self.toolboxes = SimpleNamespace(
                get=lambda name: get(toolboxes, name),
                get_version=lambda name, version: get(toolboxes, name),
                create_version=create_toolbox,
            )

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(projects, "AIProjectClient", Project)
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", lambda: nullcontext())
    monkeypatch.setattr(prepare_agents, "resolve_project_id", lambda endpoint: scope)
    monkeypatch.setattr(prepare_agents, "create_connection", connection)
    monkeypatch.setattr(prepare_agents, "az_json", az_json)
    cells = {cell.id: cell for cell in nbformat.read(NOTEBOOK, 4).cells}
    namespace = {}
    exec(compile(cells["a2a-onboarding-setup"].source, "setup", "exec"), namespace)

    def run(*ids):
        for cell_id in ids:
            exec(compile(cells[cell_id].source, cell_id, "exec"), namespace)

    return SimpleNamespace(
        run=run, namespace=namespace, agents=agents, toolboxes=toolboxes,
        connections=connections, mutations=mutations, scope=scope,
    )


def test_endpoint_only_bootstrap_resumes_partial_creation_and_reuses_complete_chain(lesson):
    lesson.run(*STEPS[:-1])
    assert len(lesson.agents) == 1
    assert len(lesson.connections) == 2
    partial = list(lesson.mutations)
    lesson.run(*STEPS)
    assert lesson.mutations[:len(partial)] == partial
    assert [kind for kind, _ in lesson.mutations] == [
        "agent", "card", "connection", "toolbox", "connection", "agent", "role",
    ]
    state = lesson.namespace
    main = lesson.agents[state["agent"]]
    reviewer = lesson.agents[state["reviewer_name"]]
    assert main.versions.latest.definition.harness.type == "microsoft_copilot_preview"
    assert main.versions.latest.definition.tools[0].server_url == state["toolbox_url"]
    assert reviewer.versions.latest.definition.harness is None
    assert reviewer.agent_endpoint.protocol_configuration.a2a is not None
    saved = workshop_config.load_env()
    assert saved["FOUNDRY_AGENT_05"] == main.name
    assert saved["FOUNDRY_MODEL_DEPLOYMENT"] == ""
    complete = list(lesson.mutations)
    lesson.run(*STEPS)
    assert lesson.mutations == complete


def test_existing_a2a_card_url_is_rejected_without_overwriting_resources(lesson):
    lesson.run(*STEPS)
    connection = lesson.connections[lesson.namespace["a2a_connection_name"]]
    connection.target += "/agentCard/v1.0"
    before = list(lesson.mutations)
    with pytest.raises(ValueError, match="A2A base path"):
        lesson.run(*PLAN_STEPS)
    assert lesson.mutations == before


def test_existing_connection_target_conflict_stops_without_overwrite(lesson):
    lesson.run(*STEPS[:-1])
    connection = lesson.connections[lesson.namespace["toolbox_connection_name"]]
    connection.target = "https://other.test/mcp"
    before = list(lesson.mutations)
    with pytest.raises(ValueError, match="型別／目標不符"):
        lesson.run("a2a-create-toolbox")
    assert lesson.mutations == before


@pytest.mark.parametrize("cell_id, status, expected, message", [
    ("a2a-select-model", None, RuntimeError, "Entra"),
    ("a2a-check-toolbox", 401, PermissionError, "讀取被拒"),
    ("a2a-check-target", 403, PermissionError, "讀取被拒"),
    ("a2a-check-target", 500, HttpResponseError, "upstream"),
])
def test_preparation_read_errors_keep_context_and_close_project(lesson, cell_id, status, expected, message):
    lesson.run(*STEPS)
    lesson.run(*PLAN_STEPS[:PLAN_STEPS.index(cell_id)])
    failure = ClientAuthenticationError("upstream") if status is None else HttpResponseError("upstream")
    failure.status_code = status
    closed = []

    def fail(*args, **kwargs):
        raise failure

    @contextmanager
    def failing_project(**kwargs):
        try:
            yield SimpleNamespace(
                agents=SimpleNamespace(get=fail),
                toolboxes=SimpleNamespace(get_version=fail),
                connections=SimpleNamespace(get=fail),
            )
        finally:
            closed.append(True)

    lesson.namespace["AIProjectClient"] = failing_project
    before = list(lesson.mutations)
    with pytest.raises(expected, match=message) as caught:
        lesson.run(cell_id)
    assert closed == [True]
    assert lesson.mutations == before
    if expected is HttpResponseError:
        assert caught.value is failure
    else:
        assert caught.value.__cause__ is failure


@pytest.mark.parametrize("failure", ["connection", "target"])
def test_incomplete_delegation_is_reported_without_quote_retries(lesson, failure):
    class ConnectionFailure(Exception):
        pass

    calls, closed = [], []
    client = SimpleNamespace(project=object(), openai=object(), close=lambda: closed.append(True))

    def conversation(*args):
        if failure == "connection":
            raise ConnectionFailure("TLS timeout")
        return SimpleNamespace(id="conversation")

    def submit(*args):
        calls.append(args)
        return SimpleNamespace(response=object(), text='{"issues":[]}', pending_approval=False)

    def missing_evidence(*args):
        raise ValueError("No completed downstream task")

    state = lesson.namespace
    state.update({
        "agent": "main", "review_rule": "rule", "connect": lambda **kwargs: client,
        "new_conversation": conversation, "submit_turn": submit,
        "APIConnectionError": ConnectionFailure, "record_turn": lambda *args: None,
        "a2a_review_evidence": missing_evidence,
    })
    lesson.run("a2a-delegate-functions")
    with pytest.raises(RuntimeError, match="未完成審查"):
        state["delegate"]("synthetic text", (), "test")
    assert len(calls) == (0 if failure == "connection" else 1)
    assert closed == [True]
