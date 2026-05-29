import re
from pathlib import Path

from ..config import SETTINGS
from ..utils import approx_tokens, clean_html, ensure_dirs, read_text_if_exists, safe_name


class ProblemExtractor:
    def extract(self, assignment_dir: Path, todo: dict, activity: dict, classification: dict, sources: list[dict]) -> dict:
        problems = []
        assets = []
        missing = []
        source_notes = []

        manual_text, manual_assets = self._manual_input(assignment_dir, todo, activity)
        if manual_text:
            problems.append({"source": "manual_input", "text": manual_text, "refs": []})
        assets.extend(manual_assets)

        if classification["description"]:
            text = classification["description"]
            if classification["problem_refs"]:
                problems.append({"source": "lms_description_refs", "text": text, "refs": classification["problem_refs"]})
            else:
                problems.append({"source": "lms_description", "text": text, "refs": []})

        for src in sources:
            path = src.get("path")
            if not path or not src.get("downloaded"):
                continue
            rendered = self._assets_from_file(
                Path(path),
                assignment_dir,
                source_kind=src.get("kind", "source_file"),
                render_large_pdf=src.get("kind") == "assignment_upload",
            )
            assets.extend(rendered)
            source_notes.append(src)

        if classification["problem_refs"] and not self._has_full_problem(problems, assets):
            missing.append(
                "LMS 只提供了题号，未能自动定位完整题面。请把含题目的截图、单页 PDF 或文本放入 inputs/manual/。"
            )
        if not problems and not assets:
            missing.append("没有发现题面文本或可发送给模型的图片。请补充题目截图、PDF 单页或文本。")

        combined = "\n\n".join(p["text"] for p in problems if p.get("text"))
        return {
            "course": todo.get("course_name"),
            "course_id": todo.get("course_id"),
            "assignment_id": todo.get("id"),
            "assignment_title": activity.get("title") or todo.get("title"),
            "deadline": todo.get("end_time") or activity.get("end_time"),
            "classification": classification,
            "problems": problems,
            "assets": assets,
            "missing_inputs": missing,
            "source_files": source_notes,
            "model_input_chars": len(combined),
            "model_input_tokens_estimate": approx_tokens(combined) if combined else 0,
        }

    def _manual_input(self, assignment_dir: Path, todo: dict, activity: dict) -> tuple[str, list[dict]]:
        chunks = []
        assets = []
        candidates = [
            SETTINGS.manual_inputs / f"{todo.get('id')}.txt",
            SETTINGS.manual_inputs / f"{activity.get('id')}.txt",
            SETTINGS.manual_inputs / f"{activity.get('title', '').strip()}.txt",
        ]
        for path in candidates:
            text = read_text_if_exists(path).strip()
            if text:
                chunks.append(f"[{path.name}]\n{text}")
        file_candidates = []
        file_candidates.extend(SETTINGS.manual_inputs.glob(f"{todo.get('id')}.*"))
        file_candidates.extend(SETTINGS.manual_inputs.glob(f"{activity.get('id')}.*"))
        for path in file_candidates:
            if path.suffix.lower() == ".txt":
                continue
            assets.extend(self._assets_from_file(path, assignment_dir, "manual_input", render_large_pdf=True))
        for folder in SETTINGS.manual_inputs.glob(f"*{todo.get('id')}*"):
            if folder.is_dir():
                text = read_text_if_exists(folder / "manual_input.txt").strip()
                if text:
                    chunks.append(f"[{folder / 'manual_input.txt'}]\n{text}")
                for file in folder.iterdir():
                    if file.name == "manual_input.txt" or not file.is_file():
                        continue
                    assets.extend(self._assets_from_file(file, assignment_dir, "manual_input", render_large_pdf=True))
        return "\n\n".join(chunks), assets

    def _assets_from_file(
        self,
        path: Path,
        assignment_dir: Path,
        source_kind: str,
        render_large_pdf: bool,
    ) -> list[dict]:
        suffix = path.suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            return [
                {
                    "type": "image",
                    "source": source_kind,
                    "path": str(path),
                    "mime": self._mime_for(path),
                    "description": path.name,
                }
            ]
        try:
            import fitz
        except Exception:
            return []
        if suffix != ".pdf":
            return []
        doc = fitz.open(path)
        if len(doc) > 8 and not render_large_pdf:
            return [
                {
                    "type": "pdf_skipped",
                    "source": source_kind,
                    "path": str(path),
                    "description": f"{path.name} has {len(doc)} pages; not rendered automatically to avoid sending a whole textbook.",
                }
            ]
        page_limit = min(len(doc), 8)
        image_dir = assignment_dir / "assets" / safe_name(path.stem, 80)
        ensure_dirs(image_dir)
        assets = []
        for index in range(page_limit):
            page = doc[index]
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            out = image_dir / f"page-{index + 1:03d}.png"
            pix.save(out)
            assets.append(
                {
                    "type": "image",
                    "source": source_kind,
                    "path": str(out),
                    "mime": "image/png",
                    "description": f"{path.name} page {index + 1}",
                }
            )
        return assets

    def _mime_for(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix in {".jpg", ".jpeg"}:
            return "image/jpeg"
        if suffix == ".webp":
            return "image/webp"
        return "image/png"

    def _has_full_problem(self, problems: list[dict], assets: list[dict]) -> bool:
        has_text = any(
            len(p.get("text", "")) > 80 and p.get("source") != "lms_description_refs"
            for p in problems
        )
        has_images = any(asset.get("type") == "image" for asset in assets)
        return has_text or has_images
