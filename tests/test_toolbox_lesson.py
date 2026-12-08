import ast
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import UUID, NAMESPACE_URL, uuid4, uuid5

import nbformat
import pytest

from experiments import completed_calls
import workshop_config


NOTEBOOK = workshop_config.ROOT / "notebooks/fundamentals/02b_foundry_toolbox.ipynb"
SETUP_IDS = (
    "toolbox-project-settings",
    "create-independent-toolbox",
    "create-independent-toolbox-agent",
    "authorize-independent-toolbox-agent",
)


def cells_by_id():
    return {cell.id: cell for cell in nbformat.read(NOTEBOOK, 4).cells}


@pytest.mark.parametrize("name_prefix", ["", "preset-tools", None], ids=["blank", "custom", "example"])
def test_toolbox_lesson_creates_and_reuses_its_own_resources_with_no_case_agent(
    tmp_path, monkeypatch, name_prefix,
):
    from azure.ai import projects
    import azure.identity
    import prepare_agents

    endpoint = "https://configured.test/api/projects/p"
    scope = "/subscriptions/test/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/a/projects/p"
    principal = "00000000-0000-0000-0000-000000000123"
    env_file = tmp_path / ".env"
    contents = (workshop_config.ROOT / ".env.example").read_text()
    contents += f"\nFOUNDRY_PROJECT_ENDPOINT={endpoint}\n"
    if name_prefix is not None:
        contents += (f"FOUNDRY_TOOLBOX_NAME={name_prefix}\n"
                     f"FOUNDRY_TOOLBOX_AGENT_NAME={name_prefix + '-agent' if name_prefix else ''}\n")
    env_file.write_text(contents)
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    initial_settings = workshop_config.load_env()
    monkeypatch.chdir(NOTEBOOK.parent)
    mutations, agents, toolboxes, connections, grants = [], {}, {}, {}, []

    def create_toolbox(*, name, tools, **kwargs):
        mutations.append(("toolbox", name))
        value = SimpleNamespace(name=name, version="1", tools=tools)
        toolboxes[name] = value
        return value

    def create_connection(project_id, name, category, target):
        assert project_id == scope and category == "RemoteTool"
        mutations.append(("connection", name))
        connections[name] = SimpleNamespace(name=name, type=category, target=target)

    def create_agent(*, agent_name, definition):
        mutations.append(("agent", agent_name))
        agents[agent_name] = SimpleNamespace(
            name=agent_name,
            versions=SimpleNamespace(latest=SimpleNamespace(version="1", definition=definition)),
            instance_identity=SimpleNamespace(principal_id=principal),
        )
        return SimpleNamespace(name=agent_name, version="1")

    class Project:
        def __init__(self, *, endpoint, **kwargs):
            assert endpoint == "https://configured.test/api/projects/p"
            self.deployments = SimpleNamespace(list=lambda: [
                SimpleNamespace(name="available-model", capabilities={"chat_completion": "true"}),
            ])
            self.toolboxes = SimpleNamespace(
                create_version=create_toolbox,
                get_version=lambda name, version: toolboxes[name],
            )
            self.agents = SimpleNamespace(create_version=create_agent, get=lambda agent_name: agents[agent_name])
            self.connections = SimpleNamespace(get=lambda name: connections[name])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class Credential:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def az_json(*args):
        if args[:3] == ("role", "assignment", "list"):
            assert args[args.index("--scope") + 1] == scope
            return list(grants)
        assert args[:3] == ("role", "assignment", "create")
        assert args[args.index("--scope") + 1] == scope
        assert args[args.index("--assignee-object-id") + 1] == principal
        assert args[args.index("--role") + 1] == "Foundry User"
        mutations.append(("role", principal))
        grants.append({"role": "roleDefinitions/53ca6127-db72-4b80-b1b0-d745d6d5456d", "scope": scope})
        return {}

    monkeypatch.setattr(projects, "AIProjectClient", Project)
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", Credential)
    monkeypatch.setattr(prepare_agents, "resolve_project_id", lambda endpoint: scope)
    monkeypatch.setattr(prepare_agents, "create_connection", create_connection)
    monkeypatch.setattr(prepare_agents, "az_json", az_json)

    notebook = cells_by_id()
    namespace = {}
    exec(compile(notebook["independent-toolbox-setup"].source, "setup", "exec"), namespace)
    for cell_id in SETUP_IDS:
        exec(compile(notebook[cell_id].source, cell_id, "exec"), namespace)
    assert [kind for kind, _ in mutations] == ["toolbox", "connection", "agent", "role"]
    if initial_settings["FOUNDRY_TOOLBOX_NAME"]:
        assert namespace["toolbox_name"].startswith(f"{initial_settings['FOUNDRY_TOOLBOX_NAME']}-")
        assert namespace["toolbox_agent"].startswith(f"{initial_settings['FOUNDRY_TOOLBOX_AGENT_NAME']}-")
    agent = agents[namespace["toolbox_agent"]]
    definition = agent.versions.latest.definition
    assert definition.harness.type == "microsoft_copilot_preview"
    assert definition.model == "available-model"
    assert definition.tools[0].server_url == namespace["toolbox_url"]
    assert len(toolboxes[namespace["toolbox_name"]].tools) == 1
    assert toolboxes[namespace["toolbox_name"]].tools[0].type == "web_search"
    saved = workshop_config.load_env()
    assert saved["FOUNDRY_TOOLBOX_AGENT_NAME"] == agent.name
    assert saved["FOUNDRY_TOOLBOX_VERSION"] == "1"
    assert saved["FOUNDRY_AGENT_05"] == initial_settings["FOUNDRY_AGENT_05"]

    first_mutations = list(mutations)
    for cell_id in SETUP_IDS:
        exec(compile(notebook[cell_id].source, cell_id, "exec"), namespace)
    assert mutations == first_mutations, "Re-running must reuse rather than mutate existing resources"
    definition.model = "unexpected-model"
    with pytest.raises(ValueError, match="模型"):
        exec(compile(notebook["create-independent-toolbox-agent"].source, "reuse", "exec"), namespace)
    assert mutations == first_mutations


def test_partial_toolbox_configuration_stops_before_creating_resources(tmp_path, monkeypatch):
    import prepare_agents

    env_file = tmp_path / ".env"
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://configured.test/api/projects/p\n"
                        "FOUNDRY_TOOLBOX_NAME=incomplete\n")
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    monkeypatch.setattr(prepare_agents, "resolve_project_id", lambda endpoint: pytest.fail("Azure call"))
    monkeypatch.chdir(NOTEBOOK.parent)
    notebook = cells_by_id()
    namespace = {}
    exec(compile(notebook["independent-toolbox-setup"].source, "setup", "exec"), namespace)
    with pytest.raises(ValueError, match="完整"):
        exec(compile(notebook["toolbox-project-settings"].source, "prepare", "exec"), namespace)


def toolbox_verifier():
    cell = cells_by_id()["invoke-independent-toolbox"]
    tree = ast.parse(cell.source)
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef))
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    namespace = {"SERVER_LABEL": "workshop_toolbox", "completed_calls": completed_calls}
    exec(compile(module, "verify_toolbox_turn", "exec"), namespace)
    return namespace["verify_toolbox_turn"]


@pytest.mark.parametrize("scenario", ["text-only", "other-server", "failed-tool", "empty-output", "pending"])
def test_toolbox_lesson_rejects_text_without_successful_matching_tool_execution(scenario):
    call = SimpleNamespace(
        type="mcp_call", status="completed", name="workshop_toolbox___web_search",
        server_label="workshop_toolbox", error=None, output="actual search result",
    )
    turn = SimpleNamespace(pending_approval=False, text="I searched", response=SimpleNamespace(output=[call]))
    if scenario == "text-only":
        turn.response.output = []
    elif scenario == "other-server":
        call.server_label = "other"
        call.name = "other___web_search"
    elif scenario == "failed-tool":
        call.error = "network failed"
    elif scenario == "empty-output":
        call.output = ""
    else:
        turn.pending_approval = True
    with pytest.raises((ValueError, RuntimeError)):
        toolbox_verifier()(turn)


def test_toolbox_lesson_accepts_actual_result_from_its_attached_server():
    call = SimpleNamespace(
        type="mcp_call", status="completed", name="workshop_toolbox___web_search",
        server_label="workshop_toolbox", error=None, output="actual search result",
    )
    turn = SimpleNamespace(pending_approval=False, text="answer", response=SimpleNamespace(output=[call]))
    assert toolbox_verifier()(turn)[0]["output"] == call.output


@pytest.mark.parametrize("new_search", [False, True])
def test_followup_reuses_original_conversation_and_reports_actual_search_count(new_search):
    calls = []
    evidence = [{"tool": "workshop_toolbox___official_web_search", "status": "completed", "output": "result"}]
    tool = SimpleNamespace(type="mcp_call", status="completed", server_label="workshop_toolbox")
    turn = SimpleNamespace(
        pending_approval=False, text="Existing source summary",
        response=SimpleNamespace(output=[tool] if new_search else []),
    )

    def submit(client, conversation, prompt):
        calls.append(conversation)
        return turn

    namespace = {
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(openai=object())),
        "submit_turn": submit, "new_conversation": lambda *args: pytest.fail("new conversation"),
        "toolbox_agent": "agent", "first_conversation": SimpleNamespace(id="original-conversation"),
        "second_conversation": SimpleNamespace(id="independent-conversation"),
        "first_evidence": evidence, "second_evidence": evidence,
        "SERVER_LABEL": "workshop_toolbox", "completed_calls": completed_calls,
        "verify_toolbox_turn": lambda value: evidence,
        "run_record": lambda *args, **kwargs: {"conversation": kwargs["conversation_id"]},
        "RUNS": [], "LESSON": "lesson", "show_record": lambda *args: None,
        "display": lambda *args: None, "Markdown": str, "show_tool_evidence": lambda *args: None,
    }
    source = cells_by_id()["toolbox-followup-same-conversation"].source
    exec(compile(source, "followup", "exec"), namespace)
    assert calls == ["original-conversation"]
    assert namespace["RUNS"] == [{"conversation": "original-conversation"}]
    assert len(namespace["followup_evidence"]) == int(new_search)


def test_two_demo_agents_share_toolbox_but_have_distinct_instructions_and_scoped_roles():
    from azure.ai.projects.models import MCPTool, MicrosoftCopilotHarness, PromptAgentDefinition

    url = "https://configured.test/api/projects/p/toolboxes/shared/versions/1/mcp?api-version=v1"
    scope = "/subscriptions/test/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/a/projects/p"
    agents, grants = {}, []
    connection = SimpleNamespace(name="shared-connection", type="RemoteTool", target=url)

    def create_agent(*, agent_name, definition):
        agents[agent_name] = SimpleNamespace(
            name=agent_name,
            versions=SimpleNamespace(latest=SimpleNamespace(version="1", definition=definition)),
            instance_identity=SimpleNamespace(principal_id=str(uuid4())),
        )
        return SimpleNamespace(name=agent_name, version="1")

    project = SimpleNamespace(
        connections=SimpleNamespace(get=lambda **kwargs: connection),
        agents=SimpleNamespace(create_version=create_agent, get=lambda agent_name: agents[agent_name]),
    )

    def az_json(*args):
        assert args[args.index("--scope") + 1] == scope
        if args[:3] == ("role", "assignment", "list"):
            return []
        assert args[:3] == ("role", "assignment", "create")
        principal = args[args.index("--assignee-object-id") + 1]
        assert principal in {agent.instance_identity.principal_id for agent in agents.values()}
        grants.append(principal)
        return {}

    namespace = {
        "DefaultAzureCredential": lambda: nullcontext(),
        "AIProjectClient": lambda **kwargs: nullcontext(project),
        "endpoint": "https://configured.test/api/projects/p", "project_id": scope,
        "model": "model", "SERVER_LABEL": "workshop_toolbox",
        "MCPTool": MCPTool, "MicrosoftCopilotHarness": MicrosoftCopilotHarness,
        "PromptAgentDefinition": PromptAgentDefinition,
        "UUID": UUID, "NAMESPACE_URL": NAMESPACE_URL, "uuid4": uuid4, "uuid5": uuid5,
        "foundry_user_role": "53ca6127-db72-4b80-b1b0-d745d6d5456d", "az_json": az_json,
        "toolbox_url": url, "connection_name": connection.name, "display": lambda *args: None,
    }
    notebook = cells_by_id()
    for cell_id in ("toolbox-demo-agent-helper", "toolbox-create-shared-agents"):
        exec(compile(notebook[cell_id].source, cell_id, "exec"), namespace)
    created = list(agents.values())
    assert len(created) == len(set(grants)) == 2
    definitions = [agent.versions.latest.definition for agent in created]
    assert definitions[0].instructions != definitions[1].instructions
    assert {definition.model for definition in definitions} == {"model"}
    assert {definition.tools[0].server_url for definition in definitions} == {url}
    assert {definition.tools[0].project_connection_id for definition in definitions} == {connection.name}
    connection.target = "https://different.test/mcp"
    with pytest.raises(ValueError, match="精確指向"):
        namespace["create_toolbox_demo_agent"]("must-not-exist", url, connection.name, "reader")
    assert len(agents) == len(grants) == 2


def test_version_demo_promotes_only_isolated_toolbox_and_checks_real_routing():
    endpoint = "https://configured.test/api/projects/p"
    original_name = "existing-shared-toolbox"
    defaults = {original_name: "7"}
    versions, agents, connections, updates, invocations, agent_updates = {}, {}, {}, [], [], []

    def create_version(*, name, tools, **kwargs):
        version = str(len(versions.setdefault(name, {})) + 1)
        value = SimpleNamespace(name=name, version=version, tools=tools)
        versions[name][version] = value
        defaults.setdefault(name, version)
        return value

    def update(*, name, default_version):
        assert name != original_name and name.startswith("foundry-toolbox-version-lab-")
        assert default_version in versions[name]
        updates.append((name, default_version))
        defaults[name] = default_version

    def create_connection(scope, name, category, target):
        assert category == "RemoteTool"
        connections[name] = target

    def create_agent(name, server_url, connection_name, audience):
        assert connections[connection_name] == server_url
        info = {"agent": name, "agent_version": "1", "toolbox_url": server_url}
        agents[name] = info
        return info

    def get_agent(*, agent_name):
        info = agents[agent_name]
        return SimpleNamespace(versions=SimpleNamespace(latest=SimpleNamespace(
            version=info["agent_version"],
            definition=SimpleNamespace(
                tools=[SimpleNamespace(server_url=info["toolbox_url"])],
                instructions=info.get("instructions", "Original reader instructions"),
            ),
        )))

    def create_agent_version(*, agent_name, definition):
        info = agents[agent_name]
        assert definition.tools[0].server_url == info["toolbox_url"]
        info["instructions"] = definition.instructions
        info["agent_version"] = str(int(info["agent_version"]) + 1)
        agent_updates.append(agent_name)
        return SimpleNamespace(name=agent_name, version=info["agent_version"])

    def submit(client, conversation, prompt):
        url = agents[client.agent]["toolbox_url"]
        parts = url.split("/toolboxes/", 1)[1].split("/")
        name = parts[0]
        version = parts[2] if parts[1] == "versions" else defaults[name]
        actual_tool = versions[name][version].tools[0].name
        invocations.append((client.agent, conversation, actual_tool))
        call = SimpleNamespace(
            type="mcp_call", status="completed", server_label="workshop_toolbox",
            name=f"workshop_toolbox___{actual_tool}", error=None, output="Actual search result",
        )
        return SimpleNamespace(
            pending_approval=False, text="Official source answer",
            response=SimpleNamespace(id=f"response-{len(invocations)}", output=[call]),
        )

    project = SimpleNamespace(
        toolboxes=SimpleNamespace(
            get=lambda name: SimpleNamespace(default_version=defaults[name]),
            create_version=create_version, update=update,
        ),
        agents=SimpleNamespace(get=get_agent, create_version=create_agent_version),
    )
    namespace = {
        "DefaultAzureCredential": lambda: nullcontext(),
        "AIProjectClient": lambda **kwargs: nullcontext(project),
        "endpoint": endpoint, "toolbox_name": original_name, "project_id": "/verified/project",
        "WebSearchToolboxTool": lambda **kwargs: SimpleNamespace(**kwargs), "uuid4": uuid4,
        "create_connection": create_connection, "create_toolbox_demo_agent": create_agent,
        "connect": lambda **kwargs: nullcontext(SimpleNamespace(openai=SimpleNamespace(agent=kwargs["agent_name"]))),
        "new_conversation": lambda *args: SimpleNamespace(id="conversation-" + uuid4().hex),
        "submit_turn": submit, "run_record": lambda *args, **kwargs: kwargs,
        "RUNS": [], "LESSON": "lesson", "SERVER_LABEL": "workshop_toolbox",
        "verify_toolbox_turn": toolbox_verifier(),
        "show_record": lambda *args: None, "display": lambda *args: None,
        "Markdown": str, "show_tool_evidence": lambda *args: None,
    }
    notebook = cells_by_id()
    for cell_id in (
        "toolbox-demo-query-helper", "toolbox-create-isolated-versions",
        "toolbox-create-routing-agents", "toolbox-query-before-promotion",
        "toolbox-promote-isolated-default", "toolbox-refresh-consumer-contract",
        "toolbox-query-after-promotion",
    ):
        exec(compile(notebook[cell_id].source, cell_id, "exec"), namespace)
    assert [item[2] for item in invocations] == [
        "version_search_v1", "version_search_v1", "version_search_v1", "version_search_v2",
    ]
    assert len({item[1] for item in invocations}) == 4
    assert updates == [(namespace["version_lab_name"], namespace["version_two_id"])]
    assert defaults[original_name] == "7"
    assert len(agents) == 2
    assert namespace["pinned_agent"]["agent_version"] == "1"
    assert namespace["consumer_agent"]["agent_version"] == "2"
    assert agent_updates == [namespace["consumer_agent"]["agent"]]
    exec(compile(notebook["toolbox-refresh-consumer-contract"].source, "refresh-again", "exec"), namespace)
    assert len(agent_updates) == 1, "The same contract must not create another Agent version"
    namespace["version_lab_name"] = original_name
    with pytest.raises(ValueError, match="獨立教學"):
        exec(compile(notebook["toolbox-promote-isolated-default"].source, "guard", "exec"), namespace)
    assert len(updates) == 1
    with pytest.raises(ValueError, match="預期版本"):
        namespace["query_toolbox_demo"](namespace["consumer_agent"], "wrong-version", "version_search_v1")
