from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def _clean_md_line(line: str) -> str:
    return re.sub(r"^\s*(?:[-*+]\s+|\d+\.\s+|#+\s+)", "", line.rstrip())


def markdown_to_latex(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    in_block = False
    block_buf: list[str] = []
    para_buf: list[str] = []

    def flush_para() -> None:
        nonlocal para_buf
        if not para_buf:
            return
        text = " ".join(_clean_md_line(x) for x in para_buf if x.strip()).strip()
        para_buf = []
        if text:
            out.append(text)
            out.append("")

    def flush_block() -> None:
        nonlocal block_buf
        if not block_buf:
            return
        out.append(r"\[")
        out.extend(block_buf)
        out.append(r"\]")
        out.append("")
        block_buf = []

    for raw in lines:
        line = raw.rstrip()
        if in_block:
            if "$$" in line:
                before, _ = line.split("$$", 1)
                block_buf.append(before)
                flush_block()
                in_block = False
            else:
                block_buf.append(line)
            continue
        if not line.strip():
            flush_para()
            continue
        if "$$" in line:
            before, after = line.split("$$", 1)
            if before.strip():
                para_buf.append(before)
            flush_para()
            if "$$" in after:
                inside, tail = after.split("$$", 1)
                if inside.strip():
                    out.append(r"\[")
                    out.append(inside)
                    out.append(r"\]")
                    out.append("")
                if tail.strip():
                    para_buf.append(tail)
            else:
                in_block = True
                block_buf = [after]
        else:
            para_buf.append(line)
    if in_block:
        flush_block()
    flush_para()
    return "\n".join(out)


def _find_bin(name: str, fallbacks: list[str]) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for item in fallbacks:
        if Path(item).exists():
            return item
    return None


class LatexRenderer:
    def __init__(
        self,
        enabled: bool = True,
        fallback_to_html: bool = True,
        xelatex_bin: str = "",
        pdftocairo_bin: str = "",
    ):
        self.enabled = enabled
        self.fallback_to_html = fallback_to_html
        self.xelatex_bin = xelatex_bin
        self.pdftocairo_bin = pdftocairo_bin

    def render_markdown_to_pdf(self, markdown: str, out_pdf: Path) -> dict:
        if not self.enabled:
            return {"status": "fallback_html", "error": "pdf_render_disabled"}

        xelatex = self.xelatex_bin or _find_bin(
            "xelatex",
            [
                "C:/Users/PanZhaoHui/AppData/Local/Programs/MiKTeX/miktex/bin/x64/xelatex.exe",
                "C:/Program Files/MiKTeX/miktex/bin/x64/xelatex.exe",
            ],
        )
        pdftocairo = self.pdftocairo_bin or _find_bin(
            "pdftocairo",
            [
                "C:/Users/PanZhaoHui/AppData/Local/Microsoft/WinGet/Packages/"
                "oschwartz10612.Poppler_Microsoft.Winget.Source_8wekyb3d8bbwe/"
                "poppler-25.07.0/Library/bin/pdftocairo.exe",
            ],
        )
        if not xelatex or not pdftocairo:
            return {"status": "fallback_html", "error": "missing_xelatex_or_pdftocairo"}

        body = markdown_to_latex(markdown)
        tex_template = r"""
\documentclass[12pt,a4paper]{article}
\usepackage[left=16mm,right=16mm,top=14mm,bottom=14mm]{geometry}
\usepackage{amsmath,amssymb,mathtools,bm}
\usepackage{fontspec}
\usepackage{xeCJK}
\usepackage{setspace}
\setmainfont{__LATIN_FONT__}
\setCJKmainfont{__CJK_FONT__}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0.45em}
\setstretch{1.08}
\pagestyle{empty}
\begin{document}
__BODY__
\end{document}
"""
        latin_candidates = ["Times New Roman", "Arial"]
        cjk_candidates = ["Microsoft YaHei", "SimSun"]
        temp_root = Path.cwd() / ".plain_latex_tmp"
        temp_root.mkdir(parents=True, exist_ok=True)
        last_error = ""
        for latin in latin_candidates:
            for cjk in cjk_candidates:
                with tempfile.TemporaryDirectory(prefix="plain_latex_", dir=temp_root) as td:
                    tmp = Path(td)
                    tex_file = tmp / "note.tex"
                    pdf_file = tmp / "note.pdf"
                    tex = tex_template.replace("__LATIN_FONT__", latin).replace("__CJK_FONT__", cjk).replace("__BODY__", body)
                    tex_file.write_text(tex, encoding="utf-8")
                    run = subprocess.run(
                        [xelatex, "-interaction=nonstopmode", tex_file.name],
                        cwd=tmp,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="ignore",
                    )
                    if not pdf_file.exists():
                        last_error = (run.stderr or run.stdout or "")[-800:]
                        continue
                    out_pdf.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(pdf_file, out_pdf)
                    return {"status": "ok", "error": ""}
        if self.fallback_to_html:
            return {"status": "fallback_html", "error": last_error or "plain_latex_compile_failed"}
        return {"status": "error", "error": last_error or "plain_latex_compile_failed"}
