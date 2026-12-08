import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
import workshop_config

from live_client import (
    ResponseStatusError,
    connect,
    continue_mcp_approval,
    download_output_files,
    enumerate_output_files,
    new_conversation,
    submit_turn,
    upload_input_file,
)

def completed_response(*, output=(), text="done", metadata=None, status="completed"):
    return SimpleNamespace(
        id="resp-123",
        status=status,
        output=list(output),
        output_text=text,
        metadata=metadata,
    )


class LiveClientTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_submit_turn_uses_final_assistant_message_not_intermediate_text(self):
        def message(text):
            return SimpleNamespace(
                type="message", role="assistant",
                content=[SimpleNamespace(type="output_text", text=text)],
            )

        response = completed_response(
            output=[message("Searching now."), message('```json\n{"ok": true}\n```')],
            text='Searching now.```json\n{"ok": true}\n```',
        )
        openai = SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=response)))
        result = submit_turn(openai, "conv-1", "research")
        self.assertEqual(result.text, '```json\n{"ok": true}\n```')

    def test_connect_uses_project_preview_and_agent_scoped_openai_client(self):
        credential = Mock()
        project_file_openai = Mock(spec=["files", "containers", "close"])
        project_file_openai.files = Mock()
        project_file_openai.containers = Mock()
        agent_openai = Mock()
        project = Mock()
        project.get_openai_client.side_effect = [
            project_file_openai,
            agent_openai,
        ]
        project_client_class = Mock(return_value=project)

        azure = types.ModuleType("azure")
        azure.__path__ = []
        identity = types.ModuleType("azure.identity")
        identity.DefaultAzureCredential = Mock(return_value=credential)
        ai = types.ModuleType("azure.ai")
        ai.__path__ = []
        projects = types.ModuleType("azure.ai.projects")
        projects.AIProjectClient = project_client_class

        env_file = self.work / ".env"
        env_file.write_text("FOUNDRY_PROJECT_ENDPOINT=https://example.test/project\n")
        with patch.object(workshop_config, "ENV_FILE", env_file), patch.dict(
            sys.modules,
            {
                "azure": azure,
                "azure.identity": identity,
                "azure.ai": ai,
                "azure.ai.projects": projects,
            },
        ):
            client = connect(agent_name="workshop-agent")

        project_client_class.assert_called_once_with(
            endpoint="https://example.test/project",
            credential=credential,
            allow_preview=True,
        )
        self.assertEqual(
            project.get_openai_client.call_args_list,
            [call(), call(agent_name="workshop-agent")],
        )
        self.assertIs(client.project_files.files, project_file_openai.files)
        self.assertIs(client.openai, agent_openai)
        self.assertFalse(hasattr(client.project_files, "responses"))
        client.close()
        project_file_openai.close.assert_called_once()
        agent_openai.close.assert_called_once()
        credential.close.assert_called_once()

    def test_conversation_without_metadata_and_file_input(self):
        conversation = SimpleNamespace(id="conv-1")
        agent_openai = SimpleNamespace(
            conversations=SimpleNamespace(create=Mock(return_value=conversation)),
            responses=SimpleNamespace(
                create=Mock(return_value=completed_response())
            ),
        )
        self.assertIs(new_conversation(agent_openai), conversation)
        agent_openai.conversations.create.assert_called_once_with()

        turn = submit_turn(
            agent_openai,
            "conv-1",
            "Inspect this workbook",
            file_ids=["file-in-1", "file-in-2"],
        )
        self.assertEqual(turn.text, "done")
        self.assertNotIn("metadata", turn.as_dict())
        kwargs = agent_openai.responses.create.call_args.kwargs
        self.assertEqual(kwargs["conversation"], "conv-1")
        self.assertEqual(
            kwargs["input"],
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "Inspect this workbook"},
                        {"type": "input_file", "file_id": "file-in-1"},
                        {"type": "input_file", "file_id": "file-in-2"},
                    ],
                }
            ],
        )
        self.assertNotIn("previous_response_id", kwargs)

    def test_upload_file_uses_project_files_client_and_assistants_purpose(self):
        source = self.work / "input.csv"
        source.write_text("synthetic,data\n", encoding="utf-8")
        upload = {}

        def capture_upload(*, file, purpose):
            upload["content"] = file.read()
            upload["purpose"] = purpose
            return SimpleNamespace(id="file-in-1")

        create = Mock(side_effect=capture_upload)
        project_files = SimpleNamespace(files=SimpleNamespace(create=create))

        result = upload_input_file(project_files, source)

        self.assertEqual(result.id, "file-in-1")
        self.assertEqual(upload["purpose"], "assistants")
        self.assertEqual(upload["content"], b"synthetic,data\n")

    def test_mcp_request_is_pending_until_explicit_human_decision(self):
        request = SimpleNamespace(
            type="mcp_approval_request",
            id="approval-1",
            name="lookup_product_spec",
            arguments='{"sku":"DEMO-LAPTOP-001"}',
            server_label="product-catalog",
        )
        create = Mock(
            side_effect=[
                completed_response(output=[request], text=""),
                completed_response(text="Product spec found"),
            ]
        )
        openai = SimpleNamespace(responses=SimpleNamespace(create=create))

        pending = submit_turn(openai, "conv-1", "Look up the demo SKU")

        self.assertEqual(pending.state, "pending_approval")
        self.assertEqual(pending.approval_requests[0].name, "lookup_product_spec")
        self.assertEqual(
            pending.approval_requests[0].arguments,
            '{"sku":"DEMO-LAPTOP-001"}',
        )
        self.assertEqual(
            pending.as_dict()["approval_requests"][0]["server_label"],
            "product-catalog",
        )
        self.assertEqual(create.call_count, 1)

        result = continue_mcp_approval(
            openai,
            "conv-1",
            "approval-1",
            approve=False,
        )
        self.assertEqual(result.state, "completed")
        self.assertEqual(
            create.call_args,
            call(
                conversation="conv-1",
                input=[
                    {
                        "type": "mcp_approval_response",
                        "approval_request_id": "approval-1",
                        "approve": False,
                    }
                ],
            ),
        )
        for request_call in create.call_args_list:
            self.assertNotIn("previous_response_id", request_call.kwargs)

    def test_explicit_decision_and_completed_status_are_required(self):
        openai = SimpleNamespace(
            responses=SimpleNamespace(create=Mock(return_value=completed_response()))
        )
        with self.assertRaises(TypeError):
            continue_mcp_approval(
                openai, "conv-1", "approval-1", approve=1  # type: ignore[arg-type]
            )
        with self.assertRaises(ResponseStatusError):
            submit_turn(
                SimpleNamespace(
                    responses=SimpleNamespace(
                        create=Mock(
                            return_value=completed_response(status="failed")
                        )
                    )
                ),
                "conv-1",
                "Do a task",
            )

    def test_enumerates_and_downloads_project_and_container_file_references(self):
        response = SimpleNamespace(
            output=[
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "file_path",
                            "file_id": "file-a",
                            "filename": "../../report.txt",
                        },
                        {
                            "type": "container_file_citation",
                            "file_id": "file-b",
                            "container_id": "container-b",
                            "filename": "result.csv",
                        },
                        {
                            "type": "container_file_citation",
                            "file_id": "file-b",
                            "container_id": "container-b",
                            "filename": "result.csv",
                        },
                    ],
                }
            ]
        )
        references = enumerate_output_files(response)
        self.assertEqual(
            [(item.file_id, item.container_id) for item in references],
            [("file-a", None), ("file-b", "container-b")],
        )

        project_content = Mock(return_value=b"report")
        container_retrieve = Mock(return_value=SimpleNamespace(read=lambda: b"csv"))
        project_files = SimpleNamespace(
            files=SimpleNamespace(content=project_content),
            containers=SimpleNamespace(
                files=SimpleNamespace(
                    content=SimpleNamespace(retrieve=container_retrieve)
                )
            ),
        )
        paths = download_output_files(
            project_files,
            response,
            self.work / "downloads",
        )

        self.assertEqual([path.name for path in paths], ["report.txt", "result.csv"])
        self.assertEqual([path.read_bytes() for path in paths], [b"report", b"csv"])
        project_content.assert_called_once_with("file-a")
        container_retrieve.assert_called_once_with(
            file_id="file-b",
            container_id="container-b",
        )

    def test_download_merges_identical_uploads_with_different_file_ids(self):
        response = completed_response(output=[{
            "type": "message",
            "content": [{
                "type": "output_text",
                "annotations": [
                    {"file_id": "assistant-csv-1", "filename": "summary.csv"},
                    {"file_id": "assistant-png", "filename": "chart.png"},
                    {"file_id": "assistant-csv-2", "filename": "summary.csv"},
                ],
            }],
        }])
        payloads = {
            "assistant-csv-1": b"sku,units\nlaptop,4\n",
            "assistant-png": b"png-content",
            "assistant-csv-2": b"sku,units\nlaptop,4\n",
        }
        content = Mock(side_effect=payloads.__getitem__)
        destination = self.work / "downloads"

        paths = download_output_files(
            SimpleNamespace(files=SimpleNamespace(content=content)),
            response,
            destination,
        )

        self.assertEqual([path.name for path in paths], ["summary.csv", "chart.png"])
        self.assertEqual(
            [path.read_bytes() for path in paths],
            [payloads["assistant-csv-1"], payloads["assistant-png"]],
        )
        self.assertEqual(set(destination.iterdir()), set(paths))
        self.assertEqual(
            content.call_args_list,
            [call("assistant-csv-1"), call("assistant-png"), call("assistant-csv-2")],
        )

    def test_download_preserves_different_contents_and_different_names(self):
        response = completed_response(output=[
            {"file_id": "file-one", "filename": "summary.csv"},
            {"file_id": "file-two", "filename": "summary.csv"},
            {"file_id": "file-three", "filename": "other.csv"},
        ])
        content = Mock(side_effect=[b"original", b"revised", b"original"])

        paths = download_output_files(
            SimpleNamespace(files=SimpleNamespace(content=content)),
            response,
            self.work / "downloads",
        )

        self.assertEqual(len(paths), 3)
        self.assertNotEqual(paths[0], paths[1])
        self.assertEqual(paths[0].name, "summary.csv")
        self.assertEqual(paths[2].name, "other.csv")
        self.assertEqual(
            [path.read_bytes() for path in paths],
            [b"original", b"revised", b"original"],
        )

    def test_download_merges_across_storage_sources_only_within_the_current_call(self):
        response = completed_response(output=[
            {"file_id": "file-one", "filename": "summary.csv"},
            {"file_id": "file-two", "filename": "summary.csv", "container_id": "container"},
        ])
        project_files = SimpleNamespace(
            files=SimpleNamespace(content=Mock(return_value=b"summary")),
            containers=SimpleNamespace(files=SimpleNamespace(
                content=SimpleNamespace(retrieve=Mock(return_value=b"summary")),
            )),
        )
        destination = self.work / "downloads"

        first = download_output_files(project_files, response, destination)
        second = download_output_files(project_files, response, destination)

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(first[0].read_bytes(), b"summary")
        self.assertEqual(second[0].read_bytes(), b"summary")
        self.assertEqual(len(list(destination.iterdir())), 2)

    def test_enumerates_harness_text_file_and_download_id(self):
        response = SimpleNamespace(
            output=[],
            output_text=(
                "The chart is ready.\n"
                "**File:** regional chart.png\n"
                "**Download ID:** file-output-123.\n"
            ),
        )
        references = enumerate_output_files(response)
        self.assertEqual(
            [(item.filename, item.file_id) for item in references],
            [("regional chart.png", "file-output-123")],
        )

        content = Mock(return_value=b"chart")
        project_files = SimpleNamespace(files=SimpleNamespace(content=content))
        paths = download_output_files(
            project_files,
            response,
            self.work / "downloads",
        )
        self.assertEqual(paths[0].name, "regional chart.png")
        self.assertEqual(paths[0].read_bytes(), b"chart")
        content.assert_called_once_with("file-output-123")

    def test_available_metadata_is_reported(self):
        openai = SimpleNamespace(
            responses=SimpleNamespace(
                create=Mock(
                    return_value=completed_response(metadata={"source": "service"})
                )
            )
        )
        turn = submit_turn(openai, "conv-1", "Say hello")
        self.assertEqual(turn.as_dict()["metadata"], {"source": "service"})

    def test_structured_file_reference_wins_over_concatenated_harness_trailer(self):
        response = SimpleNamespace(
            output=[{"type": "file_path", "file_id": "assistant-real", "filename": "receipt.json"}],
            output_text=(
                "File: receipt.json\n"
                "Download ID: assistant-realThe agent generated the following files, which are attached."
            ),
        )
        references = enumerate_output_files(response)
        self.assertEqual([(item.filename, item.file_id) for item in references],
                         [("receipt.json", "assistant-real")])

    def test_malformed_text_only_download_id_is_rejected(self):
        response = SimpleNamespace(output=[], output_text="File: report.docx\nDownload ID: invalid id")
        with self.assertRaisesRegex(ValueError, "malformed"):
            enumerate_output_files(response)


if __name__ == "__main__":
    unittest.main()
