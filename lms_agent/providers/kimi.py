import base64
import json
import random
import re
import time
from pathlib import Path
from typing import Any

from openai import OpenAI

from ..config import SETTINGS


class KimiProvider:
    def __init__(self, settings=SETTINGS):
        self.settings = settings
        self._kimi_client = OpenAI(
            api_key=self.settings.kimi_api_key,
            base_url=self.settings.kimi_base_url.rstrip("/"),
            timeout=self.settings.kimi_request_timeout_sec,
            max_retries=0,
        )
        self._solver_client = OpenAI(
            api_key=(self.settings.solver_api_key or self.settings.kimi_api_key),
            base_url=(self.settings.solver_base_url or self.settings.kimi_base_url).rstrip("/"),
            timeout=self.settings.solver_request_timeout_sec,
            max_retries=0,
        )
        self._available_models_cache: set[str] | None = None

    @property
    def available(self) -> bool:
        return bool(self.settings.kimi_api_key)

    def check_model_availability(self) -> dict:
        info = {
            "requested_model": self.settings.kimi_model,
            "available_models": [],
            "model_visible": False,
            "error": "",
        }
        if not self.available:
            info["error"] = "missing_kimi_api_key"
            return info
        try:
            models = self._get_available_models()
            info["available_models"] = sorted(models)
            info["model_visible"] = self.settings.kimi_model in models
        except Exception as exc:
            info["error"] = f"{type(exc).__name__}: {exc}"
        return info

    def extract_questions(self, task: dict) -> tuple[list[dict], dict]:
        schema = {
            "questions": [
                {
                    "qid": "q1",
                    "title": "question short title",
                    "statement": "full question statement in Chinese",
                    "page": 1,
                    "confidence": 0.0,
                }
            ]
        }
        prompt = (
            "Extract individual questions from homework material. Return JSON only.\n"
            "Material may include attachment images, manually supplied images, rendered PDF pages, "
            "and pasted supplement text.\n"
            "Do not solve questions. Keep each statement concise but complete enough to solve.\n"
            "If the material does not contain an extractable question, return an empty questions list.\n"
            f"Schema: {json.dumps(schema, ensure_ascii=False)}\n"
            f"Input: {json.dumps({'title': task.get('assignment_title'), 'course': task.get('course'), 'reviewed_description': task.get('description'), 'supplement_text': task.get('supplement_text')}, ensure_ascii=False)}"
        )
        text, log = self._chat(
            prompt=prompt,
            assets=task.get("assets", []),
            preferred_models=[self.settings.kimi_vision_model, "moonshot-v1-auto"],
            max_tokens=2400,
            allow_response_format=True,
            client_kind="kimi",
        )
        parsed, parse_reason = self._parse_json_with_reason(text)
        log["phase"] = "extract"
        log["raw_model_text_preview"] = (text or "")[:1500]
        log["parse_reason"] = parse_reason
        if not isinstance(parsed, dict):
            return [], log
        items = parsed.get("questions")
        if not isinstance(items, list):
            return [], log
        cleaned: list[dict] = []
        for idx, item in enumerate(items, 1):
            if not isinstance(item, dict):
                continue
            statement = str(item.get("statement") or "").strip()
            if not statement:
                continue
            cleaned.append(
                {
                    "qid": str(item.get("qid") or f"q{idx}"),
                    "title": str(item.get("title") or f"Question {idx}"),
                    "statement": statement,
                    "page": item.get("page"),
                    "confidence": item.get("confidence"),
                }
            )
        return cleaned, log

    def solve_question(self, task: dict, question: dict, sibling_questions: list[dict] | None = None) -> tuple[dict, dict]:
        if not self.settings.solver_api_key:
            return {
                "qid": question.get("qid"),
                "status": "failed",
                "draft_markdown": "SOLVER_API_KEY is missing. Please configure DeepSeek API key in .env.",
                "notes": [],
            }, {"phase": "solve", "error_type": "auth_error", "reason": "missing_solver_api_key"}
        sibling_context = []
        for item in sibling_questions or []:
            qid = str(item.get("qid") or "")
            title = str(item.get("title") or "").strip()
            statement = str(item.get("statement") or "").strip()
            if not statement:
                continue
            sibling_context.append({"qid": qid, "title": title, "statement": statement})
        schema = {
            "qid": "q1",
            "status": "solved|failed",
            "draft_markdown": "answer markdown",
            "notes": ["optional notes"],
        }
        prompt = (
            "Solve exactly one homework question. Return JSON only.\n"
            "All user-facing text fields MUST be written in Simplified Chinese.\n"
            "Keep the solution concise and audit-friendly.\n"
            "You must solve ONLY the target question id (qid) and ignore other questions.\n"
            "You may use sibling context when the question references previous sub-questions.\n"
            f"Schema: {json.dumps(schema, ensure_ascii=False)}\n"
            f"Input: {json.dumps({'course': task.get('course'), 'assignment_title': task.get('assignment_title'), 'question': question, 'sibling_context': sibling_context}, ensure_ascii=False)}"
        )
        text, log = self._chat(
            prompt=prompt,
            assets=[],
            preferred_models=[self.settings.solver_model, "deepseek-chat", "deepseek-v3.1"],
            max_tokens=2600,
            allow_response_format=True,
            client_kind="solver",
        )
        parsed, parse_reason = self._parse_json_with_reason(text)
        log["phase"] = "solve"
        log["question_id"] = question.get("qid")
        log["raw_model_text_preview"] = (text or "")[:1000]
        log["parse_reason"] = parse_reason
        if not isinstance(parsed, dict):
            return {
                "qid": question.get("qid"),
                "status": "failed",
                "draft_markdown": f"Model output parse failed.\n\n{text[:1000]}",
                "notes": [],
            }, log
        return {
            "qid": parsed.get("qid") or question.get("qid"),
            "status": parsed.get("status") or "solved",
            "draft_markdown": parsed.get("draft_markdown") or "",
            "notes": parsed.get("notes") or [],
        }, log

    def build_result(self, task: dict) -> tuple[dict, dict]:
        if not self.settings.solver_api_key:
            return {
                "title": task.get("assignment_title", "Untitled"),
                "result_kind": "service_unavailable",
                "needs_user_input": False,
                "missing_inputs": [],
                "action_plan": [],
                "draft_markdown": "SOLVER_API_KEY is missing. Please configure DeepSeek API key in .env.",
                "notes": [],
            }, {"phase": "single_task_result", "error_type": "auth_error", "reason": "missing_solver_api_key"}
        schema = {
            "title": "task title",
            "result_kind": "operation_plan|solution_draft|needs_user_input|service_unavailable",
            "needs_user_input": False,
            "missing_inputs": ["list of missing inputs"],
            "action_plan": ["ordered steps for operation tasks"],
            "draft_markdown": "final markdown for user",
            "notes": ["optional notes"],
        }
        prompt = (
            "You are a DeepSeek-powered LMS homework assistant. Return JSON only.\n"
            "All user-facing text fields MUST be written in Simplified Chinese.\n"
            "Keep draft_markdown complete but concise: no more than 3000 Chinese characters. Avoid repeated explanations.\n"
            "For operation tasks, give actionable operation steps and checks.\n"
            "For missing problem statements, do not fabricate solution.\n"
            f"Schema: {json.dumps(schema, ensure_ascii=False)}\n"
            f"Input: {json.dumps(task, ensure_ascii=False)}"
        )
        text, log = self._chat(
            prompt=prompt,
            assets=[],
            preferred_models=["deepseek-chat", self.settings.solver_model, "deepseek-v3.1"],
            max_tokens=5000,
            allow_response_format=True,
            client_kind="solver",
        )
        parsed, parse_reason = self._parse_json_with_reason(text)
        log["phase"] = "single_task_result"
        log["raw_model_text_preview"] = (text or "")[:1000]
        log["parse_reason"] = parse_reason
        if not isinstance(parsed, dict) or parsed.get("error"):
            return {
                "title": task.get("assignment_title", "Untitled"),
                "result_kind": "service_unavailable",
                "needs_user_input": False,
                "missing_inputs": [],
                "action_plan": [],
                "draft_markdown": (
                    "DeepSeek 服务暂时不可用。当前任务已有有效题面，不需要补充材料。\n\n"
                    "请稍后重新运行以生成最终草稿。\n\n"
                    + (text or "")[:1500]
                ),
                "notes": [],
            }, log
        parsed.setdefault("title", task.get("assignment_title", "Untitled"))
        parsed.setdefault("result_kind", "solution_draft")
        parsed.setdefault("needs_user_input", False)
        parsed.setdefault("missing_inputs", [])
        parsed.setdefault("action_plan", [])
        parsed.setdefault("draft_markdown", "")
        parsed.setdefault("notes", [])
        return parsed, log

    def _chat(
        self,
        prompt: str,
        assets: list[dict],
        preferred_models: list[str],
        max_tokens: int,
        allow_response_format: bool,
        client_kind: str,
    ) -> tuple[str, dict]:
        started_at = time.time()
        if client_kind == "solver":
            request_timeout_cap = max(5, int(self.settings.solver_request_timeout_sec))
            hard_timeout = max(15, int(self.settings.solver_hard_timeout_sec))
        else:
            request_timeout_cap = max(5, int(self.settings.kimi_request_timeout_sec))
            hard_timeout = max(10, int(self.settings.kimi_hard_timeout_sec))
        log: dict[str, Any] = {
            "provider": "deepseek" if client_kind == "solver" else "moonshot",
            "requested_model": self.settings.solver_model if client_kind == "solver" else self.settings.kimi_model,
            "client_kind": client_kind,
            "attempt_count": 0,
            "image_count": len([a for a in assets if a.get("type") == "image"]),
            "http_status": None,
            "response_preview": "",
            "error_type": "",
            "hard_timeout_sec": hard_timeout,
            "request_timeout_sec": request_timeout_cap,
        }
        client = self._solver_client if client_kind == "solver" else self._kimi_client
        if client_kind == "solver":
            log["solver_model"] = self.settings.solver_model
            log["solver_base_url"] = self.settings.solver_base_url
        last_error_text = ""
        models = self._merge_models(preferred_models, client_kind)
        for model_name in models:
            format_options = (True, False) if allow_response_format else (False,)
            for use_response_format in format_options:
                for attempt in range(3):
                    elapsed = time.time() - started_at
                    remaining = hard_timeout - elapsed
                    if remaining <= 0:
                        log["error_type"] = "service_unavailable"
                        log["elapsed_sec"] = round(elapsed, 3)
                        log["response_preview"] = "hard timeout reached"
                        return (
                            f'{{"error":"request_failed","detail":"hard timeout reached after {round(elapsed, 2)}s"}}',
                            log,
                        )
                    log["attempt_count"] += 1
                    start = time.time()
                    request_timeout = max(
                        5,
                        min(
                            request_timeout_cap,
                            int(remaining),
                        ),
                    )
                    try:
                        kwargs: dict[str, Any] = {
                            "model": model_name,
                            "messages": self._messages(prompt, assets),
                            "temperature": 1,
                            "max_tokens": max_tokens,
                        }
                        if use_response_format:
                            kwargs["response_format"] = {"type": "json_object"}
                        completion = client.chat.completions.create(
                            **kwargs,
                            timeout=request_timeout,
                        )
                        log["model_used"] = model_name
                        log["response_format_used"] = use_response_format
                        log["latency_sec"] = round(time.time() - start, 3)
                        usage = getattr(completion, "usage", None)
                        if usage:
                            log["usage"] = {
                                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                                "completion_tokens": getattr(usage, "completion_tokens", None),
                                "total_tokens": getattr(usage, "total_tokens", None),
                            }
                        message = completion.choices[0].message.content
                        text = self._message_text(message)
                        if not (text or "").strip():
                            raise RuntimeError("empty_response_content")
                        log["response_preview"] = text[:800]
                        return text, log
                    except Exception as exc:
                        err_text = f"{type(exc).__name__}: {exc}"
                        last_error_text = err_text
                        status = getattr(exc, "status_code", None)
                        log["http_status"] = status
                        log["response_preview"] = err_text[:800]
                        log["error_type"] = self._map_exception_error(exc)
                        if use_response_format and self._is_response_format_unsupported(err_text):
                            break
                        if self._is_model_not_found(err_text):
                            break
                        if attempt < 2:
                            sleep_sec = (2 ** (attempt + 1)) + random.uniform(0, 0.5)
                            remaining_after = hard_timeout - (time.time() - started_at)
                            if remaining_after <= 0:
                                break
                            time.sleep(min(sleep_sec, max(0.1, remaining_after - 0.2)))
                            continue
        log["elapsed_sec"] = round(time.time() - started_at, 3)
        return f'{{"error":"request_failed","detail":"{last_error_text or "unknown"}"}}', log

    def _merge_models(self, preferred: list[str], client_kind: str) -> list[str]:
        fallback = (
            [self.settings.solver_model, "deepseek-chat", "deepseek-v3.1"]
            if client_kind == "solver"
            else [self.settings.kimi_model, "moonshot-v1-auto", "moonshot-v1-32k"]
        )
        ordered = preferred + fallback
        seen: set[str] = set()
        out: list[str] = []
        for item in ordered:
            if not item:
                continue
            if item in seen:
                continue
            seen.add(item)
            out.append(item)
        return out

    def _get_available_models(self) -> set[str]:
        if self._available_models_cache is not None:
            return self._available_models_cache
        models = self._kimi_client.models.list()
        self._available_models_cache = {item.id for item in models.data}
        return self._available_models_cache

    def _messages(self, prompt: str, assets: list[dict]) -> list[dict]:
        content = [{"type": "text", "text": prompt}]
        for asset in assets:
            if asset.get("type") != "image":
                continue
            path = Path(asset["path"])
            if not path.exists():
                continue
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            mime = asset.get("mime") or "image/png"
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
        return [
            {"role": "system", "content": "Return strict JSON only. No markdown wrappers."},
            {"role": "user", "content": content},
        ]

    def _message_text(self, message: Any) -> str:
        if isinstance(message, str):
            return message.strip()
        if isinstance(message, list):
            parts = []
            for part in message:
                if isinstance(part, dict) and part.get("type") == "text":
                    parts.append(part.get("text", ""))
            return "\n".join(parts).strip()
        return (str(message) if message is not None else "").strip()

    def _parse_json_with_reason(self, text: str) -> tuple[dict | None, str]:
        if not text or not text.strip():
            return None, "empty_text"
        cleaned = text.strip()
        try:
            return json.loads(cleaned), "direct_json"
        except Exception:
            pass
        fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
        for idx, block in enumerate(fenced):
            try:
                return json.loads(block.strip()), f"fenced_json_{idx}"
            except Exception:
                continue
        balanced = self._extract_first_balanced_json(cleaned)
        if balanced:
            try:
                return json.loads(balanced), "balanced_json"
            except Exception:
                return None, "balanced_json_invalid"
        return None, "json_not_found"

    def _extract_first_balanced_json(self, text: str) -> str:
        start = text.find("{")
        if start < 0:
            return ""
        depth = 0
        in_string = False
        escape = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
        return ""

    def _is_response_format_unsupported(self, err_text: str) -> bool:
        low = err_text.lower()
        return "response_format" in low and ("unsupported" in low or "not support" in low)

    def _is_model_not_found(self, err_text: str) -> bool:
        low = err_text.lower()
        return "model" in low and ("not found" in low or "does not exist" in low)

    def _map_exception_error(self, exc: Exception) -> str:
        status = getattr(exc, "status_code", None)
        if status in (401, 403):
            return "auth_error"
        if status == 400:
            return "invalid_request"
        if status == 404:
            return "invalid_model_output"
        if status and 500 <= status < 600:
            return "service_unavailable"
        text = str(exc).lower()
        if "timeout" in text or "timed out" in text:
            return "service_unavailable"
        return "service_unavailable"
