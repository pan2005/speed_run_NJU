# LMS Agent

本工程从 LMS 读取待办作业，整理题面资产，并用 Kimi 生成可审阅的解题草稿。它不会自动提交作业。

## Quick Start

1. 安装依赖：

```powershell
pip install -r requirements.txt
```

2. 复制 `.env.example` 为 `.env`，填写 `KIMI_API_KEY`。没有 Key 时仍可抓取 LMS 和生成缺题面提示。

3. 在 VS Code 中运行任务：

```text
Terminal -> Run Task -> LMS: Check and Draft Homework
```

或直接运行：

```powershell
.\run_lms_agent.ps1
```

## Manual Inputs

如果 LMS 只给出题号且系统找不到题面，可以把补充材料放进 `inputs\manual`：

- `inputs\manual\<作业ID>.txt`：直接粘贴题目文本
- `inputs\manual\<作业ID>.pdf`：放单页或少量页 PDF，系统会渲染为图片发给 Kimi
- `inputs\manual\<作业ID>.jpg/.png`：放截图，系统会直接发给 Kimi
- `inputs\manual\<作业ID>\manual_input.txt`：适合一次补多份材料

再次运行后会合并这些补充信息。

## Outputs

每次运行写入：

- `artifacts\latest\summary.md`
- 每个作业目录下的 `problem.json`
- 每个作业目录下的 `draft_solution.md`
- 每个作业目录下的 `review_notes.md`
- 需要补题时的 `needs_user_input.md`

## Token Safety

系统不会把整本教材发给模型。作业附件 PDF 会渲染为图片交给 Kimi；课程教材 PDF 默认只下载为候选资料，不会整本渲染或发送。`model_call_log.json` 会记录文本长度、估算 token 数和发送图片数量。

## Source Adapter Boundary

学校系统接入只需要实现 `lms_agent.sources.base.AssignmentSource`，输出标准 `AssignmentPackage`。后续换学校时，只新增一个 source adapter，不需要改 Kimi 写作业模块。
## PDF Output (New)

- Primary entry remains `artifacts\latest\index.html`.
- Each assignment folder now attempts to generate `result.pdf` from `result.md`.
- `result.html` is still generated as compatibility fallback output.
- If LaTeX dependencies are missing, the pipeline continues and HTML remains available.

Required binaries for PDF:
- `xelatex`
- `pdftocairo`

Optional env overrides:
- `PDF_RENDER_ENABLED=true|false`
- `PDF_FALLBACK_TO_HTML=true|false`
- `XELATEX_BIN=<absolute path>`
- `PDFTOCAIRO_BIN=<absolute path>`
