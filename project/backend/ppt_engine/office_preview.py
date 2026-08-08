"""Office-faithful PPTX preview rendering.

Pillow previews remain useful for fast development, but they cannot validate
the fonts, text shaping, chart rendering or OOXML effects in the delivered
presentation. This provider renders the actual ``.pptx`` through LibreOffice
and rasterizes the resulting PDF pages for the Workbench and visual QA.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class OfficePreviewPage:
    index: int
    path: Path
    width: int
    height: int


@dataclass
class OfficePreviewResult:
    available: bool = False
    renderer: str = ""
    reason: str = ""
    pages: list[OfficePreviewPage] = field(default_factory=list)


def find_soffice() -> str:
    configured = os.environ.get("VONISH_SOFFICE_PATH", "").strip()
    candidates = [configured] if configured else []
    candidates.extend(filter(None, (
        shutil.which("soffice"),
        shutil.which("soffice.com"),
        shutil.which("libreoffice"),
        r"C:\\Program Files\\LibreOffice\\program\\soffice.com",
        r"C:\\Program Files\\LibreOffice\\program\\soffice.exe",
        r"C:\\Program Files (x86)\\LibreOffice\\program\\soffice.com",
    )))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return ""


def render_pptx_previews(pptx_path: str | Path, output_dir: str | Path) -> OfficePreviewResult:
    """Render a PPTX through LibreOffice to actual page PNGs.

    No synthetic fallback belongs here. The caller may choose a developer
    fallback for Workbench continuity, but only this result is authoritative
    for visual/font QA.
    """
    soffice = find_soffice()
    if not soffice:
        return OfficePreviewResult(reason="LibreOffice/soffice is not installed")
    try:
        import fitz
    except ImportError:
        return OfficePreviewResult(renderer=soffice, reason="PyMuPDF is unavailable")

    source = Path(pptx_path).resolve()
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vonish-ppt-preview-") as temp_dir:
        temp = Path(temp_dir)
        profile = temp / "profile"
        profile.mkdir()
        env = os.environ.copy()
        env.update({"HOME": str(temp), "TMP": str(temp), "TEMP": str(temp)})
        command = [
            soffice, "--headless", f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to", "pdf:impress_pdf_Export", "--outdir", str(temp), str(source),
        ]
        try:
            completed = subprocess.run(command, cwd=str(temp), env=env, capture_output=True,
                                       text=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return OfficePreviewResult(renderer=soffice, reason=f"LibreOffice render failed: {exc}")
        pdf_path = temp / f"{source.stem}.pdf"
        if completed.returncode != 0 or not pdf_path.exists():
            detail = (completed.stderr or completed.stdout or "unknown conversion failure").strip()
            return OfficePreviewResult(renderer=soffice, reason=f"LibreOffice render failed: {detail[:300]}")

        pdf = fitz.open(pdf_path)
        pages: list[OfficePreviewPage] = []
        try:
            for index, page in enumerate(pdf):
                pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                png_path = target / f"slide-{index:02d}.png"
                pixmap.save(str(png_path))
                pages.append(OfficePreviewPage(index=index, path=png_path,
                                                width=pixmap.width, height=pixmap.height))
        finally:
            pdf.close()
    return OfficePreviewResult(available=True, renderer=soffice, pages=pages)
