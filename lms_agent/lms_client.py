import base64
import json
import subprocess
import sys
import time
from pathlib import Path

import requests
import websocket

from .config import SETTINGS
from .utils import ensure_dirs

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class LMSClient:
    def __init__(self, settings=SETTINGS):
        self.settings = settings

    def _cdp_json(self, path: str):
        url = f"http://127.0.0.1:{self.settings.browser_port}{path}"
        return requests.get(url, timeout=5).json()

    def ensure_edge(self) -> None:
        try:
            self._cdp_json("/json/version")
            return
        except Exception:
            pass
        if not self.settings.browser_exe.exists():
            raise RuntimeError(f"Browser not found: {self.settings.browser_exe}")
        ensure_dirs(self.settings.browser_profile)
        subprocess.Popen(
            [
                str(self.settings.browser_exe),
                f"--remote-debugging-port={self.settings.browser_port}",
                f"--user-data-dir={self.settings.browser_profile}",
                "--remote-allow-origins=*",
                "--no-first-run",
                "--new-window",
                self.settings.home_url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            try:
                self._cdp_json("/json/version")
                return
            except Exception:
                time.sleep(1)
        raise RuntimeError("Browser debugging port did not become available.")

    def _page(self):
        pages = self._cdp_json("/json")
        for page in pages:
            if page.get("type") == "page" and "lms.nju.edu.cn" in page.get("url", ""):
                return page
        requests.get(
            f"http://127.0.0.1:{self.settings.browser_port}/json/new?{self.settings.home_url}",
            timeout=5,
        )
        time.sleep(2)
        return self._page()

    def _call(self, ws, method: str, params=None, counter=[0]):
        counter[0] += 1
        msg_id = counter[0]
        ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            data = json.loads(ws.recv())
            if data.get("id") == msg_id:
                return data

    def evaluate(self, expression: str):
        page = self._page()
        ws = websocket.create_connection(
            page["webSocketDebuggerUrl"], timeout=180, suppress_origin=True
        )
        try:
            self._call(ws, "Runtime.enable")
            result = self._call(
                ws,
                "Runtime.evaluate",
                {
                    "expression": expression,
                    "awaitPromise": True,
                    "returnByValue": True,
                    "timeout": 180000,
                },
            )
            payload = result.get("result", {})
            if "exceptionDetails" in payload:
                exc = payload["exceptionDetails"].get("exception", {})
                raise RuntimeError(exc.get("description", "browser evaluation failed"))
            return payload.get("result", {}).get("value")
        finally:
            ws.close()

    def requests_session(self) -> requests.Session:
        page = self._page()
        ws = websocket.create_connection(
            page["webSocketDebuggerUrl"], timeout=30, suppress_origin=True
        )
        try:
            cookies_result = self._call(
                ws,
                "Network.getCookies",
                {"urls": [self.settings.base_url]},
            )
        finally:
            ws.close()
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 LMS-Agent",
                "Referer": self.settings.home_url,
            }
        )
        for cookie in cookies_result.get("result", {}).get("cookies", []):
            session.cookies.set(
                cookie["name"],
                cookie["value"],
                domain=cookie.get("domain"),
                path=cookie.get("path", "/"),
            )
        return session

    def navigate_home(self) -> None:
        self.evaluate(f"location.href={json.dumps(self.settings.home_url)}; true")
        time.sleep(3)

    def open_home_window(self) -> None:
        self.ensure_edge()
        try:
            self._page()
            self.navigate_home()
        except Exception:
            requests.get(
                f"http://127.0.0.1:{self.settings.browser_port}/json/new?{self.settings.home_url}",
                timeout=5,
            )

    def fetch_json(self, path: str):
        url = path if path.startswith("http") else self.settings.base_url + path
        for attempt in range(2):
            res = self.requests_session().get(url, timeout=30)
            content_type = res.headers.get("content-type", "")
            if res.ok and "application/json" in content_type:
                return res.json()

            if attempt == 0 and "text/html" in content_type:
                self.navigate_home()
                continue

            raise RuntimeError(
                f"LMS returned {res.status_code} {content_type}; URL={url}; login may be expired."
            )

    def fetch_todos(self):
        return self.fetch_json("/api/todos?no-intercept=true").get("todo_list", [])

    def fetch_activity(self, activity_id: int):
        return self.fetch_json(f"/api/activities/{activity_id}?sub_course_id=0")

    def fetch_course_activities(self, course_id: int):
        return self.fetch_json(f"/api/courses/{course_id}/activities?sub_course_id=0")

    def download_url(self, url: str, dest: Path) -> Path | None:
        ensure_dirs(dest.parent)
        full_url = url if url.startswith("http") else self.settings.base_url + url
        res = self.requests_session().get(full_url, timeout=60)
        if not res.ok:
            return None
        dest.write_bytes(res.content)
        return dest
