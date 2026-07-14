"""Optional Office-faithful DOCX preview rendering and page sanity checks."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PreviewPage:
    index: int
    path: Path
    width: int
    height: int
    text_chars: int
    blank: bool


@dataclass
class DocxPreviewResult:
    available: bool = False
    renderer: str = ""
    reason: str = ""
    pages: list[PreviewPage] = field(default_factory=list)


def _find_soffice() -> str:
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


def _ink_ratio(path: Path) -> float:
    from PIL import Image

    with Image.open(path) as image:
        sample = image.convert("RGB")
        sample.thumbnail((180, 260))
        pixels = list(sample.getdata())
    if not pixels:
        return 0.0
    return sum(1 for r, g, b in pixels if min(r, g, b) < 240) / len(pixels)


def render_docx_previews(docx_path: str | Path, output_dir: str | Path) -> DocxPreviewResult:
    """Render DOCX with LibreOffice then rasterize actual PDF pages via PyMuPDF.

    This intentionally has no synthetic fallback: CanvasPage source PNGs are
    useful debugging artifacts, but only an Office-compatible render counts
    as visual QA for the delivered document.
    """
    soffice = _find_soffice()
    if not soffice:
        return DocxPreviewResult(reason="LibreOffice/soffice is not installed")
    try:
        import fitz  # PyMuPDF is installed with the backend runtime.
    except ImportError:
        return DocxPreviewResult(reason="PyMuPDF is unavailable for PDF rasterization")

    source = Path(docx_path).resolve()
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vonish-docx-preview-") as temp_dir:
        temp = Path(temp_dir)
        profile = temp / "profile"
        profile.mkdir()
        env = os.environ.copy()
        env["HOME"] = str(temp)
        env["TMP"] = str(temp)
        env["TEMP"] = str(temp)
        profile_uri = profile.as_uri()
        command = [
            soffice, "--headless", f"-env:UserInstallation={profile_uri}",
            "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(temp), str(source),
        ]
        try:
            completed = subprocess.run(
                command, cwd=str(temp), env=env, capture_output=True, text=True,
                timeout=90, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return DocxPreviewResult(renderer=soffice, reason=f"LibreOffice render failed: {exc}")
        pdf_path = temp / f"{source.stem}.pdf"
        if completed.returncode != 0 or not pdf_path.exists():
            detail = (completed.stderr or completed.stdout or "unknown conversion failure").strip()
            return DocxPreviewResult(renderer=soffice, reason=f"LibreOffice render failed: {detail[:300]}")

        pdf = fitz.open(pdf_path)
        pages: list[PreviewPage] = []
        for index, page in enumerate(pdf):
            pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            png_path = target / f"page-{index + 1}.png"
            pixmap.save(str(png_path))
            text_chars = len((page.get_text("text") or "").strip())
            blank = text_chars == 0 and _ink_ratio(png_path) < 0.002
            pages.append(PreviewPage(
                index=index, path=png_path, width=pixmap.width, height=pixmap.height,
                text_chars=text_chars, blank=blank,
            ))
        pdf.close()
    return DocxPreviewResult(available=True, renderer=soffice, pages=pages)
