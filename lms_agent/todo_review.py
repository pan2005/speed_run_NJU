from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .utils import write_json


ROUTE_MODES = {
    "text_full",
    "problem_refs_only",
    "attachment_extract",
    "skip",
}

PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>LMS Todo Review</title>
  <style>
    :root { --ink:#111827; --muted:#64748b; --line:#dce4ef; --cyan:#087fff; --bg:#f5f8fc; --ok:#08783f; --warn:#b45309; }
    * { box-sizing:border-box; }
    body { margin:0; color:var(--ink); background:linear-gradient(135deg,#f8fbff,#eef4fb); font:14px/1.55 "Segoe UI","Microsoft YaHei",sans-serif; }
    header { padding:28px 32px 22px; border-bottom:1px solid var(--line); background:rgba(255,255,255,.82); backdrop-filter:blur(16px); }
    h1 { margin:0; font-size:28px; letter-spacing:.04em; }
    header p { margin:5px 0 0; color:var(--muted); }
    main { max-width:1180px; margin:0 auto; padding:24px; }
    .toolbar { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:16px; }
    .status { color:var(--muted); }
    button { border:0; border-radius:6px; padding:10px 16px; color:white; background:var(--cyan); cursor:pointer; font-weight:700; }
    button:hover { filter:brightness(.94); }
    .task { margin:0 0 16px; padding:18px; border:1px solid var(--line); border-radius:8px; background:rgba(255,255,255,.94); box-shadow:0 12px 34px rgba(42,72,110,.07); }
    .task h2 { margin:0 0 4px; font-size:18px; }
    .meta,.hint { margin:0 0 14px; color:var(--muted); }
    .hint { color:var(--warn); }
    .grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
    label { display:block; color:#344256; font-size:12px; font-weight:700; }
    input,textarea,select { width:100%; margin-top:5px; border:1px solid #cbd7e6; border-radius:5px; padding:9px; color:var(--ink); background:white; font:inherit; }
    textarea { min-height:118px; resize:vertical; }
    .wide { grid-column:1/-1; }
    .row { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-top:14px; }
    .saved { color:var(--ok); font-weight:700; }
    details { margin-top:14px; border-top:1px dashed var(--line); padding-top:10px; }
    summary { color:var(--muted); cursor:pointer; }
    pre { max-height:320px; overflow:auto; padding:12px; border-radius:5px; background:#101827; color:#d7e7ff; font:12px/1.5 Consolas,monospace; }
    @media (max-width:760px) { .grid { grid-template-columns:1fr; } .wide { grid-column:auto; } header { padding:20px; } main { padding:14px; } }
  </style>
</head>
<body>
  <header>
    <h1>LMS TODO REVIEW</h1>
    <p>原始 API 快照已加载。请核对题面并选择处理方式，保存后再回到终端继续。</p>
  </header>
  <main>
    <div class="toolbar">
      <div class="status" id="status">正在读取 LMS 快照...</div>
      <button type="button" onclick="saveAll()">保存全部修改</button>
    </div>
    <section id="tasks"></section>
  </main>
  <script>
    let items = [];
    const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
    const value = (id, field) => document.getElementById(`${field}-${id}`).value;
    const selected = (actual, expected) => actual === expected ? "selected" : "";
    function render() {
      const root = document.getElementById("tasks");
      root.innerHTML = items.map(item => `
        <article class="task">
          <h2>${esc(item.task.assignment_title)}</h2>
          <p class="meta">${esc(item.task.course)} · deadline ${esc(item.task.deadline)} · assignment_id ${esc(item.task.assignment_id)}</p>
          <p class="hint">人工确认路由：Kimi 只负责提题，DeepSeek 只负责中文解答。</p>
          <div class="grid">
            <label>作业标题<input id="title-${item.id}" value="${esc(item.editable.assignment_title)}"></label>
            <label>处理方式
              <select id="route-${item.id}">
                <option value="" ${selected(item.editable.route_mode, "")}>请选择</option>
                <option value="text_full" ${selected(item.editable.route_mode, "text_full")}>完整题面：直接交给 DeepSeek</option>
                <option value="problem_refs_only" ${selected(item.editable.route_mode, "problem_refs_only")}>只有题号：补题后由 Kimi 提取</option>
                <option value="attachment_extract" ${selected(item.editable.route_mode, "attachment_extract")}>附件或补充材料：由 Kimi 提取</option>
                <option value="skip" ${selected(item.editable.route_mode, "skip")}>本次跳过</option>
              </select>
            </label>
            <label>题号（逗号分隔）<input id="refs-${item.id}" value="${esc(item.editable.problem_refs.join(", "))}"></label>
            <label>人工备注（仅本地审阅）<input id="notes-${item.id}" value="${esc(item.editable.reviewer_notes)}"></label>
            <label class="wide">题面描述<textarea id="description-${item.id}">${esc(item.editable.description)}</textarea></label>
            <label class="wide">补题文本（可粘贴整段，Kimi 会自动拆题）<textarea id="supplement-${item.id}">${esc(item.editable.supplement_text)}</textarea></label>
          </div>
          <div class="row">
            <span id="saved-${item.id}"></span>
            <button type="button" onclick="saveOne(${item.id})">保存此项</button>
          </div>
          <details><summary>查看 LMS API 原始响应（未经 AI 处理）</summary><pre>${esc(JSON.stringify(item.api_snapshot, null, 2))}</pre></details>
        </article>`).join("");
      document.getElementById("status").textContent = `已加载 ${items.length} 项待办`;
    }
    async function saveOne(id) {
      const payload = {
        assignment_title: value(id, "title"),
        description: value(id, "description"),
        problem_refs: value(id, "refs").split(/[,，\n]/).map(x => x.trim()).filter(Boolean),
        reviewer_notes: value(id, "notes"),
        route_mode: value(id, "route"),
        supplement_text: value(id, "supplement")
      };
      const response = await fetch(`/api/tasks/${id}`, { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload) });
      const output = await response.json();
      if (!response.ok) throw new Error(output.error || "save failed");
      document.getElementById(`saved-${id}`).textContent = "已保存";
      document.getElementById(`saved-${id}`).className = "saved";
    }
    async function saveAll() {
      try {
        await Promise.all(items.map(item => saveOne(item.id)));
        const readiness = await fetch("/api/readiness").then(r => r.json());
        document.getElementById("status").textContent = readiness.ready
          ? "全部修改已保存，可以返回终端继续。"
          : `仍有 ${readiness.pending.length} 项未选择处理方式。`;
      } catch (error) {
        document.getElementById("status").textContent = `保存失败：${error.message}`;
      }
    }
    fetch("/api/tasks").then(r => r.json()).then(data => { items = data.tasks; render(); });
  </script>
</body>
</html>
"""


class ReviewStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def task_dirs(self) -> list[Path]:
        return sorted(path.parent for path in self.root.glob("*/task.json"))

    def list_tasks(self) -> list[dict]:
        items = []
        for index, directory in enumerate(self.task_dirs()):
            task = self._read_json(directory / "task.json")
            overrides = self._read_json(directory / "manual_task_overrides.json")
            classification = task.get("classification") or {}
            items.append(
                {
                    "id": index,
                    "task": task,
                    "editable": {
                        "assignment_title": overrides.get("assignment_title", task.get("assignment_title", "")),
                        "description": overrides.get("description", task.get("description", "")),
                        "problem_refs": overrides.get("problem_refs", classification.get("problem_refs") or []),
                        "reviewer_notes": overrides.get("reviewer_notes", ""),
                        "route_mode": overrides.get("route_mode", ""),
                        "supplement_text": overrides.get("supplement_text", ""),
                    },
                    "api_snapshot": self._read_json(directory / "api_snapshot.json"),
                }
            )
        return items

    def readiness(self) -> dict:
        pending = []
        for item in self.list_tasks():
            if item["editable"].get("route_mode") not in ROUTE_MODES:
                pending.append(
                    {
                        "id": item["id"],
                        "title": item["task"].get("assignment_title", ""),
                        "assignment_title": item["task"].get("assignment_title", ""),
                    }
                )
        return {"ready": not pending, "pending": pending}

    def save(self, index: int, payload: dict) -> Path:
        directories = self.task_dirs()
        if index < 0 or index >= len(directories):
            raise ValueError("unknown task id")
        refs = payload.get("problem_refs") or []
        route_mode = str(payload.get("route_mode") or "").strip()
        if not isinstance(refs, list):
            raise ValueError("problem_refs must be a list")
        if route_mode and route_mode not in ROUTE_MODES:
            raise ValueError("invalid route_mode")
        overrides = {
            "assignment_title": str(payload.get("assignment_title") or "").strip(),
            "description": str(payload.get("description") or "").strip(),
            "problem_refs": [str(item).strip() for item in refs if str(item).strip()],
            "reviewer_notes": str(payload.get("reviewer_notes") or "").strip(),
            "route_mode": route_mode,
            "supplement_text": str(payload.get("supplement_text") or "").strip(),
        }
        path = directories[index] / "manual_task_overrides.json"
        write_json(path, overrides)
        return path

    def _read_json(self, path: Path) -> dict:
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}
        return value if isinstance(value, dict) else {}


class ReviewHandler(BaseHTTPRequestHandler):
    store: ReviewStore

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            self._send(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/health":
            self._json({"ok": True})
            return
        if path == "/api/tasks":
            self._json({"tasks": self.store.list_tasks()})
            return
        if path == "/api/readiness":
            self._json(self.store.readiness())
            return
        self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not path.startswith("/api/tasks/"):
            self.send_error(404)
            return
        try:
            index = int(path.rsplit("/", 1)[-1])
            size = int(self.headers.get("Content-Length") or "0")
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            saved = self.store.save(index, payload)
        except Exception as exc:
            self._json({"error": str(exc)}, status=400)
            return
        self._json({"ok": True, "saved": str(saved)})

    def log_message(self, format: str, *args) -> None:
        return

    def _json(self, value: dict, status: int = 200) -> None:
        self._send(json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Local browser UI for reviewing raw LMS todo snapshots.")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    ReviewHandler.store = ReviewStore(args.root)
    server = ThreadingHTTPServer((args.host, args.port), ReviewHandler)
    print(f"Todo review server: http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
