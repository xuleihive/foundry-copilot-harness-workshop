from pathlib import Path

import nbformat
import pytest

import execute_notebooks


def notebook_at(root: Path) -> Path:
    path = root / "notebooks/use_cases/example.ipynb"
    path.parent.mkdir(parents=True)
    nbformat.write(nbformat.v4.new_notebook(cells=[
        nbformat.v4.new_markdown_cell("# Test"),
        nbformat.v4.new_code_cell("print('original')"),
    ]), path)
    return path


def test_rehearsal_recreates_cleaned_output_directory(tmp_path, monkeypatch):
    path = notebook_at(tmp_path)
    monkeypatch.setattr(execute_notebooks, "ROOT", tmp_path)
    snapshot = tmp_path / "outputs/live-runs/cloud/use_cases-example.ipynb"

    class Client:
        def __init__(self, notebook, **kwargs):
            self.notebook = notebook
            self.callback = kwargs["on_cell_executed"]

        def execute(self):
            cell = self.notebook.cells[1]
            cell.execution_count = 1
            cell.outputs = [nbformat.v4.new_output("stream", name="stdout", text="original\n")]
            self.callback(cell=cell, cell_index=1)
            snapshot.unlink()
            snapshot.parent.rmdir()
            self.callback(cell=cell, cell_index=1)

    monkeypatch.setattr(execute_notebooks, "NotebookClient", Client)
    execute_notebooks.execute(path, kernel="test", in_place=True)
    saved = nbformat.read(path, 4)
    assert snapshot.is_file()
    assert saved.cells[1].source == "print('original')"
    assert saved.cells[1].outputs[0].text == "original\n"


def test_rehearsal_preserves_concurrent_source_edits(tmp_path, monkeypatch):
    path = notebook_at(tmp_path)
    monkeypatch.setattr(execute_notebooks, "ROOT", tmp_path)

    class Client:
        def __init__(self, notebook, **kwargs):
            self.notebook = notebook

        def execute(self):
            changed = nbformat.read(path, 4)
            changed.cells[1].source = "print('user edit')"
            nbformat.write(changed, path)

    monkeypatch.setattr(execute_notebooks, "NotebookClient", Client)
    with pytest.raises(RuntimeError, match="source changed"):
        execute_notebooks.execute(path, kernel="test", in_place=True)
    assert nbformat.read(path, 4).cells[1].source == "print('user edit')"
