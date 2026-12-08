"""Cloud Speech narration and a dedicated Harness Skill for a sourced explainer."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5
from xml.sax.saxutils import escape, quoteattr

import requests
from azure.identity import DefaultAzureCredential

from cloud_artifacts import BUNDLE, bundle_zip, run_cloud_job, sha256
from prepare_agents import az_json, resolve_project_id
from workshop_config import load_env, require_setting
from workshop_runtime import ROOT

DATA = ROOT / "data/keynote_explainer"
SKILL = ROOT / "data/skills/keynote-explainer"
FONT_COMMIT = "f8d157532fbfaeda587e826d4cd5b21a49186f7c"
FONT_BASE = f"https://raw.githubusercontent.com/notofonts/noto-cjk/{FONT_COMMIT}/Sans"
FONT_URL = FONT_BASE + "/OTF/TraditionalChinese/NotoSansCJKtc-Regular.otf"
FONT_LICENSE_URL = FONT_BASE + "/LICENSE"


def sources() -> dict:
    return json.loads((DATA / "sources.json").read_text(encoding="utf-8"))


def storyboard() -> dict:
    return json.loads((DATA / "storyboard.json").read_text(encoding="utf-8"))


def prepare_narration_assets(output: Path) -> tuple[dict, Path, list[dict]]:
    """Request Azure Speech remotely; this client never performs audio synthesis."""
    settings = load_env()
    plan = storyboard()
    source_pack = sources()
    output.mkdir(parents=True, exist_ok=True)

    # 1. 從專案所屬的 Foundry 資源解析 Speech 端點
    project_id = resolve_project_id(settings["FOUNDRY_PROJECT_ENDPOINT"])
    account_id = project_id.rsplit("/projects/", 1)[0]
    account = az_json(
        "resource",
        "show",
        "--ids",
        account_id,
        "--api-version",
        "2025-06-01",
        "--query",
        "{endpoints:properties.endpoints}",
    )

    base = account["endpoints"]["Speech Services TTS Player"].rstrip("/")
    parsed = urlsplit(base)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or not parsed.hostname.endswith(".cognitiveservices.azure.com")
    ):
        raise ValueError("Management discovery did not return a trusted Speech endpoint")

    # 2. 下載釘選版本的中文字型與授權檔
    files = {}
    font_downloads = (
        ("fonts/NotoSansCJKtc-Regular.otf", FONT_URL),
        ("fonts/LICENSE", FONT_LICENSE_URL),
    )
    for relative, url in font_downloads:
        response = requests.get(url, timeout=120)
        response.raise_for_status()
        files[relative] = response.content

    # 3. 透過 Microsoft Entra 呼叫 Azure Speech 合成各段旁白
    with DefaultAzureCredential(process_timeout=60) as credential:
        token = credential.get_token("https://cognitiveservices.azure.com/.default").token

        def synthesize(segment):
            ssml = (
                "<speak version='1.0' xml:lang='zh-TW'>"
                f"<voice name={quoteattr(plan['voice'])}>"
                f"<prosody rate={quoteattr(plan['speech_rate'])}>"
                + escape(segment["text"])
                + "</prosody></voice></speak>"
            )
            response = requests.post(
                base + "/tts/cognitiveservices/v1",
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
                    "User-Agent": "Foundry-Keynote-Explainer",
                },
                data=ssml.encode("utf-8"),
                timeout=120,
            )
            response.raise_for_status()

            audio = response.content
            if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
                raise ValueError("Azure Speech did not return the requested PCM WAV")

            record = {
                "segment": segment["id"],
                "provider": "Azure Speech",
                "voice": plan["voice"],
                "audio_sha256": sha256(audio),
                "bytes": len(audio),
            }
            for name in ("X-RequestId", "X-Microsoft-RequestId", "apim-request-id"):
                if response.headers.get(name):
                    record["request_id"] = response.headers[name]
                    break

            return segment["id"], audio, record

        with ThreadPoolExecutor(max_workers=3) as pool:
            speech = list(pool.map(synthesize, plan["segments"]))

    # 4. 封裝音訊、字型與 manifest 成素材 ZIP，並寫出本輪請求檔
    speech_records = []
    for identifier, audio, record in speech:
        files[f"audio/{identifier}.wav"] = audio
        speech_records.append(record)

    manifest = {name: sha256(content) for name, content in sorted(files.items())}
    files["asset_manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode()

    archive_path = output / "keynote-assets.zip"
    archive_path.write_bytes(bundle_zip(files))

    payload = {
        **plan,
        "run_nonce": "keynote-" + uuid4().hex,
        "impersonation": False,
        "sources_sha256": sha256((DATA / "sources.json").read_bytes()),
        "asset_manifest_sha256": sha256(files["asset_manifest.json"]),
    }

    (output / "speech-receipts.json").write_text(
        json.dumps(speech_records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output / "request.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output / "sources.json").write_text(
        json.dumps(source_pack, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return payload, archive_path, speech_records


def prepare_keynote_agent() -> dict:
    """Publish a dedicated policy and Skill; do not mutate the workshop's existing agents."""
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        CreateSkillVersionFromFilesBody,
        MicrosoftCopilotHarness,
        PromptAgentDefinition,
        SkillReference,
    )

    settings = load_env()
    endpoint = settings["FOUNDRY_PROJECT_ENDPOINT"]
    suffix = uuid4().hex[:8]
    skill_name = f"foundry-keynote-{suffix}"
    agent_name = f"foundry-keynote-agent-{suffix}"

    # 1. 收集 Skill 腳本、相依清單、來源資料並計算 manifest
    files = {
        str(path.relative_to(SKILL)): path.read_bytes()
        for path in sorted(SKILL.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    files["SKILL.md"] = files["SKILL.md"].replace(
        b"name: foundry-keynote-explainer\n",
        f"name: {skill_name}\n".encode(),
        1,
    )
    files["scripts/runtime.py"] = (BUNDLE / "scripts/runtime.py").read_bytes()
    files["requirements.txt"] = (BUNDLE / "requirements.txt").read_bytes()
    files["assets/sources.json"] = (DATA / "sources.json").read_bytes()

    manifest = {name: sha256(content) for name, content in sorted(files.items())}
    files["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode()

    # 2. 發布專用 Skill、建立 Harness Agent 並授予檔案回傳角色
    with DefaultAzureCredential(process_timeout=60) as credential, AIProjectClient(
        endpoint=endpoint,
        credential=credential,
        allow_preview=True,
    ) as project:
        skill = project.beta.skills.create_from_files(
            name=skill_name,
            content=CreateSkillVersionFromFilesBody(
                files=[("keynote-explainer.zip", bundle_zip(files))]
            ),
        )

        agent = project.agents.create_version(
            agent_name=agent_name,
            definition=PromptAgentDefinition(
                model=require_setting("FOUNDRY_MODEL_DEPLOYMENT"),
                harness=MicrosoftCopilotHarness(),
                instructions=(
                    f"每次先載入 Skill {skill_name}，使用其原始 render_explainer.py 在 Harness 雲端執行影片任務。"
                    "不要改寫腳本、manifest、來源、旁白或素材；所有操作只在允許的工作區，禁止回退使用者宿主機。"
                    "成功後只上傳影片 ZIP 及 receipt.json 到 Foundry Files，提供真實 File／Download ID。"
                    "使用一般合成旁白，不模仿 Satya，不把實務解讀冒稱為演講原話。"
                ),
                skills=[SkillReference(name=skill.name, version=str(skill.version))],
            ),
        )

        principal = project.agents.get(agent_name=agent_name).instance_identity.principal_id
        if not principal:
            raise RuntimeError("Dedicated keynote Agent identity is not ready")

        project_id = resolve_project_id(endpoint)
        assignment_name = str(
            uuid5(NAMESPACE_URL, f"{project_id}/{principal}/Foundry User")
        )
        az_json(
            "role",
            "assignment",
            "create",
            "--name",
            assignment_name,
            "--assignee-object-id",
            principal,
            "--assignee-principal-type",
            "ServicePrincipal",
            "--role",
            "Foundry User",
            "--scope",
            project_id,
        )

        return {
            "endpoint": endpoint,
            "agent": agent.name,
            "agent_version": str(agent.version),
            "skill": skill.name,
            "skill_version": str(skill.version),
            "manifest_sha256": sha256(files["manifest.json"]),
            "manifest": manifest,
        }


def create_video(config: dict, payload: dict, archive: Path, output: Path) -> dict:
    return run_cloud_job(config, "keynote", payload, output, attachments=(archive,))
