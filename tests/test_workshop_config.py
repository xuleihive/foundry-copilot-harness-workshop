import os

from dotenv import dotenv_values
import pytest

import workshop_config
from live_client import connect
from workshop_runtime import agent_name_for


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(workshop_config, "ENV_FILE", path)
    for name in workshop_config.SETTING_NAMES:
        monkeypatch.setenv(name, "")
    return path


def test_missing_file_cannot_use_inherited_endpoint_or_agent(env_file, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://inherited.test/api/projects/other")
    monkeypatch.setenv("FOUNDRY_AGENT_NAME", "hidden-agent")
    with pytest.raises(FileNotFoundError, match=r"\.env"):
        connect(agent_name="hidden-agent")
    with pytest.raises(FileNotFoundError, match=r"\.env"):
        agent_name_for("01")


def test_env_file_overrides_process_and_removes_stale_optional_settings(env_file, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://inherited.test/api/projects/other")
    monkeypatch.setenv("FOUNDRY_AGENT_NAME", "hidden-agent")
    env_file.write_text(
        "FOUNDRY_PROJECT_ENDPOINT=https://file.test/api/projects/workshop/\nFOUNDRY_AGENT_01=visible-agent\n",
    )
    settings = workshop_config.load_env()
    assert settings["FOUNDRY_PROJECT_ENDPOINT"] == "https://file.test/api/projects/workshop"
    assert os.environ["FOUNDRY_AGENT_NAME"] == ""
    assert agent_name_for("01") == "visible-agent"
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://file.test/api/projects/workshop\n")
    with pytest.raises(ValueError, match="FOUNDRY_AGENT_01"):
        agent_name_for("01")
    assert os.environ["FOUNDRY_AGENT_01"] == ""


def test_generated_resource_settings_are_written_to_the_same_env_file(env_file):
    env_file.write_text(
        "# Keep this comment\nFOUNDRY_PROJECT_ENDPOINT=https://file.test/api/projects/workshop\n",
    )
    workshop_config.save_settings({"FOUNDRY_AGENT_01": "new-agent"})
    assert dotenv_values(env_file)["FOUNDRY_AGENT_01"] == "new-agent"
    assert "# Keep this comment" in env_file.read_text()
    assert agent_name_for("01") == "new-agent"


def test_missing_required_file_value_is_not_filled_by_process(env_file, monkeypatch):
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://file.test/api/projects/workshop\n")
    monkeypatch.setenv("FOUNDRY_MODEL_DEPLOYMENT", "hidden-model")
    with pytest.raises(ValueError, match="FOUNDRY_MODEL_DEPLOYMENT"):
        workshop_config.require_setting("FOUNDRY_MODEL_DEPLOYMENT")


def test_local_env_selects_cli_without_probing_managed_identity(env_file, monkeypatch):
    from azure.identity import DefaultAzureCredential

    monkeypatch.setenv("AZURE_TOKEN_CREDENTIALS", "ManagedIdentityCredential")
    env_file.write_text(
        "FOUNDRY_PROJECT_ENDPOINT=https://file.test/api/projects/workshop\n"
        "AZURE_TOKEN_CREDENTIALS=AzureCliCredential\n"
    )
    workshop_config.load_env()
    with DefaultAzureCredential() as credential:
        assert [type(provider).__name__ for provider in credential.credentials] == ["AzureCliCredential"]


@pytest.mark.parametrize("endpoint", [
    "", "http://file.test/project", "https://user:password@file.test/project",
    "https://file.test/project?token=example", "https://file.test/project#fragment",
])
def test_endpoint_is_checked_before_network_access(env_file, endpoint):
    env_file.write_text(f"FOUNDRY_PROJECT_ENDPOINT={endpoint}\n")
    with pytest.raises(ValueError, match="FOUNDRY_PROJECT_ENDPOINT"):
        workshop_config.load_env()


def test_writer_rejects_unknown_and_multiline_settings_without_changing_file(env_file):
    env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://file.test/api/projects/workshop\n")
    before = env_file.read_bytes()
    for values in ({"UNSUPPORTED_KEY": "value"}, {"FOUNDRY_AGENT_01": "agent\nEXTRA=value"}):
        with pytest.raises(ValueError, match="非秘密"):
            workshop_config.save_settings(values)
        assert env_file.read_bytes() == before
