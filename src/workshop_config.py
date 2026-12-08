"""Load all workshop settings from the project's local .env file."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
SETTING_NAMES = (
    "AZURE_TOKEN_CREDENTIALS",
    "FOUNDRY_PROJECT_ENDPOINT",
    "FOUNDRY_MODEL_DEPLOYMENT",
    "FOUNDRY_AGENT_NAME",
    *(f"FOUNDRY_AGENT_{index:02}" for index in range(1, 7)),
    "FOUNDRY_REPORT_SKILL_NAME",
    "FOUNDRY_REPORT_SKILL_VERSION",
    "FOUNDRY_MCP_CONNECTION",
    "FOUNDRY_MCP_LEARN_AGENT_NAME",
    "FOUNDRY_TOOLBOX_NAME",
    "FOUNDRY_TOOLBOX_VERSION",
    "FOUNDRY_TOOLBOX_AGENT_NAME",
    "FOUNDRY_CLOUD_AGENT_NAME",
    "FOUNDRY_CLOUD_SKILL_NAME",
    "FOUNDRY_CLOUD_SKILL_VERSION",
    "FOUNDRY_CLOUD_BUNDLE_FINGERPRINT",
)


def _validate_endpoint(endpoint: str) -> None:
    parsed = urlsplit(endpoint)
    invalid = (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    )
    if invalid:
        raise ValueError(f"{ENV_FILE} 的 FOUNDRY_PROJECT_ENDPOINT 必須是不含憑證的 HTTPS Project Endpoint")


def load_env() -> dict[str, str]:
    """Read the fixed .env path; never fall back to inherited workshop settings."""
    if not ENV_FILE.is_file():
        raise FileNotFoundError(f"缺少 {ENV_FILE}；請先複製 .env.example 為 .env 並填入設定")

    values = dotenv_values(ENV_FILE, interpolate=False)
    settings = {name: (values.get(name) or "").strip() for name in SETTING_NAMES}

    endpoint = settings["FOUNDRY_PROJECT_ENDPOINT"]
    if not endpoint:
        raise ValueError(f"請在 {ENV_FILE} 填入 FOUNDRY_PROJECT_ENDPOINT")

    _validate_endpoint(endpoint)
    settings["FOUNDRY_PROJECT_ENDPOINT"] = endpoint.rstrip("/")

    for name, value in settings.items():
        os.environ[name] = value

    return settings


def require_setting(name: str) -> str:
    if name not in SETTING_NAMES:
        raise ValueError(f"未知的工作坊設定：{name}")

    value = load_env()[name]
    if not value:
        raise ValueError(f"請在 {ENV_FILE} 填入 {name}")

    return value


def save_settings(values: dict[str, str]) -> None:
    """Persist only known non-secret resource settings back into the same .env."""
    load_env()

    for name, value in values.items():
        invalid = (
            name not in SETTING_NAMES
            or not isinstance(value, str)
            or any(character in value for character in ("\n", "\r", "\x00"))
        )
        if invalid:
            raise ValueError("只能將已知的單行非秘密工作坊設定寫入 .env")

        if name == "FOUNDRY_PROJECT_ENDPOINT":
            _validate_endpoint(value)

    for name, value in values.items():
        set_key(str(ENV_FILE), name, value, quote_mode="always")

    load_env()
