import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None


ROOT = Path(__file__).resolve().parents[1]
if load_dotenv:
    load_dotenv(ROOT / ".env", encoding="utf-8-sig")


def _first_existing_path(paths: list[Path]) -> Path:
    for candidate in paths:
        if candidate.exists():
            return candidate
    return paths[0]


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _env_path(name: str, default: Path) -> Path:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


@dataclass(frozen=True)
class Settings:
    root: Path = ROOT
    base_url: str = "https://lms.nju.edu.cn"
    home_url: str = "https://lms.nju.edu.cn/user/index#/"
    browser_port: int = int(os.getenv("LMS_BROWSER_PORT", os.getenv("LMS_EDGE_PORT", "9222")))
    browser_exe: Path = Path(
        os.getenv(
            "LMS_BROWSER_EXE",
            str(
                _first_existing_path(
                    [
                        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
                        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
                        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
                    ]
                )
            ),
        )
    )
    browser_profile: Path = ROOT / "runtime" / "browser-profile"
    artifacts: Path = ROOT / "artifacts"
    latest: Path = ROOT / "artifacts" / "latest"
    materials: Path = ROOT / "data" / "materials"
    manual_inputs: Path = ROOT / "inputs" / "manual"
    kimi_api_key: str = os.getenv("KIMI_API_KEY", "")
    kimi_base_url: str = os.getenv("KIMI_BASE_URL", "https://api.moonshot.cn/v1")
    kimi_model: str = os.getenv("KIMI_MODEL", "kimi-k2.6")
    kimi_vision_model: str = os.getenv("KIMI_VISION_MODEL", "moonshot-v1-32k-vision-preview")
    solver_api_key: str = os.getenv("SOLVER_API_KEY", "")
    solver_base_url: str = os.getenv("SOLVER_BASE_URL", "https://api.deepseek.com")
    solver_model: str = os.getenv("SOLVER_MODEL", "deepseek-v4-flash")
    kimi_request_timeout_sec: int = int(os.getenv("KIMI_REQUEST_TIMEOUT_SEC", "35"))
    kimi_hard_timeout_sec: int = int(os.getenv("KIMI_HARD_TIMEOUT_SEC", "90"))
    solver_request_timeout_sec: int = int(os.getenv("SOLVER_REQUEST_TIMEOUT_SEC", "75"))
    solver_hard_timeout_sec: int = int(os.getenv("SOLVER_HARD_TIMEOUT_SEC", "240"))
    pdf_render_enabled: bool = _env_bool("PDF_RENDER_ENABLED", True)
    pdf_fallback_to_html: bool = _env_bool("PDF_FALLBACK_TO_HTML", True)
    pdf_output_dir: Path = _env_path("PDF_OUTPUT_DIR", ROOT / "artifacts" / "pdf_outbox")
    xelatex_bin: str = os.getenv("XELATEX_BIN", "")
    pdftocairo_bin: str = os.getenv("PDFTOCAIRO_BIN", "")

    @property
    def edge_port(self) -> int:
        return self.browser_port

    @property
    def edge_exe(self) -> Path:
        return self.browser_exe

    @property
    def edge_profile(self) -> Path:
        return self.browser_profile


SETTINGS = Settings()
