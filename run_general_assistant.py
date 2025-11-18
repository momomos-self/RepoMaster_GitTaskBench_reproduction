"""RepoMaster General Assistant Runner

Steps:
    1. Read query.json for each selected task.
    2. Copy input files into workdir/<task>/input.
    3. Build a one-line task description prompt (task, inputs, repo, output rule).
    4. Launch RepoMaster general_assistant and inject the prompt once.
    5. Optionally auto-send 'quit' after detecting task result.

Key flags:
    --task / --tasks    Single or multiple tasks (comma / all)
    --run-id            Append batch ID below work-dir
    --no-local-codebase Do not replace repo with local code_base clone
    --no-auto-quit      Keep assistant session open after result
    --resume-by-log     Skip task if marker log file already exists

Usage:
    python run_general_assistant.py --task Eparse_02 --api-type deepseek --run-id demo1
    python run_general_assistant.py --tasks all --no-auto-quit --run-id batch1
"""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def find_local_repo(code_base_root: Path, task_name: str, url_or_name: str) -> str | None:
    """Try to resolve a local repository path under code_base matching the task or URL."""
    if not code_base_root.exists():
        return None
    prefix = task_name.split('_')[0]
    # Rule 1: direct prefix match (TaskPrefix_XY -> TaskPrefix/)
    cand = code_base_root / prefix
    if cand.exists():
        return str(cand.resolve())
    # Rule 2: last URL/path segment match
    last = url_or_name.rstrip('/').split('/')[-1]
    cand2 = code_base_root / last
    if cand2.exists():
        return str(cand2.resolve())
    # Rule 3: fuzzy containment of prefix or last segment
    lower_last = last.lower()
    lower_prefix = prefix.lower()
    for d in code_base_root.iterdir():
        if not d.is_dir():
            continue
        name = d.name.lower()
        if lower_last in name or lower_prefix in name:
            return str(d.resolve())
    return None


def main():
    p = argparse.ArgumentParser(description='Run RepoMaster general_assistant over one or many tasks')
    p.add_argument('--tasks', help='Task names comma-separated or all')
    p.add_argument('--task', help='Single task name (exclusive with --tasks)')
    p.add_argument('--repomaster-root', default='RepoMaster', help='RepoMaster root')
    p.add_argument('--gittaskbench-root', default='GitTaskBench', help='GitTaskBench root')
    p.add_argument('--work-dir', default=str(Path.cwd() / 'repomaster_runs'), help='Base work directory')
    p.add_argument('--api-type', default=None, help='Pass through to RepoMaster (e.g. deepseek/openai/basic)')
    p.add_argument('--run-id', default=None, help='Run batch ID appended to work-dir')
    p.add_argument('--no-auto-quit', action='store_true', help='Do not send quit after task result')
    p.add_argument('--no-local-codebase', action='store_true', help='Disable local code_base acceleration')
    p.add_argument('--resume', action='store_true', help='Reuse existing dirs (does not skip by default)')
    p.add_argument('--resume-by-log', action='store_true', help='Skip task if marker log already exists')
    p.add_argument('--resume-marker', default='DeOldify_03-general.log', help='Marker file name for completion')
    args = p.parse_args()

    repomaster_root = Path(args.repomaster_root).resolve()
    gittask_root = Path(args.gittaskbench_root).resolve()

    work_base = Path(args.work_dir)
    if args.run_id:
        work_base = work_base / args.run_id
    # Discover tasks list
    def list_all_tasks(queries_root: Path) -> list[str]:
        if not queries_root.exists():
            return []
        items: list[str] = []
        for child in sorted(queries_root.iterdir()):
            if child.is_dir() and (child / 'query.json').exists():
                items.append(child.name)
        return items

    if args.task:
        task_list = [args.task.strip()]
    elif args.tasks:
        if args.tasks.strip().lower() == 'all':
            task_list = list_all_tasks(gittask_root / 'queries')
        else:
            task_list = [t.strip() for t in args.tasks.split(',') if t.strip()]
    else:
        print('Missing task name: use --task or --tasks (comma or all)')
        sys.exit(2)

    final_rc = 0
    summary: list[tuple[str, int, Path]] = []

    for task in task_list:
        print(f"\n===== Start task: {task} =====")
        workdir = work_base / task
        # If directory exists, reuse it (unless user cleaned manually)
        if workdir.exists():
            print(f"🔁 Reusing existing task directory: {workdir}")
        else:
            workdir.mkdir(parents=True, exist_ok=True)

        # Resume-by-log: skip if marker file present
        if getattr(args, 'resume_by_log', False):
            marker = (workdir / args.resume_marker)
            if marker.exists():
                print(f"⏭️  Marker file found, skipping execution: {marker}")
                logf = workdir / f"{task}-general.log"
                summary.append((task, 0, logf if logf.exists() else workdir))
                continue
            else:
                print(f"▶️  No marker file detected; proceeding: {marker}")

        # Read query.json for task description / repository / input files
        qpath = gittask_root / 'queries' / task / 'query.json'
        if not qpath.exists():
            print('query.json not found:', qpath)
            summary.append((task, 2, workdir))
            final_rc = final_rc or 2
            continue
        q = json.loads(qpath.read_text(encoding='utf-8'))

        task_description = q.get('task_description', f'Run task {task}') or ''
        repos = q.get('repositories') or []
        repository: str | None = None
        if repos:
            first = repos[0]
            if isinstance(first, dict):
                repository = first.get('url') or first.get('path')
            else:
                repository = first
        if repository and isinstance(repository, str) and repository.startswith('/GitTaskBench'):
            repository = str(Path(args.gittaskbench_root) / repository.replace('/GitTaskBench/', '').lstrip('/'))

        # Try to substitute repository with local code_base clone if available
        if repository and not args.no_local_codebase:
            repo_str = str(repository)
            is_url = repo_str.startswith('http://') or repo_str.startswith('https://')
            is_missing_local = (not is_url) and (not Path(repo_str).exists())
            local = find_local_repo(gittask_root / 'code_base', task, repo_str) if (is_url or is_missing_local) else None
            if local:
                print(f"⚡ Using local code_base for speed: {local} (replacing {repo_str})")
                repository = local

        # Copy input files
        input_dir = workdir / 'input'
        input_dir.mkdir(parents=True, exist_ok=True)
        copied_paths: list[str] = []
        file_paths = q.get('file_paths', {}) or {}
        inputs = file_paths.get('input_files') or []
        for inp in inputs:
            path_val = inp.get('path') if isinstance(inp, dict) else (inp if isinstance(inp, str) else None)
            if not path_val:
                continue
            src = Path(path_val)
            if str(path_val).startswith('/GitTaskBench'):
                src = Path(args.gittaskbench_root) / str(path_val).replace('/GitTaskBench/', '').lstrip('/')
            if not src.exists():
                continue
            dst = input_dir / src.name
            try:
                # If destination already exists, reuse without overwrite
                if dst.exists():
                    copied_paths.append(str(dst.resolve()))
                else:
                    if src.is_dir():
                        if dst.exists():
                            shutil.rmtree(dst)
                        shutil.copytree(src, dst)
                    else:
                        if dst.exists():
                            dst.unlink()
                        shutil.copy2(src, dst)
                    copied_paths.append(str(dst.resolve()))
            except Exception:
                pass

        def sanitize(text: str) -> str:
            return ' '.join((text or '').strip().split())

        # Build task description line (task / inputs / repo / output rule)
        parts: list[str] = []
        if task_description:
            parts.append(f"Task: {sanitize(task_description)}")
        if copied_paths:
            parts.append(f"Inputs: {'; '.join(copied_paths)}")
        if repository:
            parts.append(f"Repository: {repository}")
        parts.append(
            "Output naming: place final result in this work directory named 'output' (single file: output.<ext>; multi-file: output/ directory)."
        )
        task_line = ' | '.join(parts)

        # Launch general_assistant backend
        launcher = repomaster_root / 'launcher.py'
        cmd = [
            sys.executable, str(launcher),
            '--mode', 'backend', '--backend-mode', 'general_assistant',
            '--work-dir', str(workdir)
        ]
        if args.api_type:
            cmd += ['--api-type', str(args.api_type)]

        print('\n>>> Will inject task description when assistant prompts:')
        print('>>> Prompt line:', task_line)

        logfile = workdir / f"{task}-general.log"
        with open(logfile, 'w', encoding='utf-8') as fh:
            proc = subprocess.Popen(
                cmd,
                cwd=str(repomaster_root),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=1
            )

            sent_task = False
            sent_quit = False

            def _write_line(payload: str):
                try:
                    if proc.stdin:
                        proc.stdin.write((payload + '\n').encode('utf-8'))
                        proc.stdin.flush()
                except Exception:
                    pass

            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, b''):
                text = raw.decode('utf-8', errors='replace')
                print(text, end='')
                fh.write(text)
                fh.flush()

                low = text.lower()

                # Inject task description
                if (not sent_task) and (
                    ('请输入您的编程任务描述' in text) or ('programming task description' in low) or ('编程助手已就绪' in text) or ('编程任务描述' in text)
                ):
                    _write_line(task_line)
                    sent_task = True
                    continue

                # Auto-quit after result unless disabled
                if (not args.no_auto_quit) and (not sent_quit) and (
                    ('任务结果' in text) or ('任务执行结果' in text) or ('task result' in low) or ('task execution result' in low)
                ):
                    _write_line('quit')
                    sent_quit = True
                    # 继续读到进程退出

            rc = proc.wait()
            fh.write(f"\nProcess exited with code: {rc}\n")

        print('logfile:', logfile)
        print('----- Task Summary -----')
        print('Task:', task)
        if repository:
            print('Repository:', repository)
        if copied_paths:
            print('Input dir:', str(input_dir.resolve()))
            print('Input file count:', len(copied_paths))
        else:
            print('Input: none')
        print('Exit code:', rc)
        print('----------------------')

        summary.append((task, rc, logfile))
        if rc != 0 and final_rc == 0:
            final_rc = rc

    print('\n===== Task Summary =====')
    for t, rc, logf in summary:
        print(f"{t}: rc={rc} log={logf}")
    sys.exit(final_rc)


if __name__ == '__main__':
    main()
