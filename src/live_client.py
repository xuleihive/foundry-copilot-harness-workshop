"""Small synchronous client for a saved Foundry Harness agent.

The agent is selected by ``AIProjectClient.get_openai_client(agent_name=...)``.
Every turn is attached to an explicit Responses API conversation; approval
continuations use that same conversation and never ``previous_response_id``.

Use ``azure-ai-projects>=2.9.0``. Before connecting, configure the saved
Foundry Harness agent with its project MCP connection, restrict ``allowed_tools``
to ``["lookup_product_spec"]``, and set ``require_approval="always"``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any


class ResponseStatusError(RuntimeError):
    """Raised when Foundry returns a response that is not complete."""

    def __init__(self, status: Any, response_id: Any = None) -> None:
        self.status = status
        self.response_id = response_id
        super().__init__(
            f"Foundry response did not complete successfully "
            f"(status={status!r}, response_id={response_id!r})."
        )


class UnsupportedFileDownloadError(RuntimeError):
    """Raised when an output file reference cannot be downloaded by this SDK."""


@dataclass(frozen=True)
class ProjectFilesClient:
    """Project-scoped file operations, without exposing project Responses."""

    files: Any
    containers: Any
    _openai_client: Any

    def close(self) -> None:
        close = getattr(self._openai_client, "close", None)
        if callable(close):
            close()


@dataclass(frozen=True)
class LiveClient:
    """Project-scoped file client and agent-scoped Responses client.

    Use ``project_files`` only for project Files/Containers operations, and
    ``openai`` for conversations and Responses.
    """

    project: Any
    openai: Any
    project_files: ProjectFilesClient
    credential: Any
    owns_credential: bool = False

    def close(self) -> None:
        """Close the clients and any credential created by :func:`connect`."""
        try:
            close = getattr(self.openai, "close", None)
            if callable(close):
                close()
        finally:
            try:
                close = getattr(self.project_files, "close", None)
                if callable(close):
                    close()
            finally:
                try:
                    close = getattr(self.project, "close", None)
                    if callable(close):
                        close()
                finally:
                    if self.owns_credential:
                        close = getattr(self.credential, "close", None)
                        if callable(close):
                            close()

    def __enter__(self) -> LiveClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


@dataclass(frozen=True)
class ApprovalRequest:
    """An MCP approval request that must be explicitly decided by a person."""

    id: str
    name: Any
    arguments: Any
    server_label: Any = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "server_label": self.server_label,
            "name": self.name,
            "arguments": self.arguments,
        }


@dataclass(frozen=True)
class OutputFileReference:
    """A downloadable file reference found in a Responses API output item."""

    file_id: str
    filename: str | None = None
    container_id: str | None = None


@dataclass(frozen=True)
class TurnResult:
    """A completed response or a response paused for human MCP approval."""

    response: Any
    status: str
    text: str | None
    approval_requests: tuple[ApprovalRequest, ...]
    metadata: Any = None

    @property
    def pending_approval(self) -> bool:
        return bool(self.approval_requests)

    @property
    def state(self) -> str:
        return "pending_approval" if self.pending_approval else "completed"

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "state": self.state,
            "status": self.status,
            "text": self.text,
            "approval_requests": [
                request.as_dict() for request in self.approval_requests
            ],
        }
        if self.metadata is not None:
            result["metadata"] = self.metadata
        return result


def connect(
    *,
    agent_name: str,
    project_endpoint: str | None = None,
    credential: Any = None,
) -> LiveClient:
    """Create Entra-authenticated Azure AI Projects and agent-scoped clients.

    ``project_endpoint`` defaults to ``FOUNDRY_PROJECT_ENDPOINT`` in the local .env.
    ``agent_name`` must be supplied explicitly. The created project client opts
    into preview because ``get_openai_client(agent_name=...)`` requires it.
    """
    if not isinstance(agent_name, str) or not agent_name.strip():
        raise ValueError("agent_name must be a non-empty string.")
    if project_endpoint is None:
        from workshop_config import require_setting

        endpoint = require_setting("FOUNDRY_PROJECT_ENDPOINT")
    else:
        endpoint = project_endpoint
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise ValueError(
            "Set project_endpoint or FOUNDRY_PROJECT_ENDPOINT to the Foundry project endpoint."
        )

    owns_credential = credential is None
    if credential is None:
        try:
            from azure.identity import DefaultAzureCredential
        except ImportError as exc:
            raise ImportError(
                "Install azure-identity to authenticate with Microsoft Entra ID."
            ) from exc
        credential = DefaultAzureCredential()

    try:
        from azure.ai.projects import AIProjectClient
    except ImportError as exc:
        if owns_credential:
            close = getattr(credential, "close", None)
            if callable(close):
                close()
        raise ImportError("Install azure-ai-projects to connect to Foundry.") from exc

    project = None
    project_openai = None
    project_files = None
    try:
        project = AIProjectClient(
            endpoint=endpoint,
            credential=credential,
            allow_preview=True,
        )
        project_openai = project.get_openai_client()
        project_files = ProjectFilesClient(
            files=project_openai.files,
            containers=getattr(project_openai, "containers", None),
            _openai_client=project_openai,
        )
        openai = project.get_openai_client(agent_name=agent_name)
    except Exception:
        if project_files is not None:
            project_files.close()
        elif project_openai is not None:
            close = getattr(project_openai, "close", None)
            if callable(close):
                close()
        if project is not None:
            close = getattr(project, "close", None)
            if callable(close):
                close()
        if owns_credential:
            close = getattr(credential, "close", None)
            if callable(close):
                close()
        raise
    return LiveClient(project, openai, project_files, credential, owns_credential)


def new_conversation(openai_client: Any, *, metadata: Mapping[str, str] | None = None) -> Any:
    """Create a fresh server-side conversation; no metadata is invented."""
    if metadata is None:
        return openai_client.conversations.create()
    return openai_client.conversations.create(metadata=dict(metadata))


def upload_input_file(project_files_client: Any, path: str | Path) -> Any:
    """Upload a local file for use as a Responses API ``input_file`` item."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Input file does not exist: {file_path}")
    with file_path.open("rb") as file_handle:
        return project_files_client.files.create(
            file=file_handle,
            purpose="assistants",
        )


def submit_turn(
    openai_client: Any,
    conversation_id: str,
    text: str,
    *,
    file_ids: Sequence[str] = (),
) -> TurnResult:
    """Submit one turn in an existing conversation, optionally attaching files."""
    if not conversation_id:
        raise ValueError("conversation_id must be provided.")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must be a non-empty string.")

    if file_ids:
        input_items = [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": text},
                    *(
                        {"type": "input_file", "file_id": file_id}
                        for file_id in file_ids
                    ),
                ],
            }
        ]
        response = openai_client.responses.create(
            conversation=conversation_id,
            input=input_items,
        )
    else:
        response = openai_client.responses.create(
            conversation=conversation_id,
            input=text,
        )
    return _turn_result(response)


def continue_mcp_approval(
    openai_client: Any,
    conversation_id: str,
    approval_request_id: str,
    *,
    approve: bool,
) -> TurnResult:
    """Submit a caller's explicit MCP approval or denial decision.

    The decision is never inferred or automatically approved by this module.
    The API call continues the same conversation and deliberately omits
    ``previous_response_id``.
    """
    if not conversation_id:
        raise ValueError("conversation_id must be provided.")
    if not approval_request_id:
        raise ValueError("approval_request_id must be provided.")
    if type(approve) is not bool:
        raise TypeError("approve must be an explicit bool.")

    response = openai_client.responses.create(
        conversation=conversation_id,
        input=[
            {
                "type": "mcp_approval_response",
                "approval_request_id": approval_request_id,
                "approve": approve,
            }
        ],
    )
    return _turn_result(response)


def enumerate_output_files(response: Any) -> list[OutputFileReference]:
    """Enumerate structured file references and labeled Harness file IDs.

    Structured annotations are preferred when present. Some Harness versions
    also report ``File: <filename>`` and ``Download ID: <file-id>`` in the
    response text; those labeled pairs are included as project-file references.
    """
    output = getattr(response, "output", None)
    references: list[OutputFileReference] = []
    seen: set[tuple[str | None, str]] = set()

    def add_reference(reference: OutputFileReference) -> None:
        key = (reference.container_id, reference.file_id)
        if key not in seen:
            seen.add(key)
            references.append(reference)
            return
        for index, existing in enumerate(references):
            if key == (existing.container_id, existing.file_id):
                if existing.filename is None and reference.filename is not None:
                    references[index] = OutputFileReference(
                        file_id=existing.file_id,
                        filename=reference.filename,
                        container_id=existing.container_id,
                    )
                return

    def visit(value: Any) -> None:
        if isinstance(value, Mapping):
            file_id = value.get("file_id")
            if isinstance(file_id, str) and file_id:
                container_id = value.get("container_id")
                if not isinstance(container_id, str) or not container_id:
                    container_id = None
                filename = value.get("filename")
                if not isinstance(filename, str) or not filename:
                    filename = None
                add_reference(
                    OutputFileReference(
                        file_id=file_id,
                        filename=filename,
                        container_id=container_id,
                    )
                )
            for child in value.values():
                visit(child)
            return
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            for child in value:
                visit(child)
            return

        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            visit(model_dump(mode="json", exclude_none=True))
            return
        to_dict = getattr(value, "to_dict", None)
        if callable(to_dict):
            visit(to_dict())
            return
        object_values = getattr(value, "__dict__", None)
        if isinstance(object_values, dict):
            visit(object_values)

    visit(output)
    structured_names = {
        _safe_filename(reference.filename, reference.file_id)
        for reference in references if reference.filename is not None
    }
    text = getattr(response, "output_text", None)
    if isinstance(text, str):
        for reference in _text_file_references(text):
            if reference.filename is not None and _safe_filename(
                reference.filename, reference.file_id,
            ) in structured_names:
                continue
            if not re.fullmatch(r"[A-Za-z0-9_-]+", reference.file_id):
                raise ValueError("Harness Download ID is malformed and has no authoritative structured reference.")
            add_reference(reference)
    return references


def download_output_files(
    project_files_client: Any,
    response: Any,
    output_dir: str | Path,
) -> list[Path]:
    """Download distinct response files into ``output_dir``.

    Project files use ``files.content``; code-interpreter container files use
    ``containers.files.content.retrieve``. Unsupported SDK operations raise a
    clear error rather than silently skipping a reference. Within each call,
    same-named uploads with identical content are saved once; different names
    or contents remain separate, and existing files are never overwritten.
    """
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    seen_downloads: set[tuple[str, bytes]] = set()

    for reference in enumerate_output_files(response):
        if reference.container_id:
            content_api = getattr(
                getattr(
                    getattr(project_files_client, "containers", None),
                    "files",
                    None,
                ),
                "content",
                None,
            )
            retrieve = getattr(content_api, "retrieve", None)
            if not callable(retrieve):
                raise UnsupportedFileDownloadError(
                    "This OpenAI SDK client does not expose container-file downloads "
                    "(containers.files.content.retrieve)."
                )
            payload = retrieve(
                file_id=reference.file_id,
                container_id=reference.container_id,
            )
        else:
            content_api = getattr(
                getattr(project_files_client, "files", None),
                "content",
                None,
            )
            if not callable(content_api):
                raise UnsupportedFileDownloadError(
                    "This OpenAI SDK client does not expose files.content downloads."
                )
            payload = content_api(reference.file_id)

        content = _read_download(payload)
        name = _safe_filename(reference.filename, reference.file_id)
        key = (name, sha256(content).digest())
        if key in seen_downloads:
            continue
        target = _non_overwriting_path(destination / name, reference.file_id)
        target.write_bytes(content)
        seen_downloads.add(key)
        downloaded.append(target)
    return downloaded


def _turn_result(response: Any) -> TurnResult:
    status = getattr(response, "status", None)
    response_id = getattr(response, "id", None)
    if status != "completed":
        raise ResponseStatusError(status, response_id)

    approval_requests: list[ApprovalRequest] = []
    for item in getattr(response, "output", ()) or ():
        if getattr(item, "type", None) != "mcp_approval_request":
            continue
        request_id = getattr(item, "id", None)
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("MCP approval request did not include an id.")
        approval_requests.append(
            ApprovalRequest(
                id=request_id,
                name=getattr(item, "name", None),
                arguments=getattr(item, "arguments", None),
                server_label=getattr(item, "server_label", None),
            )
        )

    messages = [
        item for item in (getattr(response, "output", ()) or ())
        if getattr(item, "type", None) == "message"
        and getattr(item, "role", None) == "assistant"
    ]
    if messages:
        final_content = getattr(messages[-1], "content", ()) or ()
        parts = [
            part.text for part in final_content
            if getattr(part, "type", None) == "output_text"
            and isinstance(getattr(part, "text", None), str)
        ]
        text = "".join(parts) if parts else None
    else:
        text = getattr(response, "output_text", None)
        if not isinstance(text, str):
            text = None
    metadata = getattr(response, "metadata", None)
    return TurnResult(
        response=response,
        status=status,
        text=text,
        approval_requests=tuple(approval_requests),
        metadata=metadata,
    )


def _read_download(payload: Any) -> bytes:
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, (bytearray, memoryview)):
        return bytes(payload)
    read = getattr(payload, "read", None)
    if callable(read):
        content = read()
        if isinstance(content, bytes):
            return content
        if isinstance(content, (bytearray, memoryview)):
            return bytes(content)
    content = getattr(payload, "content", None)
    if isinstance(content, bytes):
        return content
    if isinstance(content, (bytearray, memoryview)):
        return bytes(content)
    raise TypeError("The Foundry file download did not return byte content.")


def _safe_filename(filename: str | None, file_id: str) -> str:
    candidate = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if candidate in {"", ".", ".."}:
        candidate = f"{_safe_id(file_id)}.bin"
    return candidate


def _safe_id(file_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", file_id) or "file"


def _text_file_references(text: str) -> list[OutputFileReference]:
    file_label = re.compile(
        r"^\s*(?:[-*]\s*)?(?:\*\*)?File(?:\s+name)?(?:\*\*)?\s*:\s*(?:\*\*)?(.*?)\s*$",
        re.IGNORECASE,
    )
    id_label = re.compile(
        r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:Download\s+ID|File\s+ID)(?:\*\*)?\s*:\s*(?:\*\*)?(.*?)\s*$",
        re.IGNORECASE,
    )
    pending_filename: str | None = None
    references: list[OutputFileReference] = []

    for line in text.splitlines():
        file_match = file_label.match(line)
        if file_match:
            pending_filename = _strip_text_marker(file_match.group(1))
            continue
        id_match = id_label.match(line)
        if id_match:
            file_id = _strip_text_marker(id_match.group(1)).rstrip(".,;:")
            if file_id:
                references.append(
                    OutputFileReference(
                        file_id=file_id,
                        filename=pending_filename or None,
                    )
                )
            pending_filename = None
    return references


def _strip_text_marker(value: str) -> str:
    return value.strip().strip("`'\"<>* ")


def _non_overwriting_path(path: Path, file_id: str) -> Path:
    if not path.exists():
        return path
    suffixed = path.with_name(f"{path.stem}-{_safe_id(file_id)[:8]}{path.suffix}")
    if not suffixed.exists():
        return suffixed
    index = 2
    while True:
        candidate = suffixed.with_name(
            f"{suffixed.stem}-{index}{suffixed.suffix}"
        )
        if not candidate.exists():
            return candidate
        index += 1
