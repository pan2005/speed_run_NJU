import re

from ..utils import clean_html


PROBLEM_REF_RE = re.compile(r"(?:课本|教材|习题)?\s*(\d+)[-－](\d+)")


class TaskClassifier:
    def classify(self, todo: dict, activity: dict) -> dict:
        description = clean_html((activity.get("data") or {}).get("description", ""))
        uploads = activity.get("uploads") or []
        refs = [f"{a}-{b}" for a, b in PROBLEM_REF_RE.findall(description)]
        upload_names = " ".join(upload.get("name", "") for upload in uploads)
        kind = "text"
        if uploads:
            kind = "attachment"
        if refs:
            kind = "problem_refs_with_attachment" if uploads else "problem_refs"
        if not description and not uploads:
            kind = "missing_problem"
        return {
            "kind": kind,
            "description": description,
            "problem_refs": refs,
            "upload_names": upload_names,
        }
