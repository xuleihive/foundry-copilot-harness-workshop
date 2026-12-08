from types import SimpleNamespace

import nbformat
import pytest

import workshop_config


NOTEBOOK = workshop_config.ROOT / "notebooks/use_cases/04_mcp_product_lookup.ipynb"
ENDPOINT = "https://configured.test/api/projects/p"
TARGET = "https://catalog.example.azurecontainerapps.io/mcp"


def cells():
    return {cell.id: cell for cell in nbformat.read(NOTEBOOK, 4).cells}


@pytest.fixture
def cloud_project(tmp_path, monkeypatch):
    from azure.ai import projects
    from azure.ai.projects.models import MCPTool, MicrosoftCopilotHarness, PromptAgentDefinition
    from azure.core.exceptions import ResourceNotFoundError
    import azure.identity

    env_file = tmp_path / ".env"
    monkeypatch.setattr(workshop_config, "ENV_FILE", env_file)
    monkeypatch.chdir(NOTEBOOK.parent)
    state = SimpleNamespace(agents={}, order=[], connections={}, created=[], env_file=env_file)

    def write_env(extra=""):
        env_file.write_text(
            f"FOUNDRY_PROJECT_ENDPOINT={ENDPOINT}\nFOUNDRY_MODEL_DEPLOYMENT=model\n" + extra,
            encoding="utf-8",
        )

    def add_connection(name="catalog", target=TARGET):
        state.connections[name] = SimpleNamespace(
            name=name, type="RemoteTool", target=target,
            credentials=SimpleNamespace(type="AgenticIdentityToken"),
        )

    def add_agent(name, *, connection="catalog", approval="always"):
        definition = PromptAgentDefinition(
            model="model", harness=MicrosoftCopilotHarness(),
            tools=[MCPTool(server_label="product_catalog", server_url=state.connections[connection].target,
                           project_connection_id=connection, require_approval=approval,
                           allowed_tools=["lookup_product_spec"])],
        )
        value = SimpleNamespace(
            name=name, state="enabled",
            versions=SimpleNamespace(latest=SimpleNamespace(status="active", version="1", definition=definition)),
            instance_identity=SimpleNamespace(client_id="known-catalog-identity"),
        )
        state.agents[name] = value
        state.order.append(name)
        return value

    def get_agent(*, agent_name):
        if agent_name not in state.agents:
            raise ResourceNotFoundError("Not found")
        return state.agents[agent_name]

    def list_agents(**kwargs):
        assert kwargs == {"kind": "prompt", "order": "desc", "limit": 100}
        return [state.agents[name] for name in state.order]

    def create_agent(*, agent_name, definition):
        state.created.append(agent_name)
        state.agents[agent_name] = SimpleNamespace(
            name=agent_name, state="enabled",
            versions=SimpleNamespace(latest=SimpleNamespace(status="active", version="1", definition=definition)),
            instance_identity=SimpleNamespace(client_id="new-catalog-identity"),
        )
        return SimpleNamespace(name=agent_name, version="1")

    class Project:
        def __init__(self, *, endpoint, **kwargs):
            assert endpoint == ENDPOINT
            self.agents = SimpleNamespace(get=get_agent, list=list_agents, create_version=create_agent)
            self.connections = SimpleNamespace(get=lambda name: state.connections[name])
            self.deployments = SimpleNamespace(list=lambda: [
                SimpleNamespace(name="model", capabilities={"chat_completion": "true"}),
            ])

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
    state.write_env, state.add_connection, state.add_agent, state.Project = write_env, add_connection, add_agent, Project
    write_env()
    add_connection()
    return state


def initialized_namespace():
    namespace = {}
    source = next(cell.source for cell in cells().values() if cell.cell_type == "code")
    exec(compile(source, "setup", "exec"), namespace)
    return namespace


def prepare(namespace):
    notebook = cells()
    for key in ("product-mcp-discover", "product-mcp-select-agent",
                "product-mcp-configure-tool", "product-mcp-bind-agent"):
        exec(compile(notebook[key].source, key, "exec"), namespace)


def test_empty_agent_settings_recover_an_existing_authorized_catalog_agent_before_preflight(cloud_project):
    cloud_project.add_agent("newer-catalog-agent")
    cloud_project.add_agent("older-catalog-agent")
    namespace = initialized_namespace()
    prepare(namespace)
    assert cloud_project.created == []
    assert namespace["agent"] == "newer-catalog-agent"
    saved = workshop_config.load_env()
    assert saved["FOUNDRY_AGENT_04"] == "newer-catalog-agent"
    assert saved["FOUNDRY_MCP_CONNECTION"] == "catalog"
    assert saved["FOUNDRY_AGENT_NAME"] == ""

    checked = []
    namespace["preflight"] = lambda case, **kwargs: checked.append((case, workshop_config.load_env()["FOUNDRY_AGENT_04"]))
    exec(compile(cells()["product-mcp-preflight"].source, "preflight", "exec"), namespace)
    assert checked == [("04", "newer-catalog-agent")]


def test_existing_connection_can_create_a_missing_harness_agent(cloud_project):
    cloud_project.write_env("FOUNDRY_MCP_CONNECTION=catalog\nFOUNDRY_AGENT_04=my-product-agent\n")
    namespace = initialized_namespace()
    prepare(namespace)
    assert len(cloud_project.created) == 1
    assert cloud_project.created[0].startswith("my-product-agent-")
    agent = cloud_project.agents[namespace["agent"]]
    definition = agent.versions.latest.definition
    assert definition.harness.type == "microsoft_copilot_preview"
    assert definition.tools[0].allowed_tools == ["lookup_product_spec"]
    assert definition.tools[0].require_approval == "always"
    assert definition.tools[0].project_connection_id == "catalog"


def test_different_catalog_destinations_require_an_explicit_connection(cloud_project):
    cloud_project.add_connection("another", "https://other.example.azurecontainerapps.io/mcp")
    cloud_project.add_agent("first", connection="catalog")
    cloud_project.add_agent("second", connection="another")
    namespace = initialized_namespace()
    with pytest.raises(ValueError, match="多個不同"):
        prepare(namespace)
    assert not cloud_project.created
    assert workshop_config.load_env()["FOUNDRY_AGENT_04"] == ""


def test_explicit_misconfigured_agent_is_not_replaced_or_silently_adopted(cloud_project):
    cloud_project.add_agent("unsafe", approval="never")
    cloud_project.add_agent("safe")
    cloud_project.write_env("FOUNDRY_AGENT_04=unsafe\n")
    namespace = initialized_namespace()
    with pytest.raises(ValueError, match="審批|批准"):
        prepare(namespace)
    assert not cloud_project.created
    assert workshop_config.load_env()["FOUNDRY_AGENT_04"] == "unsafe"


def test_missing_cloud_service_has_actionable_deployment_error_not_a_fake_local_result(cloud_project):
    namespace = initialized_namespace()
    with pytest.raises(RuntimeError, match="部署到雲端") as error:
        prepare(namespace)
    assert "FOUNDRY_MCP_CONNECTION" in str(error.value)
    assert not cloud_project.created
    assert workshop_config.load_env()["FOUNDRY_AGENT_04"] == ""


def test_connection_to_host_local_or_insecure_server_is_rejected_before_agent_creation(cloud_project):
    cloud_project.connections["catalog"].target = "http://localhost:8000/mcp"
    cloud_project.write_env("FOUNDRY_MCP_CONNECTION=catalog\n")
    namespace = initialized_namespace()
    with pytest.raises(ValueError, match="雲端 HTTPS"):
        prepare(namespace)
    assert not cloud_project.created


def test_explicit_connection_selects_only_its_matching_existing_catalog_agent(cloud_project):
    cloud_project.add_connection("another", "https://other.example.azurecontainerapps.io/mcp")
    cloud_project.add_agent("first", connection="catalog")
    cloud_project.add_agent("second", connection="another")
    cloud_project.write_env("FOUNDRY_MCP_CONNECTION=another\n")
    namespace = initialized_namespace()
    prepare(namespace)
    assert namespace["agent"] == "second" and not cloud_project.created
    assert workshop_config.load_env()["FOUNDRY_MCP_CONNECTION"] == "another"


def test_allowed_tools_and_per_call_approval_are_shown_as_different_controls(cloud_project):
    from contextlib import nullcontext

    cloud_project.add_agent("catalog-agent")
    namespace = initialized_namespace()
    prepare(namespace)
    shown = []
    namespace["connect"] = lambda **kwargs: nullcontext(SimpleNamespace(project=cloud_project.Project(endpoint=ENDPOINT)))
    namespace["display"] = shown.append
    exec(compile(cells()["105e1b79"].source, "readable-controls", "exec"), namespace)
    rows = shown[0]
    assert rows[1]["目前值"] == ["lookup_product_spec"]
    assert rows[1]["意思"] == "只准查詢產品規格"
    assert rows[2]["目前值"] == "always"
    assert "你決定" in rows[2]["意思"]


def test_mcp_tool_is_a_visible_configuration_and_reuse_does_not_republish(cloud_project):
    cloud_project.add_agent("catalog-agent")
    namespace = initialized_namespace()
    notebook = cells()
    for key in ("product-mcp-discover", "product-mcp-select-agent", "product-mcp-configure-tool"):
        exec(compile(notebook[key].source, key, "exec"), namespace)
    desired = namespace["product_mcp_tool"]
    assert desired.server_url == TARGET
    assert desired.project_connection_id == "catalog"
    assert desired.allowed_tools == ["lookup_product_spec"]
    assert desired.require_approval == "always"
    assert not cloud_project.created
    assert workshop_config.load_env()["FOUNDRY_AGENT_04"] == ""

    exec(compile(notebook["product-mcp-bind-agent"].source, "bind", "exec"), namespace)
    assert not cloud_project.created
    assert namespace["agent"] == "catalog-agent"


def test_editing_desired_mcp_configuration_does_not_overwrite_existing_agent(cloud_project):
    cloud_project.add_agent("catalog-agent")
    namespace = initialized_namespace()
    notebook = cells()
    for key in ("product-mcp-discover", "product-mcp-select-agent", "product-mcp-configure-tool"):
        exec(compile(notebook[key].source, key, "exec"), namespace)
    namespace["product_mcp_tool"].server_label = "edited-label"
    with pytest.raises(ValueError, match="server_label"):
        exec(compile(notebook["product-mcp-bind-agent"].source, "bind", "exec"), namespace)
    assert not cloud_project.created
    assert workshop_config.load_env()["FOUNDRY_AGENT_04"] == ""
