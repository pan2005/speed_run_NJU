from pathlib import Path

from ..config import SETTINGS
from ..utils import ensure_dirs, safe_name


class SourceRetriever:
    def __init__(self, lms_client, settings=SETTINGS):
        self.lms = lms_client
        self.settings = settings

    def download_activity_uploads(self, assignment_dir: Path, activity: dict) -> list[dict]:
        out = []
        for upload in activity.get("uploads") or []:
            ref_id = upload.get("reference_id")
            name = upload.get("name") or upload.get("file_name") or f"upload-{upload.get('id')}"
            item = {
                "name": name,
                "kind": "assignment_upload",
                "reference_id": ref_id,
                "path": "",
                "downloaded": False,
            }
            if ref_id:
                dest = assignment_dir / "sources" / safe_name(name, 120)
                got = self.lms.download_url(f"/api/uploads/reference/{ref_id}/blob", dest)
                if got:
                    item["path"] = str(got)
                    item["downloaded"] = True
            out.append(item)
        return out

    def build_assets_from_sources(self, assignment_dir: Path, sources: list[dict]) -> list[dict]:
        assets: list[dict] = []
        for source in sources:
            if not source.get("downloaded"):
                continue
            path_text = source.get("path") or ""
            if not path_text:
                continue
            path = Path(path_text)
            suffix = path.suffix.lower()
            if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
                assets.append(
                    {
                        "type": "image",
                        "source": source.get("kind", "assignment_upload"),
                        "path": str(path),
                        "mime": self._mime_for(path),
                        "description": path.name,
                    }
                )
                continue
            if suffix == ".pdf":
                assets.extend(self._render_pdf_to_images(assignment_dir, path, source))
        return assets

    def download_course_material_candidates(self, assignment_dir: Path, course_id: int) -> list[dict]:
        try:
            activities = self.lms.fetch_course_activities(course_id)
        except Exception as exc:
            return [{"kind": "course_material_error", "error": str(exc)}]
        if isinstance(activities, dict):
            activities = activities.get("activities") or activities.get("list") or []
        candidates = []
        for activity in activities or []:
            title = activity.get("title", "")
            for upload in activity.get("uploads") or []:
                name = upload.get("name") or ""
                lower = (title + " " + name).lower()
                if not name.lower().endswith(".pdf"):
                    continue
                if not any(key in lower for key in ["教材", "课本", "book", "textbook", "电子书"]):
                    continue
                ref_id = upload.get("reference_id")
                item = {
                    "name": name,
                    "title": title,
                    "kind": "course_material_candidate",
                    "reference_id": ref_id,
                    "path": "",
                    "downloaded": False,
                }
                if ref_id:
                    dest = self.settings.materials / str(course_id) / safe_name(name, 120)
                    ensure_dirs(dest.parent)
                    got = self.lms.download_url(f"/api/uploads/reference/{ref_id}/blob", dest)
                    if got:
                        item["path"] = str(got)
                        item["downloaded"] = True
                candidates.append(item)
        return candidates

    def _render_pdf_to_images(self, assignment_dir: Path, path: Path, source: dict) -> list[dict]:
        try:
            import fitz
        except Exception:
            return []
        doc = fitz.open(path)
        page_limit = min(len(doc), 8)
        image_dir = assignment_dir / "assets" / safe_name(path.stem, 80)
        ensure_dirs(image_dir)
        assets: list[dict] = []
        for index in range(page_limit):
            page = doc[index]
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            out = image_dir / f"page-{index + 1:03d}.png"
            pix.save(out)
            assets.append(
                {
                    "type": "image",
                    "source": source.get("kind", "assignment_upload"),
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
