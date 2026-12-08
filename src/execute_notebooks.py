"""Execute selected workshop notebooks in fresh kernels using the configured project."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import nbformat
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]


def execute(path: Path, *, kernel: str, in_place: bool) -> None:
    notebook = nbformat.read(path, 4)
    original_code = [(cell.id, cell.source) for cell in notebook.cells if cell.cell_type == "code"]
    snapshot = ROOT / "outputs/live-runs/cloud" / f"{path.parent.name}-{path.name}"

    def save_snapshot(cell=None, cell_index=None, **kwargs):
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        nbformat.write(notebook, snapshot)
        if cell_index is not None:
            print(f"CELL {path.name} {cell_index}", flush=True)

    print(f"START {path.relative_to(ROOT)}", flush=True)

    try:
        NotebookClient(
            notebook,
            timeout=600,
            kernel_name=kernel,
            resources={"metadata": {"path": str(path.parent)}},
            on_cell_executed=save_snapshot,
        ).execute()
    except Exception:
        save_snapshot()
        raise

    save_snapshot()

    if in_place:
        current = nbformat.read(path, 4)
        current_code = [(cell.id, cell.source) for cell in current.cells if cell.cell_type == "code"]
        if current_code != original_code:
            raise RuntimeError(f"Notebook source changed during execution; result preserved at {snapshot}")

        executed = {cell.id: cell for cell in notebook.cells if cell.cell_type == "code"}
        for cell in current.cells:
            if cell.cell_type != "code":
                continue

            previous = executed[cell.id]
            cell.outputs = previous.outputs
            cell.execution_count = previous.execution_count
            cell.metadata = previous.metadata

        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        current.metadata["workshop_rehearsal"] = {"utc": stamp, "mode": "live", "executed": True}

        intro = current.cells[0].source.split("\n\n> **已保存的真實執行輸出**", 1)[0]
        current.cells[0].source = intro + (
            f"\n\n> **已保存的真實執行輸出**：{stamp} 的 Foundry Agent 執行記錄；"
            "重新執行會產生新的 conversation。本人審批、正式渲染批准、來源與 Portal 核對若顯示待辦，仍未完成。"
        )
        nbformat.write(current, path)

    print(f"EXECUTED {path.name}; snapshot={snapshot}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="在乾淨 kernel 執行指定的真實 Foundry 實驗，不代替本人批准。")
    parser.add_argument("notebooks", nargs="+", help="相對於 notebooks/ 的檔案路徑")
    parser.add_argument("--kernel", default="foundry-harness")
    parser.add_argument("--in-place", action="store_true", help="將實際輸出保存回教材 Notebook")
    args = parser.parse_args()

    for relative in args.notebooks:
        path = (ROOT / "notebooks" / relative).resolve()
        if not path.is_relative_to(ROOT / "notebooks") or path.suffix != ".ipynb" or not path.is_file():
            raise ValueError(f"不是工作坊 Notebook：{relative}")

        execute(path, kernel=args.kernel, in_place=args.in_place)


if __name__ == "__main__":
    main()
