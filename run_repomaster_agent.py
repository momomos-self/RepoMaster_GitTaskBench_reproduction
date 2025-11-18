"""RepoMaster Repository Agent Runner

Summary:
    1. Read query.json for a task.
    2. Copy input files into workdir/<task>/input.
    3. Build one-line prompt with task, inputs, repo, output naming rule.
    4. Inject answers via stdin into RepoMaster launcher.
    5. Stream output to a per-task log.

Key flags:
    --task / --tasks        Select one task or multiple (comma) or 'all'.
    --run-id                Append batch ID to work directory root.
    --no-local-codebase     Disable local code_base acceleration.
    --resume                Skip tasks whose work directory already exists.
    --api-type              Forward model/provider hint to RepoMaster.

Usage examples:
    Single task:
        python run_repomaster_agent.py --task DeOldify_01 --api-type deepseek --run-id demo1

    All tasks with resume:
        python run_repomaster_agent.py --tasks all --resume --api-type deepseek --run-id batch_2025
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    # 兼容旧参数：既支持 --tasks 也支持 --task；--tasks 支持逗号分隔，仅取第一个
    p = argparse.ArgumentParser(description='Run RepoMaster repository_agent tasks (automatic stdin injection)')
    p.add_argument('--tasks', help='Comma-separated task names or all')
    p.add_argument('--task', help='Single task (exclusive with --tasks)')
    p.add_argument('--repomaster-root', default='RepoMaster', help='RepoMaster root directory')
    p.add_argument('--gittaskbench-root', default='GitTaskBench', help='GitTaskBench root directory')
    p.add_argument('--work-dir', default=str(Path.cwd() / 'repomaster_runs'), help='Base work directory')
    p.add_argument('--api-type', default=None, help='Pass-through to RepoMaster (deepseek/openai/basic)')
    p.add_argument('--run-id', default=None, help='Batch run identifier appended to work-dir')
    p.add_argument('--no-local-codebase', action='store_true', help='Disable local code_base acceleration')
    p.add_argument('--resume', action='store_true', help='Skip tasks whose work dir already exists')
    args = p.parse_args()

    # Discover tasks list
    def list_all_tasks(queries_root: Path) -> list[str]:
        if not queries_root.exists():
            return []
        tasks: list[str] = []
        for child in sorted(queries_root.iterdir()):
            if child.is_dir() and (child / 'query.json').exists():
                tasks.append(child.name)
        return tasks

    if args.task:
        task_list = [args.task.strip()]
    elif args.tasks:
        if args.tasks.strip().lower() == 'all':
            # Placeholder; will expand to all tasks after paths are resolved
            task_list = ['__ALL__']
        else:
            task_list = [t.strip() for t in args.tasks.split(',') if t.strip()]
    else:
        print('Missing task name: use --task or --tasks (comma or all)')
        sys.exit(2)

    # Resolve paths and construct work base
    repomaster_root = Path(args.repomaster_root).resolve()
    gittask_root = Path(args.gittaskbench_root).resolve()
    work_base = Path(args.work_dir)
    if args.run_id:
        work_base = work_base / args.run_id

    # If 'all' was requested, expand to full task list
    if len(task_list) == 1 and task_list[0] == '__ALL__':
        task_list = list_all_tasks(gittask_root / 'queries')
        if not task_list:
            print('No tasks found under queries (missing query.json)')
            sys.exit(2)

    final_rc = 0
    summary: list[tuple[str, int, Path]] = []

    resume_enabled = bool(getattr(args, 'resume', False))

    for task in task_list:
        print(f"\n===== Start task: {task} =====")
        workdir = work_base / task
        # Resume mode: skip if work directory already exists
        if resume_enabled and workdir.exists():
            logf = workdir / f"{task}-simple.log"
            print(f"⏭️  Resume mode: existing directory, skipping {task} -> {workdir}")
            summary.append((task, 0, logf if logf.exists() else workdir / f"{task}.log"))
            continue

        if workdir.exists():
            shutil.rmtree(workdir)
        workdir.mkdir(parents=True, exist_ok=True)

        # Read task query.json (must exist with repositories and optional file paths)
        qpath = gittask_root / 'queries' / task / 'query.json'
        if not qpath.exists():
            print('query.json not found:', qpath)
            summary.append((task, 2, workdir / f"{task}-simple.log"))
            final_rc = final_rc or 2
            continue

        q = json.loads(qpath.read_text(encoding='utf-8'))
        repos = q.get('repositories') or []
        if not repos:
            print('No repositories listed in query.json')
            summary.append((task, 2, workdir / f"{task}-simple.log"))
            final_rc = final_rc or 2
            continue
        first = repos[0]
        repo_value = None
        if isinstance(first, dict):
            repo_value = first.get('url') or first.get('path')
        else:
            repo_value = first
        if not repo_value:
            print('Missing url/path in repositories[0]')
            summary.append((task, 2, workdir / f"{task}-simple.log"))
            final_rc = final_rc or 2
            continue
        # Translate /GitTaskBench relative path if present; leave URL as-is for remote
        repository = repo_value
        if isinstance(repository, str) and repository.startswith('/GitTaskBench'):
            repository = str(Path(args.gittaskbench_root) / repository.replace('/GitTaskBench/', '').lstrip('/'))

        # Optionally substitute with local code_base clone (speeds up, avoids network fetch)
        use_local_codebase = not args.no_local_codebase
        try:
            code_base_root = (gittask_root / 'code_base')
            if use_local_codebase and code_base_root.exists():
                def find_local_repo(task_name: str, url_or_name: str) -> str | None:
                    # Rule 1: task prefix directory match (AnimeGANv3_01 -> AnimeGANv3)
                    prefix = task_name.split('_')[0]
                    cand = code_base_root / prefix
                    if cand.exists():
                        return str(cand.resolve())
                    # Rule 2: last URL path segment match
                    last = url_or_name.rstrip('/').split('/')[-1]
                    cand2 = code_base_root / last
                    if cand2.exists():
                        return str(cand2.resolve())
                    # Rule 3: fuzzy containment match
                    lower_last = last.lower()
                    lower_prefix = prefix.lower()
                    for d in code_base_root.iterdir():
                        if not d.is_dir():
                            continue
                        name = d.name.lower()
                        if lower_last in name or lower_prefix in name:
                            return str(d.resolve())
                    return None

                # Substitute only if repository is a URL or a missing local path
                repo_str = str(repository)
                is_url = repo_str.startswith('http://') or repo_str.startswith('https://')
                is_missing_local = (not is_url) and (not Path(repo_str).exists())
                if is_url or is_missing_local:
                    local_candidate = find_local_repo(task, repo_str)
                    if local_candidate:
                        print(f"⚡ Using local code_base: {local_candidate} (replacing {repo_str})")
                        repository = local_candidate
        except Exception:
            # 出错时不影响原始 repository 的使用
            pass

        task_description = q.get('task_description', f'Run task {task}') or ''

        # Copy input files if any
        input_dir = workdir / 'input'
        input_dir.mkdir(parents=True, exist_ok=True)
        file_paths = q.get('file_paths', {}) or {}
        inputs = file_paths.get('input_files') or []
        copied_paths: list[str] = []
        for inp in inputs:
            path_val = None
            if isinstance(inp, dict):
                path_val = inp.get('path')
            elif isinstance(inp, str):
                path_val = inp
            if not path_val:
                continue
            candidate = Path(path_val)
            if str(path_val).startswith('/GitTaskBench'):
                candidate = Path(args.gittaskbench_root) / str(path_val).replace('/GitTaskBench/', '').lstrip('/')
            if candidate.exists():
                dest = input_dir / candidate.name
                try:
                    if candidate.is_dir():
                        if dest.exists():
                            shutil.rmtree(dest)
                        shutil.copytree(candidate, dest)
                    else:
                        shutil.copy2(candidate, dest)
                    copied_paths.append(str(dest.resolve()))
                except Exception:
                    pass

        # Build one-line prompt: task / inputs / repository / output naming rule
        def sanitize(text: str) -> str:
            return ' '.join((text or '').strip().split())

        parts = []
        if task_description:
            parts.append(f"Task: {sanitize(task_description)}")
        if copied_paths:
            parts.append(f"Inputs: {'; '.join(copied_paths)}")
        parts.append(f"Repository: {repository}")
        parts.append("Output naming: use 'output' (single file: output.<ext>; multi-file: output/ directory)")
        task_line = ' | '.join(parts)

        # Build RepoMaster launch command
        launcher = repomaster_root / 'launcher.py'
        cmd = [
            sys.executable, str(launcher),
            '--mode', 'backend', '--backend-mode', 'repository_agent',
            '--work-dir', str(workdir)
        ]
        if args.api_type:
            cmd += ['--api-type', str(args.api_type)]

        # stdin injection sequence: task -> repo -> y/n -> (input path if y); print plan
        if copied_paths:
            need_input = 'y'
            input_path_to_pass = str(input_dir.resolve())
            print('\n>>> Will inject interactive answers:')
            print('>>> Prompt line:', task_line)
            print('>>> Repository:', repository)
            print('>>> Input provided:', need_input)
            print('>>> Input path:', input_path_to_pass)
            stdin_payload = (
                task_line + '\n' +
                str(repository) + '\n' +
                need_input + '\n' +
                input_path_to_pass + '\n'
            )
        else:
            need_input = 'n'
            print('\n>>> Will inject interactive answers:')
            print('>>> Prompt line:', task_line)
            print('>>> Repository:', repository)
            print('>>> Input provided:', need_input)
            stdin_payload = (
                task_line + '\n' +
                str(repository) + '\n' +
                need_input + '\n'
            )

        logfile = workdir / f"{task}-simple.log"
        with open(logfile, 'w', encoding='utf-8') as fh:
            proc = subprocess.Popen(
                cmd,
                cwd=str(repomaster_root),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT
            )
            try:
                assert proc.stdin is not None
                proc.stdin.write(stdin_payload.encode('utf-8'))
                proc.stdin.flush()
            except Exception:
                pass
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass

            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, b''):
                text = line.decode('utf-8', errors='replace')
                # Forward agent output verbatim
                print(text, end='')
                fh.write(text)
                fh.flush()

            rc = proc.wait()
            fh.write(f"\nProcess exited with code: {rc}\n")

        print('logfile:', logfile)
        # Final structured summary
        print('----- Task Summary -----')
        print('Task:', task)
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
