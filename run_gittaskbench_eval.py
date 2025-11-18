"""Batch evaluation driver for GitTaskBench outputs.

Scans a RepoMaster run directory; each task subdirectory is treated as
`output_dir` and passed to `gittaskbench.cli grade`, collecting exit codes and
optional last result entry. Optionally aggregates a final report.

Design:
- Output completeness validation is delegated entirely to GitTaskBench.
- Result root is auto-created.
- Optional aggregated report via `gittaskbench.cli eval`.

Usage examples:
python run_gittaskbench_eval.py --run-id RUN123 --gittaskbench-root GitTaskBench --make-report
python run_gittaskbench_eval.py --run-dir /abs/path/repomaster_runs/RUN123 --tasks repo_init,issue_fix --make-report
"""
from __future__ import annotations

import argparse
import os
import sys
import json
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, List, Optional, Tuple


SKIP_DIRS = {"input", "input_dataset", "__pycache__"}
SKIP_SUFFIX = {".log", ".py"}


def list_tasks(run_dir: Path) -> List[str]:
    tasks: List[str] = []
    if not run_dir.exists():
        return tasks
    for child in sorted(run_dir.iterdir()):
        if child.is_dir():
            tasks.append(child.name)
    return tasks


def ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


# Always pass the task directory directly as output_dir; GitTaskBench decides validity.


def read_task_multi_output(gittaskbench_root: Path, task: str) -> bool:
    return False


def run_grade_for_task(gittaskbench_root: Path, task: str, output_dir: Path, result_dir: Optional[Path], verbose: bool=False) -> int:
    # Pre-create result dir (if provided)
    if result_dir is not None:
        ensure_dir(result_dir)
    cmd = [
        sys.executable, "-m", "gittaskbench.cli", "grade",
        "--taskid", task,
        "--output_dir", str(output_dir.resolve()),
    ]
    if result_dir is not None:
        cmd += ["--result", str(result_dir.resolve())]
    if verbose:
        print("[CMD]", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(gittaskbench_root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(proc.stdout)
    return proc.returncode


def main():
    ap = argparse.ArgumentParser(description="Batch evaluate GitTaskBench outputs for a RepoMaster run")
    ap.add_argument("--run-id", help="Run batch ID (exclusive with --run-dir)")
    ap.add_argument("--run-dir", help="Direct path to run directory; overrides --run-id")
    ap.add_argument("--work-base", default=str(Path.cwd() / "repomaster_runs"), help="Base directory containing run batches")
    ap.add_argument("--gittaskbench-root", default="GitTaskBench", help="GitTaskBench root directory")
    ap.add_argument("--result-dir", default=None, help="Root for evaluation results; default bench_results/<run-id>")
    ap.add_argument("--tasks", default=None, help="Subset of tasks (comma separated); default all discovered")
    ap.add_argument("--make-report", action="store_true", help="Generate aggregated report via gittaskbench eval")
    ap.add_argument("--report-file", default=None, help="Optional explicit aggregated report output path")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    gittaskbench_root = Path(args.gittaskbench_root).resolve()
    if not (gittaskbench_root / "config").exists():
        print(f"[ERROR] GitTaskBench root missing config/: {gittaskbench_root}")
        sys.exit(2)

    if args.run_dir:
        run_dir = Path(args.run_dir).resolve()
    else:
        if not args.run_id:
            print("[ERROR] Need --run-dir or --run-id")
            sys.exit(2)
        run_dir = Path(args.work_base).resolve() / args.run_id

    if not run_dir.exists():
        print(f"[ERROR] Run directory not found: {run_dir}")
        sys.exit(2)

    # Task list resolution
    all_tasks = list_tasks(run_dir)
    if args.tasks:
        wanted = {t.strip() for t in args.tasks.split(',') if t.strip()}
        tasks = [t for t in all_tasks if t in wanted]
    else:
        tasks = all_tasks

    if not tasks:
        print("[WARN] No tasks discovered for this run")
        sys.exit(0)

    # Default result root: bench_results/<run-id>
    if args.result_dir:
        result_dir = Path(args.result_dir).resolve()
    else:
        if not args.run_id:
            print("[ERROR] Missing --result-dir and cannot derive without --run-id")
            sys.exit(2)
        result_dir = (Path.cwd() / "bench_results" / args.run_id).resolve()
    ensure_dir(result_dir)
    if args.verbose:
        print(f"[INFO] Using result root: {result_dir}")

    summary: List[Tuple[str, int]] = []
    task_details: List[dict] = []
    for task in tasks:
        task_dir = run_dir / task
        if args.verbose:
            print(f"\n=== Evaluating task: {task} @ {task_dir}")

        if args.dry_run:
            print(f"[DRY] Would evaluate: {task}, output_dir={task_dir}")
            summary.append((task, 0))
            continue

        # Always treat task_dir as output_dir (grading handles internal parsing)
        rc = run_grade_for_task(gittaskbench_root, task, task_dir, result_dir, verbose=args.verbose)
        summary.append((task, rc))
        # Capture path to result file and last JSON line (if any)
        result_path = None
        last_entry = None
        if result_dir is not None:
            result_path = (result_dir / task / "result.jsonl").resolve()
            if result_path.exists():
                try:
                    with open(result_path, 'r', encoding='utf-8') as rf:
                        lines = rf.readlines()
                        if lines:
                            last_entry = json.loads(lines[-1])
                except Exception:
                    last_entry = None
        task_details.append({
            "task": task,
            "rc": rc,
            "result_file": str(result_path) if result_path else None,
            "last_result": last_entry,
        })

    # Summary
    print("\n===== Evaluation Summary =====")
    ok = True
    for task, rc in summary:
        print(f"{task}: rc={rc}")
        if rc != 0:
            ok = False

    # Optional aggregated report generation
    if args.make_report and result_dir is not None:
        # 默认报告文件：<result_dir>/eval_report.txt
        if args.report_file:
            report_path = Path(args.report_file)
            if not report_path.parent.exists():
                ensure_dir(report_path.parent)
        else:
            report_path = (result_dir / "eval_report.txt").resolve()
            ensure_dir(report_path.parent)

        # 调用 eval
        cmd = [
            sys.executable, "-m", "gittaskbench.cli", "eval",
            "--result", str(result_dir.resolve()),
            "--output_file", str(report_path.resolve()),
        ]
        if args.verbose:
            print("[CMD]", " ".join(cmd))
        proc = subprocess.run(cmd, cwd=str(gittaskbench_root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        print(proc.stdout)
        print(f"Aggregated report generated: {report_path}")

    # Machine-readable batch summary JSON (if result_dir provided)
    if result_dir is not None:
        run_id = run_dir.name
        ensure_dir(result_dir)
        batch_summary_path = result_dir / f"batch_summary_{run_id}.json"
        batch_obj = {
            "run_id": run_id,
            "overall_ok": ok,
            "tasks": task_details,
        }
        try:
            with open(batch_summary_path, 'w', encoding='utf-8') as f:
                json.dump(batch_obj, f, ensure_ascii=False, indent=2)
            print(f"Batch summary JSON saved: {batch_summary_path}")
        except Exception as e:
            print(f"[WARN] Failed to write batch summary JSON: {e}")

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
