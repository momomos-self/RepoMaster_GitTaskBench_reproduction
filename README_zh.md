# RepoMaster × GitTaskBench 复现指南（中文）

英文版见 `README.md`。

## 1. 概览

本仓库用于在 GitTaskBench 基准任务集合上复现与演示 RepoMaster 的工作流程。按照 GitTaskBench 基准任务要求，跳过 RepoMaster 中网络搜索部分，执行仓库检索和代码助手两个工作流。（大部分代码和文本内容由AI完成）

## 2. 目录结构

```
RepoMaster_reproduction/
  RepoMaster/                # 子模块（上游 RepoMaster）
  GitTaskBench/              # 子模块（上游 GitTaskBench）
  run_repomaster_agent.py    # 仓库任务与检索编排脚本
  run_general_assistant.py   # 交互式代码助手界面
  run_gittaskbench_eval.py   # 基准评估驱动脚本
```

## 3. 环境准备

建议使用两个隔离 Python 版本：

| 组件 | Python 版本 | 说明 |
|------|------------|------|
| RepoMaster   | 3.11 | 需要填写 `.env` 配置与 API Key |
| GitTaskBench | 3.10 | 某些依赖版本更兼容 3.10 |

示例（Conda）：
```bash
# 在仓库根目录（避免暴露本机绝对路径）
cd RepoMaster_reproduction
conda create -y -n repomaster_env python=3.11
conda create -y -n gittask_env python=3.10

conda activate repomaster_env
pip install -r RepoMaster/requirements.txt

conda activate gittask_env
pip install -r GitTaskBench/requirements.txt
# 或：pip install -e GitTaskBench
```

## 4. 配置 `.env`

在 `RepoMaster/configs/`：
```bash
cp RepoMaster/configs/env.example RepoMaster/configs/.env
```
需要填写：`SERPER_API_KEY`、`JINA_API_KEY`、`OPENAI_API_KEY`（如果用 OpenAI）。

隐私与安全提示：
- 不要提交真实密钥到仓库（`.env` 保持在本地或使用环境变量）。
- 分享日志前清理可能包含请求或密钥的内容。
- 可以通过 shell `export` 或加密工具管理密钥。

## 5. 快速运行示例

```bash
# 运行 RepoMaster 示例任务
conda activate repomaster_env
python run_repomaster_agent.py --task <任务ID> --api-type deepseek

# 在 GitTaskBench 上评估
conda activate gittask_env
python run_gittaskbench_eval.py --benchmark-set basic
```

根据脚本实际参数自行调整。

## 6. 许可证

请分别遵循 RepoMaster 与 GitTaskBench 各自子模块内的 LICENSE；本复现层仅包含辅助脚本与说明。
