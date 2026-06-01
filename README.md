# LMS Agent

NJU LMS homework workflow: review the LMS todo snapshot, confirm a route for each
assignment, extract questions when needed, generate Chinese drafts, and render one
PDF per assignment. The agent never submits homework automatically.

## Quick Start

1. Install dependencies:

```powershell
pip install -r requirements.txt
```

2. Copy `.env.example` to `.env`, then configure `KIMI_API_KEY` and
   `SOLVER_API_KEY`.

3. Start the interactive workflow:

```powershell
.\run_lms_agent_interactive.ps1
```

The script opens `artifacts\latest\index.html` after generation.

## Todo Review

After the LMS API snapshot is created, the interactive script starts a local review
page. For every assignment, edit the visible title, problem references, and question
description as needed, then select one required route:

- `text_full`: the edited description is complete and goes directly to DeepSeek.
- `problem_refs_only`: only references are known; add supplement text, images, or PDF.
- `attachment_extract`: extract questions from LMS attachments or manual supplements.
- `skip`: skip the assignment without calling a model or generating a PDF.

The page also accepts a pasted `supplement_text` block. You do not need to split it
into separate questions manually. The terminal blocks `continue` until every task has
a confirmed route.

Saved edits are written to `manual_task_overrides.json`. The original
`api_snapshot.json` is kept only for display and audit; it is never sent directly to a
model. Reviewer notes remain local.

## Model Responsibilities

- Kimi extracts a structured `question_list.json` from attachments and supplements.
- DeepSeek generates all user-facing answers in Simplified Chinese.
- DeepSeek fallback models remain in the DeepSeek family; Kimi never generates answers.

## Manual Inputs

Manual files are matched by assignment id:

- `inputs\manual\<assignment-id>.pdf`
- `inputs\manual\<assignment-id>.jpg`
- `inputs\manual\<assignment-id>.png`
- `inputs\manual\<assignment-id>\*`

PDF pages are rendered as images before extraction. Pasted text can be entered directly
in Todo Review.

## PDF Output

The primary entry is `artifacts\latest\index.html`. Each assignment PDF is written
independently to `artifacts\pdf_outbox`; there is no merged global PDF. A compatible
`result.html` and intermediate `result.md` remain in each assignment directory.

PDF rendering requires:

- `xelatex`
- `pdftocairo`

If a dependency is missing, the workflow continues with HTML fallback.

Optional overrides:

- `PDF_RENDER_ENABLED=true|false`
- `PDF_FALLBACK_TO_HTML=true|false`
- `PDF_OUTPUT_DIR=artifacts/pdf_outbox`
- `XELATEX_BIN=<absolute path>`
- `PDFTOCAIRO_BIN=<absolute path>`

## Source Adapter Boundary

School-system integrations implement `lms_agent.sources.base.AssignmentSource` and
return a standard `AssignmentPackage`. Course-material PDFs are downloaded only as
candidate resources; the agent does not send entire textbooks to a model.
