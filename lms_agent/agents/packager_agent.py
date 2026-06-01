import html
import os
from pathlib import Path

from ..config import SETTINGS
from ..latex_renderer import LatexRenderer
from ..utils import ensure_dirs, safe_name, write_json


class PackagerAgent:
    def __init__(self, settings=SETTINGS):
        self.settings = settings
        self.latex = LatexRenderer(
            enabled=settings.pdf_render_enabled,
            fallback_to_html=settings.pdf_fallback_to_html,
            xelatex_bin=settings.xelatex_bin,
            pdftocairo_bin=settings.pdftocairo_bin,
        )

    def write_task(self, assignment_dir: Path, task: dict, result: dict, logs: dict) -> dict:
        assignment_dir.mkdir(parents=True, exist_ok=True)
        write_json(assignment_dir / "task.json", task)
        write_json(assignment_dir / "result.json", result)

        markdown = result.get("draft_markdown") or ""
        if result.get("result_kind") == "operation_plan":
            steps = result.get("action_plan") or []
            markdown = "# Operation Plan\n\n" + "\n".join(f"{i + 1}. {step}" for i, step in enumerate(steps))
        if result.get("needs_user_input"):
            missing = result.get("missing_inputs") or []
            detail = result.get("draft_markdown") or ""
            markdown = "# Needs User Input\n\n" + "\n".join(f"- {item}" for item in missing)
            if detail.strip():
                markdown += "\n\n## Detail\n\n" + detail.strip()
        if not markdown.strip():
            markdown = "# Empty Model Output\n\nNo usable result content was produced. Please rerun and check model_log.json."
        result_md_path = assignment_dir / "result.md"
        result_html_path = assignment_dir / "result.html"
        ensure_dirs(self.settings.pdf_output_dir)
        assignment_id = safe_name(str(task.get("assignment_id") or "unknown"), 40)
        assignment_title = safe_name(str(task.get("assignment_title") or "untitled"), 100)
        result_pdf_path = self.settings.pdf_output_dir / f"{assignment_id}_{assignment_title}.pdf"
        result_md_path.write_text(markdown + "\n", encoding="utf-8")
        skip_pdf_reason = {
            "skipped": "user_selected_skip",
            "needs_route_confirmation": "needs_route_confirmation",
        }.get(result.get("result_kind"))
        pdf_state = (
            {"status": "skipped", "error": "todo_review_pending"}
            if logs.get("stage") == "todo_only"
            else (
                {"status": "skipped", "error": skip_pdf_reason}
                if skip_pdf_reason
                else self.latex.render_markdown_to_pdf(markdown, result_pdf_path)
            )
        )
        result_html_path.write_text(self._markdown_to_html(task, markdown), encoding="utf-8")
        logs["pdf_render"] = pdf_state
        write_json(assignment_dir / "model_log.json", logs)

        sources_lines = ["# Sources", ""]
        for src in task.get("source_files", []):
            sources_lines.append(
                f"- {src.get('kind')}: {src.get('name')} | downloaded={src.get('downloaded')} | {src.get('path')}"
            )
        if task.get("assets"):
            sources_lines.extend(["", "## Image Assets", ""])
            for asset in task["assets"]:
                sources_lines.append(f"- {asset.get('description')} | {asset.get('path')}")
        (assignment_dir / "sources.md").write_text("\n".join(sources_lines) + "\n", encoding="utf-8")
        return {
            "assignment_dir": str(assignment_dir),
            "title": task.get("assignment_title"),
            "course": task.get("course"),
            "deadline": task.get("deadline"),
            "task_type": task.get("task_type"),
            "needs_user_input": bool(result.get("needs_user_input")),
            "service_unavailable": result.get("result_kind") == "service_unavailable",
            "result_kind": result.get("result_kind"),
            "question_total": int(result.get("question_total") or 0),
            "question_solved": int(result.get("question_solved") or 0),
            "question_failed": int(result.get("question_failed") or 0),
            "service_unavailable_questions": int(result.get("service_unavailable_questions") or 0),
            "result_md": str(result_md_path),
            "result_html": str(result_html_path),
            "result_pdf": str(result_pdf_path),
            "pdf_generated": pdf_state.get("status") == "ok" and result_pdf_path.exists(),
            "pdf_error": pdf_state.get("error") or None,
            "missing_inputs": result.get("missing_inputs") or [],
        }

    def write_summary(self, latest_dir: Path, cards: list[dict]) -> None:
        lines = ["# LMS Task Summary", ""]
        if not cards:
            lines.append("No pending LMS tasks.")
        for i, card in enumerate(cards, 1):
            lines.extend(
                [
                    f"## {i}. {card['title']}",
                    f"- Course: {card['course']}",
                    f"- Deadline: {card['deadline']}",
                    f"- Type: {card['task_type']}",
                    f"- Result kind: {card['result_kind']}",
                    f"- Need user input: {'yes' if card['needs_user_input'] else 'no'}",
                    f"- Model service issue: {'yes' if card.get('service_unavailable') else 'no'}",
                    f"- Questions: total={card.get('question_total', 0)}, solved={card.get('question_solved', 0)}, failed={card.get('question_failed', 0)}",
                    f"- PDF generated: {'yes' if card.get('pdf_generated') else 'no'}",
                    f"- PDF: {card['result_pdf']}",
                    f"- PDF error: {card.get('pdf_error') or '(none)'}",
                    f"- Markdown: {card['result_md']}",
                    f"- HTML: {card['result_html']}",
                    "",
                ]
            )
        (latest_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    def write_index(self, latest_dir: Path, cards: list[dict]) -> Path:
        cards_html = []
        for card in cards:
            result_html_rel = Path(card["result_html"]).resolve().relative_to(latest_dir.resolve())
            result_pdf_rel = Path(os.path.relpath(Path(card["result_pdf"]).resolve(), latest_dir.resolve()))
            missing = "".join(f"<li>{html.escape(item)}</li>" for item in card.get("missing_inputs", []))
            missing_block = f"<ul>{missing}</ul>" if missing else "<p>None.</p>"
            pdf_block = (
                f'<p><a href="{html.escape(str(result_pdf_rel).replace("\\\\", "/"))}">Open PDF result</a></p>'
                if card.get("pdf_generated")
                else f'<p><strong>PDF:</strong> unavailable ({html.escape(card.get("pdf_error") or "unknown error")})</p>'
            )
            cards_html.append(
                f"""
<article class="card">
  <h2>{html.escape(card['title'] or '')}</h2>
  <p><strong>Course:</strong> {html.escape(card['course'] or '')}</p>
  <p><strong>Deadline:</strong> {html.escape(card['deadline'] or '')}</p>
  <p><strong>Type:</strong> {html.escape(card['task_type'] or '')}</p>
  <p><strong>Need user input:</strong> {"Yes" if card['needs_user_input'] else "No"}</p>
  <p><strong>Model service issue:</strong> {"Yes" if card.get('service_unavailable') else "No"}</p>
  <p><strong>Questions:</strong> total={card.get('question_total', 0)}, solved={card.get('question_solved', 0)}, failed={card.get('question_failed', 0)}</p>
  {pdf_block}
  <p><a href="{html.escape(str(result_html_rel).replace('\\', '/'))}">Open HTML result</a></p>
  <details><summary>Missing inputs</summary>{missing_block}</details>
</article>
"""
            )
        page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>LMS Task Index</title>
  <style>
    body {{ margin: 0; font-family: "Segoe UI", sans-serif; background: #f5f7fb; color: #1b2430; }}
    main {{ max-width: 1000px; margin: 0 auto; padding: 24px; }}
    h1 {{ margin: 0 0 16px 0; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }}
    .card {{ background: #fff; border: 1px solid #dce3ee; border-radius: 10px; padding: 14px; }}
    a {{ color: #1353d2; }}
  </style>
</head>
<body>
  <main>
    <h1>LMS Tasks ({len(cards)})</h1>
    <div class="grid">
      {''.join(cards_html)}
    </div>
  </main>
</body>
</html>"""
        index_path = latest_dir / "index.html"
        index_path.write_text(page, encoding="utf-8")
        return index_path

    def _markdown_to_html(self, task: dict, markdown: str) -> str:
        title = html.escape(f"{task.get('course', '')} - {task.get('assignment_title', '')}")
        body = "<br>".join(html.escape(line) for line in markdown.splitlines())
        return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <script>
    window.MathJax = {{
      tex: {{
        inlineMath: [['$', '$'], ['\\\\(', '\\\\)']],
        displayMath: [['$$', '$$'], ['\\\\[', '\\\\]']],
        processEscapes: true
      }}
    }};
  </script>
  <script async src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
  <style>
    body {{ margin: 0; background: #f5f7fb; font-family: "Segoe UI", sans-serif; color: #1a1a1a; }}
    main {{ max-width: 900px; margin: 20px auto; background: #fff; border: 1px solid #dde4ef; padding: 20px; }}
    .content {{ white-space: pre-wrap; line-height: 1.65; }}
  </style>
</head>
<body>
  <main>
    <h1>{title}</h1>
    <div class="content">{body}</div>
  </main>
</body>
</html>"""
