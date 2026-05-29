from datetime import datetime

from ..config import SETTINGS
from ..lms_client import LMSClient
from ..utils import ensure_dirs, local_time, safe_name
from ..agents.source_retriever import SourceRetriever
from ..agents.task_classifier import TaskClassifier
from .base import AssignmentPackage


class NJULMSSource:
    name = "nju_lms"

    def __init__(self, settings=SETTINGS):
        self.settings = settings
        self.lms = LMSClient(settings)
        self.classifier = TaskClassifier()
        self.retriever = SourceRetriever(self.lms, settings)

    def collect(self) -> tuple[list[AssignmentPackage], dict]:
        self.lms.ensure_edge()
        self.lms.navigate_home()
        todos = self.lms.fetch_todos()
        raw = {
            "source": self.name,
            "generated_at": datetime.now().isoformat(),
            "todos": todos,
            "activities": [],
        }
        packages = []
        for todo in todos:
            activity = self.lms.fetch_activity(todo["id"])
            raw["activities"].append(activity)
            classification = self.classifier.classify(todo, activity)
            dirname = (
                f"{local_time(todo.get('end_time') or activity.get('end_time'))[:10]}_"
                f"{safe_name(todo.get('course_name'))}_"
                f"{safe_name(activity.get('title') or todo.get('title'))}"
            )
            assignment_dir = self.settings.latest / dirname
            ensure_dirs(assignment_dir, assignment_dir / "sources", assignment_dir / "assets")
            sources = self.retriever.download_activity_uploads(assignment_dir, activity)
            packages.append(
                AssignmentPackage(
                    source_name=self.name,
                    assignment_dir=assignment_dir,
                    todo=todo,
                    activity=activity,
                    classification=classification,
                    sources=sources,
                )
            )
        return packages, raw
