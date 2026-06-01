import shutil
from collections.abc import Callable
from pathlib import Path

from ..config import SETTINGS
from ..utils import ensure_dirs, local_time, write_json
from ..sources.nju_lms import NJULMSSource
from ..providers.kimi import KimiProvider
from .packager_agent import PackagerAgent


ProgressCallback = Callable[[str, int, str], None]
ROUTE_MODES = {"text_full", "problem_refs_only", "attachment_extract", "skip"}


class Orchestrator:
    def __init__(self, settings=SETTINGS, source=None):
        self.settings = settings
        self.source = source or NJULMSSource(settings)
        self.packager = PackagerAgent(settings)
        self.kimi = KimiProvider(settings)

    def run(self, progress: ProgressCallback | None = None, stage: str = "full") -> dict:
        def emit(stage: str, percent: int, message: str):
            if progress:
                progress(stage, percent, message)

        emit("INIT", 5, "Preparing workspace")
        ensure_dirs(
            self.settings.latest,
            self.settings.materials,
            self.settings.manual_inputs,
            self.settings.edge_profile,
        )
        if stage in {"full", "todo"} and self.settings.latest.exists():
            resolved = self.settings.latest.resolve()
            root = self.settings.root.resolve()
            if root not in resolved.parents:
                raise RuntimeError(f"Refusing to clean unexpected path: {resolved}")
            shutil.rmtree(resolved)
        ensure_dirs(self.settings.latest)

        if stage == "draft":
            return self._run_draft_only(emit)
        if stage == "todo":
            return self._run_todo_only(emit)

        return self._run_full(emit)

    def _run_todo_only(self, emit: ProgressCallback) -> dict:
        emit("FETCH", 20, "Fetching todo list from LMS")
        packages, raw = self.source.collect()
        cards = []
        for idx, package in enumerate(packages, 1):
            emit("ROUTE", 20 + idx, f"Preparing task {idx}/{len(packages)}")
            task = self._build_task(package)
            write_json(Path(package.assignment_dir) / "task.json", task)
            write_json(
                Path(package.assignment_dir) / "api_snapshot.json",
                {"todo": package.todo, "activity": package.activity, "sources": package.sources},
            )
            placeholder = {
                "title": task["assignment_title"],
                "result_kind": "todo_only",
                "needs_user_input": False,
                "missing_inputs": [],
                "action_plan": [],
                "draft_markdown": "Draft not generated yet.",
                "notes": [],
            }
            card = self.packager.write_task(package.assignment_dir, task, placeholder, {"stage": "todo_only"})
            cards.append(card)
        emit("SUMMARY", 88, "Writing summary and index")
        write_json(self.settings.latest / "raw_lms_payload.json", raw)
        self.packager.write_summary(self.settings.latest, cards)
        index_path = self.packager.write_index(self.settings.latest, cards)
        emit("DONE", 100, "Todo generation completed")
        return {"count": len(cards), "index_path": str(index_path), "cards": cards}

    def _run_draft_only(self, emit: ProgressCallback) -> dict:
        if not self.settings.latest.exists():
            raise RuntimeError("No latest todo snapshot found. Run todo stage first.")
        task_files = sorted(self.settings.latest.glob("*/task.json"))
        if not task_files:
            raise RuntimeError("No task.json found under artifacts/latest. Run todo stage first.")
        cards = []
        total = len(task_files)
        for idx, task_file in enumerate(task_files, 1):
            assignment_dir = task_file.parent
            task = self._load_task(assignment_dir)
            base = 20 + int(55 * (idx - 1) / total)
            emit("ROUTE", base + 2, f"Routing task {idx}/{total}")
            card = self._solve_single_task(task, assignment_dir, emit, base, idx, total)
            cards.append(card)
        emit("SUMMARY", 88, "Writing summary and index")
        self.packager.write_summary(self.settings.latest, cards)
        index_path = self.packager.write_index(self.settings.latest, cards)
        emit("DONE", 100, "Completed")
        return {"count": len(cards), "index_path": str(index_path), "cards": cards}

    def _run_full(self, emit: ProgressCallback) -> dict:
        emit("MODEL", 12, "Checking Kimi model availability")
        model_info = self.kimi.check_model_availability()
        if model_info.get("error"):
            emit("MODEL", 14, f"Kimi model check warning: {model_info['error']}")
        elif not model_info.get("model_visible"):
            emit("MODEL", 14, "Requested Kimi model not listed; fallback chain will be used")

        emit("FETCH", 20, "Fetching todo list from LMS")
        packages, raw = self.source.collect()
        cards = []

        total = len(packages) if packages else 1
        for idx, package in enumerate(packages, 1):
            task = self._build_task(package)
            base = 20 + int(55 * (idx - 1) / total)
            card = self._solve_single_task(task, Path(package.assignment_dir), emit, base, idx, total, model_info=model_info)
            cards.append(card)

        emit("SUMMARY", 88, "Writing summary and index")
        write_json(self.settings.latest / "raw_lms_payload.json", raw)
        self.packager.write_summary(self.settings.latest, cards)
        index_path = self.packager.write_index(self.settings.latest, cards)

        emit("DONE", 100, "Completed")
        return {"count": len(cards), "index_path": str(index_path), "cards": cards}

    def _solve_single_task(
        self,
        task: dict,
        assignment_dir: Path,
        emit: ProgressCallback,
        base: int,
        idx: int,
        total: int,
        model_info: dict | None = None,
    ) -> dict:
        emit("ROUTE", base + 2, f"Routing task {idx}/{total}")
        manual_inputs = self._load_manual_inputs(assignment_dir)
        manual_assets = self._load_manual_assets(task, assignment_dir)
        task["manual_question_inputs"] = manual_inputs
        if manual_assets:
            task["assets"] = list(task.get("assets") or []) + manual_assets
        route_mode = str(task.get("route_mode") or "").strip()
        if route_mode not in ROUTE_MODES:
            task["task_type"] = "needs_route_confirmation"
            result = {
                "title": task["assignment_title"],
                "result_kind": "needs_route_confirmation",
                "needs_user_input": True,
                "missing_inputs": ["Please confirm the task route in the Todo Review page before generating a draft."],
                "action_plan": [],
                "draft_markdown": "",
                "notes": [],
            }
            classify_log = {"skipped": True, "reason": "needs_route_confirmation"}
            result_log = {"skipped": True, "reason": "needs_route_confirmation"}
        elif route_mode == "skip":
            task["task_type"] = "skipped"
            result = {
                "title": task["assignment_title"],
                "result_kind": "skipped",
                "needs_user_input": False,
                "missing_inputs": [],
                "action_plan": [],
                "draft_markdown": "# Skipped\n\nThis task was skipped during Todo Review.",
                "notes": [],
            }
            classify_log = {"skipped": True, "reason": "user_selected_skip"}
            result_log = {"skipped": True, "reason": "user_selected_skip"}
        elif route_mode == "text_full":
            task["task_type"] = "general_homework"
            classify_log = {"skipped": True, "reason": "user_confirmed_text_full"}
            if not str(task.get("description") or "").strip():
                result = self._needs_user_input(task, ["Please provide the complete question text in Todo Review."])
                result_log = {"skipped": True, "reason": "missing_full_text"}
            else:
                emit("GENERATE", base + 18, f"Generating text draft with DeepSeek {idx}/{total}")
                result, result_log = self.kimi.build_result(self._model_input(task, manual_inputs))
        else:
            task["task_type"] = "attachment_problem"
            classify_log = {"skipped": True, "reason": f"user_confirmed_{route_mode}"}
            supplement_text = str(task.get("supplement_text") or "").strip()
            if manual_inputs:
                result, result_log = self._solve_manual_only_task(
                    self._model_input(task, manual_inputs), assignment_dir, emit, base, idx, total
                )
            elif route_mode == "problem_refs_only" and not supplement_text and not task["assets"]:
                result = self._needs_user_input(
                    task,
                    [
                        "Only problem references are available. Add supplement text or place images/PDF "
                        f"under {self.settings.manual_inputs} using assignment id {task.get('assignment_id')}."
                    ],
                )
                result_log = {"skipped": True, "reason": "problem_refs_missing_supplement"}
            elif not supplement_text and not task["assets"]:
                result = self._needs_user_input(task, ["No attachment or supplement text is available for question extraction."])
                result_log = {"skipped": True, "reason": "missing_extraction_material"}
            else:
                result, result_log = self._solve_attachment_task(
                    self._model_input(task, manual_inputs), assignment_dir, emit, base, idx, total
                )
        emit("WRITE", base + 26, f"Writing task output {idx}/{total}")
        logs = {"model_check": model_info or {}, "classification": classify_log, "generation": result_log}
        return self.packager.write_task(assignment_dir, task, result, logs)

    def _model_input(self, task: dict, manual_inputs: dict) -> dict:
        return {
            "course": task["course"],
            "assignment_title": task["assignment_title"],
            "deadline": task["deadline"],
            "task_type": task["task_type"],
            "description": task["description"],
            "problem_refs": task["classification"]["problem_refs"],
            "source_files": task["source_files"],
            "assets": task["assets"],
            "manual_question_inputs": manual_inputs,
            "supplement_text": task.get("supplement_text", ""),
        }

    def _needs_user_input(self, task: dict, missing_inputs: list[str]) -> dict:
        return {
            "title": task["assignment_title"],
            "result_kind": "needs_user_input",
            "needs_user_input": True,
            "missing_inputs": missing_inputs,
            "action_plan": [],
            "draft_markdown": "",
            "notes": [],
        }

    def _solve_attachment_task(self, model_input: dict, assignment_dir: Path, emit: ProgressCallback, base: int, idx: int, total: int):
        emit("EXTRACT", base + 20, f"Extracting question list {idx}/{total}")
        questions, extract_log = self.kimi.extract_questions(model_input)
        write_json(assignment_dir / "question_list.json", {"questions": questions})
        question_dir = assignment_dir / "questions"
        ensure_dirs(question_dir)
        emit("EXTRACT", base + 21, f"Detected {len(questions)} question(s)")
        solved = 0
        failed = 0
        question_logs = [extract_log]
        sections: list[str] = []
        for q_idx, question in enumerate(questions, 1):
            emit("SOLVE", base + 20 + min(20, q_idx * 4), f"Solving question {q_idx}/{len(questions)}")
            q_result, q_log = self.kimi.solve_question(model_input, question, questions)
            question_logs.append(q_log)
            qid = str(question.get("qid") or f"q{q_idx}")
            q_md = question_dir / f"{qid}.md"
            q_json = question_dir / f"{qid}.json"
            q_markdown = q_result.get("draft_markdown") or ""
            q_md.write_text(q_markdown + "\n", encoding="utf-8")
            write_json(q_json, {"question": question, "result": q_result})
            if q_result.get("status") == "failed" or not q_markdown.strip():
                failed += 1
                reason = self._failure_reason(q_markdown, q_result, q_log)
                sections.append(f"## {qid} {question.get('title','')}\n\nFailed to solve: {reason}\n")
                emit("SOLVE", base + 20 + min(20, q_idx * 4), f"Solved question {q_idx}/{len(questions)} (failed)")
            else:
                solved += 1
                sections.append(f"## {qid} {question.get('title','')}\n\n{q_markdown}\n")
                emit("SOLVE", base + 20 + min(20, q_idx * 4), f"Solved question {q_idx}/{len(questions)}")
        if not questions:
            result = {
                "title": model_input["assignment_title"],
                "result_kind": "needs_user_input",
                "needs_user_input": True,
                "missing_inputs": ["Unable to extract question statements from attachment."],
                "action_plan": [],
                "draft_markdown": "",
                "notes": [],
                "question_total": 0,
                "question_solved": 0,
                "question_failed": 0,
                "service_unavailable_questions": 0,
            }
        else:
            result_kind = "partial_success" if failed > 0 and solved > 0 else ("service_unavailable" if failed > 0 else "solution_draft")
            result = {
                "title": model_input["assignment_title"],
                "result_kind": result_kind,
                "needs_user_input": False,
                "missing_inputs": [],
                "action_plan": [],
                "draft_markdown": "# Solved Questions\n\n" + "\n".join(sections),
                "notes": [],
                "question_total": len(questions),
                "question_solved": solved,
                "question_failed": failed,
                "service_unavailable_questions": failed,
            }
        return result, {"phase": "question_pipeline", "questions": question_logs}

    def _solve_manual_only_task(self, model_input: dict, assignment_dir: Path, emit: ProgressCallback, base: int, idx: int, total: int):
        manual_inputs = model_input.get("manual_question_inputs", {})
        question_dir = assignment_dir / "questions"
        ensure_dirs(question_dir)
        questions = [{"qid": qid, "title": f"Question {qid}", "statement": text} for qid, text in manual_inputs.items() if text]
        emit("SOLVE", base + 22, f"Solving manual questions {idx}/{total} ({len(questions)} items)")
        solved = 0
        failed = 0
        logs = []
        sections: list[str] = []
        for q_idx, question in enumerate(questions, 1):
            q_result, q_log = self.kimi.solve_question(model_input, question, questions)
            logs.append(q_log)
            qid = question["qid"]
            q_markdown = q_result.get("draft_markdown") or ""
            (question_dir / f"{qid}.md").write_text(q_markdown + "\n", encoding="utf-8")
            write_json(question_dir / f"{qid}.json", {"question": question, "result": q_result})
            if q_result.get("status") == "failed" or not q_markdown.strip():
                failed += 1
                reason = self._failure_reason(q_markdown, q_result, q_log)
                sections.append(f"## {qid}\n\nFailed to solve: {reason}\n")
            else:
                solved += 1
                sections.append(f"## {qid}\n\n{q_markdown}\n")
            emit("SOLVE", base + 22, f"Solved manual question {q_idx}/{len(questions)}")
        result_kind = "partial_success" if failed > 0 and solved > 0 else ("service_unavailable" if failed > 0 else "solution_draft")
        return {
            "title": model_input["assignment_title"],
            "result_kind": result_kind,
            "needs_user_input": False,
            "missing_inputs": [],
            "action_plan": [],
            "draft_markdown": "# Solved Questions\n\n" + "\n".join(sections),
            "notes": [],
            "question_total": len(questions),
            "question_solved": solved,
            "question_failed": failed,
            "service_unavailable_questions": failed,
        }, {"phase": "manual_question_pipeline", "questions": logs}

    def _failure_reason(self, q_markdown: str, q_result: dict, q_log: dict) -> str:
        if q_markdown.strip():
            return q_markdown.strip().splitlines()[0][:180]
        if (q_result.get("notes") or []):
            return str((q_result.get("notes") or [""])[0])[:180]
        if (q_log.get("response_preview") or ""):
            return str(q_log.get("response_preview"))[:180]
        return "unknown reason"

    def _load_manual_inputs(self, assignment_dir: Path) -> dict:
        path = assignment_dir / "manual_question_inputs.json"
        if not path.exists():
            return {}
        try:
            import json

            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if isinstance(data, dict):
            return {str(k).strip(): str(v).strip() for k, v in data.items() if str(v).strip()}
        return {}

    def _load_task(self, assignment_dir: Path) -> dict:
        import json
        task = json.loads((assignment_dir / "task.json").read_text(encoding="utf-8-sig"))
        override_path = assignment_dir / "manual_task_overrides.json"
        if not override_path.exists():
            return task
        try:
            overrides = json.loads(override_path.read_text(encoding="utf-8-sig"))
        except Exception:
            return task
        if not isinstance(overrides, dict):
            return task
        if "assignment_title" in overrides:
            task["assignment_title"] = str(overrides["assignment_title"]).strip()
        if "description" in overrides:
            task["description"] = str(overrides["description"]).strip()
            task["classification"]["description"] = task["description"]
        if "problem_refs" in overrides and isinstance(overrides["problem_refs"], list):
            task["classification"]["problem_refs"] = [
                str(item).strip() for item in overrides["problem_refs"] if str(item).strip()
            ]
        task["reviewer_notes"] = str(overrides.get("reviewer_notes") or "").strip()
        task["route_mode"] = str(overrides.get("route_mode") or "").strip()
        task["supplement_text"] = str(overrides.get("supplement_text") or "").strip()
        return task

    def _load_manual_assets(self, task: dict, assignment_dir: Path) -> list[dict]:
        assets: list[dict] = []
        if not self.settings.manual_inputs.exists():
            return assets
        assignment_id = str(task.get("assignment_id") or "").strip()
        if not assignment_id:
            return assets
        try:
            import fitz
        except Exception:
            fitz = None
        candidate_files: list[Path] = []
        for path in sorted(self.settings.manual_inputs.glob(f"{assignment_id}.*")):
            if path.is_file():
                candidate_files.append(path)
        assignment_dir_inputs = self.settings.manual_inputs / assignment_id
        if assignment_dir_inputs.exists() and assignment_dir_inputs.is_dir():
            for path in sorted(assignment_dir_inputs.glob("*")):
                if path.is_file():
                    candidate_files.append(path)
        for path in candidate_files:
            suffix = path.suffix.lower()
            if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".pdf"}:
                continue
            if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
                assets.append(
                    {
                        "type": "image",
                        "source": "manual_input",
                        "path": str(path),
                        "mime": "image/jpeg" if suffix in {".jpg", ".jpeg"} else ("image/webp" if suffix == ".webp" else "image/png"),
                        "description": path.name,
                    }
                )
                continue
            if suffix == ".pdf" and fitz:
                doc = fitz.open(path)
                page_limit = min(len(doc), 8)
                image_dir = assignment_dir / "assets" / "_manual" / path.stem
                ensure_dirs(image_dir)
                for index in range(page_limit):
                    page = doc[index]
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    out = image_dir / f"page-{index + 1:03d}.png"
                    pix.save(out)
                    assets.append(
                        {
                            "type": "image",
                            "source": "manual_input",
                            "path": str(out),
                            "mime": "image/png",
                            "description": f"{path.name} page {index + 1}",
                        }
                    )
        return assets

    def _build_task(self, package) -> dict:
        assignment_id = package.todo.get("id")
        assets = self.source.retriever.build_assets_from_sources(package.assignment_dir, package.sources)
        return {
            "course": package.todo.get("course_name"),
            "course_id": package.todo.get("course_id"),
            "assignment_id": assignment_id,
            "assignment_title": package.activity.get("title") or package.todo.get("title"),
            "deadline": local_time(package.todo.get("end_time") or package.activity.get("end_time")),
            "description": package.classification.get("description", ""),
            "classification": package.classification,
            "source_files": package.sources,
            "assets": assets,
            "task_type": "general_homework",
        }
