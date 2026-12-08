"""Publish executable Skills; invoke cloud jobs and verify returned artifacts."""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from experiments import completed_calls
from live_client import connect, download_output_files, new_conversation, submit_turn, upload_input_file
from workshop_runtime import ROOT, parse_json, run_record, show_record
from workshop_config import ENV_FILE, load_env, require_setting, save_settings

BUNDLE = ROOT / "data/skills/cloud-artifacts"
CLOUD_SETTINGS = (
    "FOUNDRY_CLOUD_AGENT_NAME",
    "FOUNDRY_CLOUD_SKILL_NAME",
    "FOUNDRY_CLOUD_SKILL_VERSION",
    "FOUNDRY_CLOUD_BUNDLE_FINGERPRINT",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bundle_files(skill_name: str) -> dict[str, bytes]:
    files = {
        str(path.relative_to(BUNDLE)): path.read_bytes()
        for path in sorted(BUNDLE.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    files["SKILL.md"] = files["SKILL.md"].replace(
        b"name: foundry-cloud-artifacts\n", f"name: {skill_name}\n".encode(), 1,
    )
    files["lib/workshop_cases.py"] = (ROOT / "src/cases.py").read_bytes()
    files["assets/report_template.docx"] = (ROOT / "data/templates/report_template.docx").read_bytes()
    files["assets/video_policy.json"] = (ROOT / "data/video_policy.json").read_bytes()
    manifest = {name: sha256(content) for name, content in sorted(files.items())}
    files["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode()
    return files


def bundle_zip(files: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in sorted(files.items()):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, content)
    return stream.getvalue()


def prepare_cloud_agent() -> dict:
    """Create one dedicated Harness agent and its exact executable Skill version."""
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        CreateSkillVersionFromFilesBody,
        MicrosoftCopilotHarness,
        PromptAgentDefinition,
        SkillReference,
    )
    from azure.identity import DefaultAzureCredential

    from prepare_agents import az_json, choose_model, resolve_project_id

    settings = load_env()
    endpoint = settings["FOUNDRY_PROJECT_ENDPOINT"]
    fingerprint = sha256(bundle_zip(bundle_files("foundry-cloud-artifacts")))

    configured = [settings[name] for name in CLOUD_SETTINGS]
    configured_names, generated_values = configured[:2], configured[2:]

    incomplete = (any(configured_names) and not all(configured_names)) or (
        any(generated_values) and not all(configured)
    )
    if incomplete:
        raise ValueError(
            f"請在 {ENV_FILE} 完整設定雲端 Agent／Skill 名稱；版本與指紋首次留空，重用時四項須完整"
        )

    # 1. 四項設定齊全且套件指紋相符時，核對並重用既有雲端 Agent
    if all(generated_values):
        if settings["FOUNDRY_CLOUD_BUNDLE_FINGERPRINT"] != fingerprint:
            raise ValueError(
                "Skill 套件已變更；請核對 .env 的雲端腳本設定，需重建時先清空 Skill 版本與套件指紋"
            )

        agent_name = settings["FOUNDRY_CLOUD_AGENT_NAME"]
        skill_name = settings["FOUNDRY_CLOUD_SKILL_NAME"]
        skill_version = settings["FOUNDRY_CLOUD_SKILL_VERSION"]

        with connect(agent_name=agent_name) as client:
            agent = client.project.agents.get(agent_name=agent_name)
            definition = agent.versions.latest.definition

            skill_bound = any(
                item.name == skill_name and str(item.version) == skill_version
                for item in definition.skills or []
            )
            if definition.harness.type != "microsoft_copilot_preview" or not skill_bound:
                raise ValueError(".env 指定 Agent 的 Harness 或 Skill 版本不符；請核對設定")

        files = bundle_files(skill_name)
        return {
            "endpoint": endpoint,
            "agent": agent_name,
            "agent_version": str(agent.versions.latest.version),
            "skill": skill_name,
            "skill_version": skill_version,
            "bundle_fingerprint": fingerprint,
            "manifest_sha256": sha256(files["manifest.json"]),
            "manifest": json.loads(files["manifest.json"]),
        }

    # 2. 尚未發布時，打包 Skill、建立專用 Harness Agent 並授予檔案回傳權限
    suffix = uuid4().hex[:8]
    skill_prefix = settings["FOUNDRY_CLOUD_SKILL_NAME"] or "foundry-cloud-artifacts"
    agent_prefix = settings["FOUNDRY_CLOUD_AGENT_NAME"] or "foundry-cloud-artifacts-agent"
    skill_name = f"{skill_prefix}-{suffix}"
    agent_name = f"{agent_prefix}-{suffix}"
    files = bundle_files(skill_name)

    with DefaultAzureCredential() as credential, AIProjectClient(
        endpoint=endpoint,
        credential=credential,
        allow_preview=True,
    ) as project:
        model = choose_model(project, require_setting("FOUNDRY_MODEL_DEPLOYMENT"))

        skill = project.beta.skills.create_from_files(
            name=skill_name,
            content=CreateSkillVersionFromFilesBody(
                files=[("cloud-artifacts.zip", bundle_zip(files))]
            ),
        )

        agent = project.agents.create_version(
            agent_name=agent_name,
            definition=PromptAgentDefinition(
                model=model,
                harness=MicrosoftCopilotHarness(),
                instructions=(
                    f"每次先載入 Skill {skill_name}，使用隨附原始腳本在雲端工作區處理任務。"
                    "禁止把執行工作交給 Notebook 或使用者宿主機；禁止修改腳本、manifest、模板與政策。"
                    "依賴安裝只可在本次允許的工作區，遵守工具和網路政策，遇到拒絕就明確停止。"
                    "不可自行補上人工批准。成功後將真正的產物及 receipt.json 上傳 Foundry Files 並提供真實 Download ID。"
                ),
                skills=[SkillReference(name=skill.name, version=str(skill.version))],
            ),
        )

        identity = project.agents.get(agent_name=agent_name).instance_identity
        principal = getattr(identity, "principal_id", None)
        if not principal:
            raise RuntimeError(f"Agent {agent_name} 的身分尚未就緒，無法授予檔案回傳權限")

        project_id = resolve_project_id(endpoint)
        assignment = str(uuid5(NAMESPACE_URL, f"{project_id}/{principal}/Foundry User"))
        az_json(
            "role",
            "assignment",
            "create",
            "--name",
            assignment,
            "--assignee-object-id",
            principal,
            "--assignee-principal-type",
            "ServicePrincipal",
            "--role",
            "Foundry User",
            "--scope",
            project_id,
        )

        config = {
            "endpoint": endpoint,
            "agent": agent.name,
            "agent_version": str(agent.version),
            "skill": skill.name,
            "skill_version": str(skill.version),
            "bundle_fingerprint": fingerprint,
            "manifest_sha256": sha256(files["manifest.json"]),
            "manifest": json.loads(files["manifest.json"]),
        }

    save_settings(
        {
            "FOUNDRY_CLOUD_AGENT_NAME": config["agent"],
            "FOUNDRY_CLOUD_SKILL_NAME": config["skill"],
            "FOUNDRY_CLOUD_SKILL_VERSION": config["skill_version"],
            "FOUNDRY_CLOUD_BUNDLE_FINGERPRINT": fingerprint,
        }
    )
    print("已建立雲端 Agent／Skill 並將非秘密設定寫入 .env：", agent_name, skill_name)
    return config


def script_calls(response, script_name: str) -> list:
    return [
        item
        for item in completed_calls(response, "shell_call")
        if any(script_name in command for command in (getattr(item.action, "commands", None) or []))
    ]


def require_skill_call(response, skill_name: str) -> None:
    calls = completed_calls(response, "function_call", "skill")
    if not any(parse_json(call.arguments).get("skill") == skill_name for call in calls):
        raise ValueError("本次沒有完成的指定 Skill 載入事件")


def validation_results(response, script_name: str) -> list[dict]:
    calls = {call.call_id: call for call in script_calls(response, script_name)}
    results = []

    for item in response.output or []:
        if getattr(item, "type", None) != "shell_call_output" or item.call_id not in calls:
            continue

        command = "\n".join(calls[item.call_id].action.commands)
        suffix = command.split(script_name, 1)[-1]
        captured = re.search(r'echo\s+["\']?([A-Za-z_][A-Za-z0-9_]*)[:=]\$\?', suffix)

        for output in item.output or []:
            text = (getattr(output, "stdout", "") or "") + "\n" + (getattr(output, "stderr", "") or "")
            exit_code = getattr(getattr(output, "outcome", None), "exit_code", None)

            if captured:
                marker = re.findall(rf"^{re.escape(captured[1])}[:=](\d+)\s*$", text, re.MULTILINE)
                if marker:
                    exit_code = int(marker[-1])

            for line in text.splitlines():
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if isinstance(value, dict) and (
                    value.get("validated") is True or value.get("validation_failed") is True
                ):
                    results.append(
                        {
                            "result": value,
                            "exit_code": exit_code,
                            "call_id": item.call_id,
                        }
                    )

    return results


def run_cloud_validation(
    config: dict,
    job: str,
    payload: dict,
    output_dir: Path,
    *,
    expect_failure: bool,
    lesson: str | None = None,
    step: str | None = None,
) -> dict:
    if job not in {"report", "video"}:
        raise ValueError("Cloud validation job must be report or video")

    script = "validate_evidence.py" if job == "report" else "render_video.py"
    output_dir.mkdir(parents=True, exist_ok=True)
    input_path = output_dir / "validation-request.json"
    input_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    mode_flag = "video 必須帶 --validate-only。" if job == "video" else "report 帶 --output checked.json。"
    prompt = (
        f"載入 Skill {config['skill']}，只做 {job} 的隨包腳本驗證，不渲染、不套版。"
        f"先定位真正的 scripts/{script}，在雲端可寫工作區對本次附件執行原始腳本。"
        + mode_flag
        + "完整保留輸入，不修改缺少的證據、nonce、分鏡或政策，不修改腳本與 manifest。"
        '檢查退出碼：成功只回 JSON {"validated":true}；失敗只回 JSON '
        '{"validation_failed":true,"reason":"實際錯誤"}。不可用模型推測取代執行。'
    )

    with connect(agent_name=config["agent"]) as client:
        conversation = new_conversation(client.openai)
        uploaded = upload_input_file(client.project_files, input_path)
        turn = submit_turn(client.openai, conversation.id, prompt, file_ids=[uploaded.id])

        label = step or {"report": "Word 報告證據驗證", "video": "影片政策驗證"}[job]
        record = run_record(
            label,
            "live",
            lesson=lesson,
            agent_name=config["agent"],
            conversation_id=conversation.id,
            response=turn.response,
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "run-record.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (output_dir / "response.json").write_text(
            turn.response.model_dump_json(indent=2),
            encoding="utf-8",
        )
        show_record(record)

        require_skill_call(turn.response, config["skill"])
        calls = script_calls(turn.response, script)
        if not calls:
            raise ValueError(f"沒有實際驗證腳本呼叫：{turn.text}")

        observed = validation_results(turn.response, script)
        if not observed:
            raise ValueError("Shell 輸出中未找到腳本驗證結果 JSON；詳情請查看本輪 response.json")

        if expect_failure:
            matching = [
                item
                for item in observed
                if item["exit_code"] == 2
                and item["result"].get("validation_failed") is True
                and "checksum mismatch" not in item["result"].get("reason", "")
            ]
            if not matching or any(item["result"].get("validated") is True for item in observed):
                raise ValueError("預期的雲端腳本負向驗證未被真正執行或拒絕")
        else:
            matching = [
                item
                for item in observed
                if item["exit_code"] == 0
                and item["result"].get("validated") is True
                and item["result"].get("run_nonce") == payload["run_nonce"]
            ]
            if not matching:
                raise ValueError("雲端驗證沒有成功的腳本退出碼、新 nonce 與結果")

        result = matching[-1]["result"]
        return {
            "result": result,
            "exit_code": matching[-1]["exit_code"],
            "record": record,
            "response": turn.response,
            "script_commands": [list(call.action.commands) for call in calls],
        }


def run_cloud_job(
    config: dict,
    job: str,
    payload: dict,
    output_dir: Path,
    *,
    conversation_id: str | None = None,
    attachments: tuple[Path, ...] = (),
    lesson: str | None = None,
    step: str | None = None,
) -> dict:
    scripts = {
        "report": "build_report.py",
        "video": "render_video.py",
        "keynote": "render_explainer.py",
    }
    if job not in scripts:
        raise ValueError("Cloud job must be report, video or keynote")

    script = scripts[job]
    output_dir.mkdir(parents=True, exist_ok=True)
    input_path = output_dir / "request.json"
    input_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    prompt = (
        f"載入 Skill {config['skill']}，執行 {job} 任務。"
        f"必須使用隨附 {script}，實際執行後回傳產物及 receipt.json 的 Foundry Files 引用。"
        "不要改寫腳本、manifest 或輸入中的 run_nonce；不能以模型文字取代實際產物。"
        "所有安裝與腳本執行都在允許的雲端工作區，不使用 /tmp 或宿主機。"
    )
    if job == "video":
        prompt += "影片成功後只上傳 render_video.py 產生的 ZIP 及 receipt.json，不上傳 scene PNG；MP4 在 ZIP 內。"
    elif job == "keynote":
        prompt += (
            "附加的 keynote-assets.zip 是音訊與字型素材；先在可寫工作區解壓為 keynote-assets/，"
            "以 --assets keynote-assets 執行原始腳本。不要合成新語音、不要修改或重寫來源與旁白。"
            "只回傳最終 satya_explainer.zip 及 receipt.json 的真實 Download ID。"
        )

    with connect(agent_name=config["agent"]) as client:
        conversation_id = conversation_id or new_conversation(client.openai).id
        uploaded = upload_input_file(client.project_files, input_path)
        extra_files = [upload_input_file(client.project_files, path).id for path in attachments]

        turn = submit_turn(
            client.openai,
            conversation_id,
            prompt,
            file_ids=[uploaded.id, *extra_files],
        )

        default_labels = {
            "report": "Word 報告生成",
            "video": "MP4 渲染",
            "keynote": "有聲解讀影片生成",
        }
        record = run_record(
            step or default_labels[job],
            "live",
            lesson=lesson,
            agent_name=config["agent"],
            conversation_id=conversation_id,
            response=turn.response,
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "run-record.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (output_dir / "response.json").write_text(
            turn.response.model_dump_json(indent=2),
            encoding="utf-8",
        )
        show_record(record)

        if turn.pending_approval:
            raise RuntimeError("雲端腳本仍等待未預期的工具審批")

        require_skill_call(turn.response, config["skill"])
        calls = script_calls(turn.response, script)
        if not calls:
            raise ValueError(f"本次沒有完成的隨包 {script} 執行事件；實際回應：{turn.text}")

        # 下載並去重產物與回執檔案
        files = download_output_files(client.project_files, turn.response, output_dir / "downloaded")
        receipt_files = list(
            {
                sha256(path.read_bytes()): path
                for path in files
                if path.suffix.lower() == ".json" and path.name.startswith("receipt")
            }.values()
        )
        artifact_suffixes = {".docx"} if job == "report" else {".mp4", ".zip"}
        artifact_files = list(
            {
                sha256(path.read_bytes()): path
                for path in files
                if path.suffix.lower() in artifact_suffixes
            }.values()
        )
        if len(receipt_files) != 1 or len(artifact_files) != 1:
            raise ValueError(f"雲端回應沒有一個產物及一份 receipt：{turn.text}")

        receipt = json.loads(receipt_files[0].read_text(encoding="utf-8"))
        artifact = artifact_files[0]
        transport = artifact
        captions = None

        # 影片類產物以 ZIP 傳輸，解壓 MP4 與字幕檔並檢查大小限制
        if artifact.suffix.lower() == ".zip":
            with ZipFile(artifact) as archive:
                candidates = [
                    info
                    for info in archive.infolist()
                    if Path(info.filename).name == Path(receipt["artifact"]).name
                ]
                if len(candidates) != 1 or candidates[0].file_size > 64 * 1024 * 1024:
                    raise ValueError("影片 ZIP 缺少唯一且大小合理的預期 MP4")
                video_bytes = archive.read(candidates[0])

                subtitles = [
                    info
                    for info in archive.infolist()
                    if Path(info.filename).suffix == ".srt"
                ]
                if len(subtitles) != 1 or subtitles[0].file_size > 64 * 1024:
                    raise ValueError("影片 ZIP 缺少唯一且大小合理的字幕檔")
                subtitle_bytes = archive.read(subtitles[0])

            video_name = "satya_explainer.mp4" if job == "keynote" else "storyboard.mp4"
            artifact = output_dir / "downloaded" / video_name
            artifact.write_bytes(video_bytes)

            captions = output_dir / "downloaded" / "captions.srt"
            captions.write_bytes(subtitle_bytes)

        # 核對 nonce、腳本雜湊、manifest 雜湊與產物雜湊
        receipt_mismatch = (
            receipt.get("run_nonce") != payload["run_nonce"]
            or receipt.get("job") != job
            or receipt.get("script_sha256") != config["manifest"][f"scripts/{script}"]
            or receipt.get("manifest_sha256") != config["manifest_sha256"]
            or receipt.get("artifact_sha256") != sha256(artifact.read_bytes())
        )
        if receipt_mismatch:
            raise ValueError("雲端 receipt、腳本版本、nonce 或產物雜湊核對失敗")

        return {
            "artifact": artifact,
            "receipt_path": receipt_files[0],
            "receipt": receipt,
            "transport": transport,
            "captions": captions,
            "record": record,
            "response": turn.response,
            "conversation_id": conversation_id,
            "script_commands": [list(call.action.commands) for call in calls],
        }
