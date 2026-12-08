import shlex
import nbformat
import pytest

import prepare_agents
from workshop_config import ROOT


NOTEBOOK = ROOT / "notebooks/fundamentals/02a_harness_tools.ipynb"
PRINCIPAL = "00000000-0000-0000-0000-000000000123"
SCOPE = "/subscriptions/test/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/a/projects/p"
ROLE_ID = "53ca6127-db72-4b80-b1b0-d745d6d5456d"


def role_cells():
    return {cell.id: cell for cell in nbformat.read(NOTEBOOK, 4).cells if cell.cell_type == "code"}


def prepared_namespace(monkeypatch):
    observed = []
    monkeypatch.setattr(prepare_agents, "resolve_project_id", lambda endpoint: SCOPE)
    monkeypatch.setattr(prepare_agents, "az_json", lambda *args: pytest.fail("Preparation must not assign roles"))
    namespace = {
        "agent": "student-agent", "file_return_principal": PRINCIPAL,
        "require_setting": lambda name: "https://configured.test/api/projects/p",
        "display": observed.append,
    }
    cell = role_cells()["prepare-file-return-role"]
    exec(compile(cell.source, cell.id, "exec"), namespace)
    return namespace, observed


def test_role_setup_generates_copyable_commands_for_the_actual_agent_and_project(monkeypatch, capsys):
    namespace, shown = prepared_namespace(monkeypatch)
    assert shown[0]["Agent principal ID"] == PRINCIPAL
    assert shown[0]["Project ARM scope"] == SCOPE
    commands = [shlex.split(line) for line in capsys.readouterr().out.splitlines() if line.startswith("az ")]
    assert len(commands) == 2
    assert commands[0] == ["az", *namespace["file_role_create_args"]]
    assert commands[1] == ["az", *namespace["file_role_query_args"], "--output", "table"]
    create = commands[0]
    assert create[create.index("--assignee-object-id") + 1] == PRINCIPAL
    assert create[create.index("--assignee-principal-type") + 1] == "ServicePrincipal"
    assert create[create.index("--scope") + 1] == SCOPE
    assert create[create.index("--role") + 1] == ROLE_ID


def test_default_role_assignment_cell_never_reads_or_mutates_azure(monkeypatch, capsys):
    monkeypatch.setattr(prepare_agents, "az_json", lambda *args: pytest.fail("Unexpected Azure operation"))
    cell = role_cells()["assign-file-return-role"]
    exec(compile(cell.source, cell.id, "exec"), {})
    assert "未修改權限" in capsys.readouterr().out


@pytest.mark.parametrize("existing", [False, True])
def test_explicit_role_assignment_is_scoped_and_does_not_duplicate(existing, monkeypatch):
    namespace, _ = prepared_namespace(monkeypatch)
    calls = []

    def az_json(*args):
        calls.append(args)
        if args[:3] == ("role", "assignment", "list"):
            return [{"role": "roleDefinitions/" + ROLE_ID, "scope": SCOPE, "condition": None}] if existing else []
        assert args == tuple(namespace["file_role_create_args"])
        return {"principalId": PRINCIPAL, "scope": SCOPE, "roleDefinitionId": "roleDefinitions/" + ROLE_ID}

    namespace["az_json"] = az_json
    cell = role_cells()["assign-file-return-role"]
    source = cell.source.replace("ASSIGN_AGENT_FILE_ROLE = False", "ASSIGN_AGENT_FILE_ROLE = True", 1)
    exec(compile(source, cell.id, "exec"), namespace)
    assert [args[2] for args in calls] == (["list"] if existing else ["list", "create"])


def test_conditional_role_is_not_overwritten_or_broadened(monkeypatch):
    namespace, _ = prepared_namespace(monkeypatch)
    calls = []

    def az_json(*args):
        calls.append(args)
        assert args[:3] == ("role", "assignment", "list")
        return [{"role": "roleDefinitions/" + ROLE_ID, "scope": SCOPE, "condition": "restricted"}]

    namespace["az_json"] = az_json
    cell = role_cells()["assign-file-return-role"]
    source = cell.source.replace("ASSIGN_AGENT_FILE_ROLE = False", "ASSIGN_AGENT_FILE_ROLE = True", 1)
    with pytest.raises(PermissionError, match="條件"):
        exec(compile(source, cell.id, "exec"), namespace)
    assert len(calls) == 1


def test_role_assignment_result_must_match_the_requested_identity(monkeypatch):
    namespace, _ = prepared_namespace(monkeypatch)
    namespace["az_json"] = lambda *args: [] if args[2] == "list" else {
        "principalId": "wrong-principal", "scope": SCOPE, "roleDefinitionId": "roleDefinitions/" + ROLE_ID,
    }
    cell = role_cells()["assign-file-return-role"]
    source = cell.source.replace("ASSIGN_AGENT_FILE_ROLE = False", "ASSIGN_AGENT_FILE_ROLE = True", 1)
    with pytest.raises(RuntimeError, match="不符"):
        exec(compile(source, cell.id, "exec"), namespace)


@pytest.mark.parametrize("records, error", [
    ([], "未找到"),
    ([{"role": "roleDefinitions/" + ROLE_ID, "scope": SCOPE, "condition": "restricted"}], "條件"),
])
def test_read_only_verification_stops_before_upload_when_configuration_is_not_confirmed(records, error, monkeypatch):
    namespace, _ = prepared_namespace(monkeypatch)
    namespace["az_json"] = lambda *args: records
    cell = role_cells()["verify-file-return-role"]
    with pytest.raises(PermissionError, match=error):
        exec(compile(cell.source, cell.id, "exec"), namespace)


def test_role_record_verification_does_not_claim_runtime_access_is_effective(monkeypatch, capsys):
    namespace, _ = prepared_namespace(monkeypatch)
    namespace["az_json"] = lambda *args: [
        {"role": "roleDefinitions/" + ROLE_ID, "scope": SCOPE, "condition": None},
    ]
    capsys.readouterr()
    cell = role_cells()["verify-file-return-role"]
    exec(compile(cell.source, cell.id, "exec"), namespace)
    assert "實際檔案回傳能力仍需由下一格上傳及下載驗證" in capsys.readouterr().out
