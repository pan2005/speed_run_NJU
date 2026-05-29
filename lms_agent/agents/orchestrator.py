import shutil
from collections.abc import Callable
from pathlib import Path

from ..config import SETTINGS
from ..utils import ensure_dirs, local_time, write_json
from ..sources.nju_lms import NJULMSSource
from ..providers.kimi import KimiProvider
from .packager_agent import PackagerAgent


ProgressCallback = Callable[[str, int, str], None]


class Orchestrator:
    def __init__(self, settings=SETTINGS, source=None):
        self.settings = settings
        self.source = source or NJULMSSource(settings)
        self.packager = PackagerAgent()
        self.kimi = KimiProvider(settings)

    def run(self, progress: ProgressCallback | None = None) -> dict:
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
        if self.settings.latest.exists():
            resolved = self.settings.latest.resolve()
            root = self.settings.root.resolve()
            if root not in resolved.parents:
                raise RuntimeError(f"Refusing to clean unexpected path: {resolved}")
            shutil.rmtree(resolved)
        ensure_dirs(self.settings.latest)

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
            base = 20 + int(55 * (idx - 1) / total)
            emit("ROUTE", base + 2, f"Routing task {idx}/{total}")
            task = self._build_task(package)

            if task["classification"]["problem_refs"] and not task["source_files"]:
                task["task_type"] = "problem_number_only"
                result = {
                    "title": task["assignment_title"],
                    "result_kind": "needs_user_input",
                    "needs_user_input": True,
                    "missing_inputs": [
                        "Only problem numbers found in LMS. Please provide the full question statement.",
                        f"Put text/image/PDF into inputs/manual/{task['assignment_id']}.txt|.png|.jpg|.pdf",
                    ],
                    "action_plan": [],
                    "draft_markdown": "",
                    "notes": [],
                }
                classify_log = {"skipped": True, "reason": "problem_number_only_local_rule"}
                result_log = {"skipped": True, "reason": "needs_user_input"}
            else:
                emit("CLASSIFY", base + 10, f"Classifying task type {idx}/{total}")
                classify_input = {
                    "course": task["course"],
                    "title": task["assignment_title"],
                    "description": task["description"],
                    "problem_refs": task["classification"]["problem_refs"],
                    "upload_names": [s.get("name") for s in task["source_files"]],
                    "assets": task["assets"],
                }
                classify_result, classify_log = self.kimi.classify_task(classify_input)
                task["task_type"] = classify_result.get("task_type", "general_homework")
                if task["source_files"] or task["assets"]:
                    task["task_type"] = "attachment_problem"

                emit("KIMI", base + 18, f"Generating result {idx}/{total}")
                model_input = {
                    "course": task["course"],
                    "assignment_title": task["assignment_title"],
                    "deadline": task["deadline"],
                    "task_type": task["task_type"],
                    "description": task["description"],
                    "problem_refs": task["classification"]["problem_refs"],
                    "source_files": task["source_files"],
                    "assets": task["assets"],
                }
                if task["task_type"] == "attachment_problem" and task["assets"]:
                    emit("EXTRACT", base + 20, f"Extracting question list {idx}/{total}")
                    questions, extract_log = self.kimi.extract_questions(model_input)
                    write_json(Path(package.assignment_dir) / "question_list.json", {"questions": questions})
                    question_dir = Path(package.assignment_dir) / "questions"
                    ensure_dirs(question_dir)
                    emit("EXTRACT", base + 21, f"Detected {len(questions)} question(s)")
                    solved = 0
                    failed = 0
                    question_logs = [extract_log]
                    sections: list[str] = []
                    for q_idx, question in enumerate(questions, 1):
                        emit("SOLVE", base + 20 + min(20, q_idx * 4), f"Solving question {q_idx}/{len(questions)}")
                        q_result, q_log = self.kimi.solve_question(model_input, question, questions)
                        q_log["question_id"] = question.get("qid")
                        question_logs.append(q_log)
                        qid = str(question.get("qid") or f"q{q_idx}")
                        q_md = question_dir / f"{qid}.md"
                        q_json = question_dir / f"{qid}.json"
                        q_markdown = q_result.get("draft_markdown") or ""
                        q_md.write_text(q_markdown + "\n", encoding="utf-8")
                        write_json(q_json, {"question": question, "result": q_result})
                        if q_result.get("status") == "failed" or not q_markdown.strip():
                            failed += 1
                            reason = ""
                            if q_markdown.strip():
                                reason = q_markdown.strip().splitlines()[0][:180]
                            elif (q_result.get("notes") or []):
                                reason = str((q_result.get("notes") or [""])[0])[:180]
                            elif (q_log.get("response_preview") or ""):
                                reason = str(q_log.get("response_preview"))[:180]
                            msg = "Failed to solve."
                            if reason:
                                msg = f"Failed to solve: {reason}"
                            sections.append(f"## {qid} {question.get('title','')}\n\n{msg}\n")
                            emit("SOLVE", base + 20 + min(20, q_idx * 4), f"Solved question {q_idx}/{len(questions)} (failed)")
                        else:
                            solved += 1
                            sections.append(f"## {qid} {question.get('title','')}\n\n{q_markdown}\n")
                            emit("SOLVE", base + 20 + min(20, q_idx * 4), f"Solved question {q_idx}/{len(questions)}")
                    if not questions:
                        emit("EXTRACT", base + 22, "No questions extracted from attachment")
                        result = {
                            "title": task["assignment_title"],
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
                            "title": task["assignment_title"],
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
                    result_log = {"phase": "question_pipeline", "questions": question_logs}
                else:
                    result, result_log = self.kimi.build_result(model_input)

            emit("WRITE", base + 26, f"Writing task output {idx}/{total}")
            logs = {"model_check": model_info, "classification": classify_log, "generation": result_log}
            card = self.packager.write_task(package.assignment_dir, task, result, logs)
            cards.append(card)

        emit("SUMMARY", 88, "Writing summary and index")
        write_json(self.settings.latest / "raw_lms_payload.json", raw)
        self.packager.write_summary(self.settings.latest, cards)
        index_path = self.packager.write_index(self.settings.latest, cards)

        emit("DONE", 100, "Completed")
        return {"count": len(cards), "index_path": str(index_path), "cards": cards}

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
