# RepoMaster × GitTaskBench Reproduction Guide (English)

English | [中文 README](README_zh.md)

## 1. Overview

This repository demonstrates and reproduces RepoMaster workflows on the GitTaskBench benchmark task set. In accordance with benchmark constraints, the web search portion of RepoMaster is skipped; two workflows are emphasized:
1. Repository retrieval / task orchestration (repository_agent).
2. Interactive code assistance (general_assistant).

Most glue code and documentation text were AI‑generated and then curated.

## 2. Directory Structure

```
RepoMaster_reproduction/
  RepoMaster/                # Submodule (upstream RepoMaster)
  GitTaskBench/              # Submodule (upstream GitTaskBench)
  run_repomaster_agent.py    # Orchestrates benchmark task + repo retrieval
  run_general_assistant.py   # Interactive code assistant interface
  run_gittaskbench_eval.py   # GitTaskBench grading/evaluation driver
  (optional local *_zh.py files ignored by .gitignore)
```

Both upstream projects are Git submodules for clean navigation; local edits remain private until you commit updated submodule pointers.

## 3. Environment Preparation

Use two isolated Python versions to reduce dependency friction:

| Component     | Python | Notes |
|---------------|--------|-------|
| RepoMaster    | 3.11   | Requires `.env` and API keys. |
| GitTaskBench  | 3.10   | Certain pinned deps prefer <3.11. |

Example with Conda:
```bash
cd RepoMaster_reproduction
conda create -y -n repomaster_env python=3.11
conda create -y -n gittask_env python=3.10

conda activate repomaster_env
pip install -r RepoMaster/requirements.txt

conda activate gittask_env
pip install -r GitTaskBench/requirements.txt
# Optional editable install:
pip install -e GitTaskBench
```

## 4. Configure `.env`

In `RepoMaster/configs/`:
```bash
cp RepoMaster/configs/env.example RepoMaster/configs/.env
```
Fill in: `SERPER_API_KEY`, `JINA_API_KEY`, `OPENAI_API_KEY` (if using OpenAI).

Privacy & security tips:
- Do not commit real keys; keep `.env` local or load via environment variables.
- Scrub logs before sharing if they might include request payloads or secrets.
- Consider an encrypted secrets manager for team workflows.

## 5. Quick Run Examples

```bash
# Run a RepoMaster task (repository_agent workflow)
conda activate repomaster_env
python run_repomaster_agent.py --task <TASK_ID> --api-type deepseek

# Launch interactive assistant (general_assistant workflow)
conda activate repomaster_env
python run_general_assistant.py --task <TASK_ID>

# Evaluate a completed run batch with GitTaskBench grading
conda activate gittask_env
python run_gittaskbench_eval.py --run-id <RUN_ID> --make-report
```

Adjust flags to match actual script options (see each script's `--help`).

## 6. License

Respect licenses inside each submodule (`RepoMaster/` and `GitTaskBench/`). This reproduction layer only provides auxiliary scripts and documentation.

---
Keep this English README synchronized with `README_zh.md` when making substantive changes.