from copy import deepcopy
import json
from pathlib import Path
import re
from types import SimpleNamespace

import nbformat
import pytest

from notebook_display import show_response_diagnostics, show_tool_evidence


ROOT = Path(__file__).resolve().parents[1]


def test_microsoft_learn_results_with_citation_tail_have_a_short_decoded_summary(monkeypatch):
    title = "Microsoft Foundry Harness 使用說明"
    content = "在同一個 conversation 中處理工具審批。" * 300
    url = "https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness"
    citations = "Citation tokens:\n- Harness 使用說明：【source:test】"
    text = json.dumps({"results": [
        {"title": title, "content": content, "contentUrl": url},
    ]}) + "\n\n" + citations
    evidence = [{
        "tool": "microsoft_learn___microsoft_docs_search", "status": "completed",
        "output": json.dumps([{"text": text, "type": "text"}]),
    }]
    before = deepcopy(evidence)
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)

    show_tool_evidence(evidence)

    summary, details = shown[0].data.split("<details>", 1)
    assert title in summary and "\\u" not in summary and "results" not in summary
    assert len(re.sub("<[^>]*>", "", summary)) < 350
    assert content not in summary and content in details
    assert url in details and citations in details
    assert "<details open" not in shown[0].data
    assert evidence == before


def saved_response(tmp_path, *, stdout="", stderr="", exit_code=0):
    response = {
        "id": "response-test",
        "output": [{
            "type": "shell_call_output", "call_id": "shell-test",
            "output": [{"stdout": stdout, "stderr": stderr,
                        "outcome": {"type": "exit", "exit_code": exit_code}}],
        }],
    }
    path = tmp_path / "response.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(response), encoding="utf-8")
    return response, path


@pytest.mark.parametrize("native_object", [False, True])
def test_response_diagnostics_links_matching_file_and_displays_actual_install_logs(
    tmp_path, monkeypatch, native_object,
):
    response, path = saved_response(
        tmp_path, stdout="Collecting python-docx==1.2.0\nSuccessfully installed python-docx-1.2.0\n",
        stderr="warning from pip",
    )
    before = deepcopy(response)
    if native_object:
        response = json.loads(json.dumps(response), object_hook=lambda value: SimpleNamespace(**value))
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)
    show_response_diagnostics(response, path)
    assert len(shown) == 2
    assert shown[0].path == str(path)
    assert str(path) in shown[0]._repr_html_()
    summary, details = shown[1].data.split("<details>", 1)
    assert "Successfully installed python-docx-1.2.0" in summary
    assert "Collecting python-docx==1.2.0" in details and "warning from pip" in details
    assert "命令退出碼：0" in details and "shell-test" in details
    assert "<details open" not in shown[1].data
    assert json.loads(path.read_text()) == before


def test_response_diagnostics_does_not_treat_model_text_as_installation_evidence(tmp_path, monkeypatch):
    response, path = saved_response(tmp_path, stdout="script completed")
    response["output_text"] = "Successfully installed fabricated-package"
    response["output"].append({
        "type": "message",
        "content": [{"type": "output_text", "text": "Successfully installed fabricated-package"}],
    })
    path.write_text(json.dumps(response))
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)
    show_response_diagnostics(response, path)
    assert "未找到 pip 安裝日誌" in shown[1].data
    assert "fabricated-package" not in shown[1].data


def test_response_diagnostics_preserves_errors_and_escapes_log_content(tmp_path, monkeypatch):
    response, path = saved_response(tmp_path, stderr="ERROR: <untrusted-content>", exit_code=2)
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)
    show_response_diagnostics(response, path)
    assert "ERROR: &lt;untrusted-content&gt;" in shown[1].data
    assert "<untrusted-content>" not in shown[1].data
    assert "命令退出碼：2" in shown[1].data


def test_response_diagnostics_rejects_missing_or_mismatched_response_file(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)
    with pytest.raises(FileNotFoundError):
        show_response_diagnostics({"id": "expected"}, tmp_path / "absent.json")
    response, path = saved_response(tmp_path)
    with pytest.raises(ValueError, match="response ID"):
        show_response_diagnostics({**response, "id": "another-response"}, path)
    assert shown == []


@pytest.mark.parametrize("cell_id", [
    "inspect-script-run-response", "inspect-script-validation-response",
])
def test_skill_script_diagnostic_cells_only_read_existing_results(cell_id, tmp_path, monkeypatch):
    import cloud_artifacts
    import live_client

    response, path = saved_response(tmp_path / "existing-run", stdout="Successfully installed python-docx-1.2.0")
    shown = []
    monkeypatch.setattr("IPython.display.display", shown.append)
    monkeypatch.setattr(live_client, "connect", lambda **kwargs: pytest.fail("unexpected Azure connection"))
    monkeypatch.setattr(cloud_artifacts, "run_cloud_job", lambda *args, **kwargs: pytest.fail("unexpected Agent request"))
    notebook = nbformat.read(ROOT / "notebooks/fundamentals/04b_skill_scripts.ipynb", 4)
    cell = next(cell for cell in notebook.cells if cell.id == cell_id)
    namespace = {
        "OUT": tmp_path, "first": {"receipt": {"run_nonce": "existing-run"}, "response": response},
        "negative": {"response": response}, "broken": {"run_nonce": "existing-run"},
    }
    exec(compile(cell.source, cell.id, "exec"), namespace)
    assert shown[0].path == str(path)
    assert "Successfully installed python-docx-1.2.0" in shown[1].data
