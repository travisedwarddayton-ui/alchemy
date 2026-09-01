"""Optical character recognition, on the CPU, beside the GPU rather than on it.

WHY CPU

Travis, 2026-09-01: "i like OCR on CPU thats good for this solution." The 4090
has 1.2 GiB free and already crashed once at higher utilisation, and the model
it holds is answering four other services. Turning that model's vision tower on
would mean re-tuning a shared budget to do a job a C++ engine does in a second.

It also stays inside the always GPU rule rather than around it: that rule is
scoped to torch services, which is exactly why `faster-whisper` is allowed CPU
in this same container. Tesseract is not torch either.

WHAT IT IS FOR

Everything that arrives as pixels. A photographed cedula, a scanned lease, an
insurance certificate someone snapped on a phone, and the case that started it:
a passport, whose machine readable zone can be read and then CHECKED, see
`mrz.py`. Until now `_image` returned an empty string, so a scan ingested as
dimensions and an orientation flag and told nobody anything.

FAIL SOFT, AND SAY SO

If tesseract is not installed the extractor returns no text and records why, in
the technical metadata, rather than throwing. A missing OCR binary should make a
document less useful, not make it fail to arrive.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Any

# Languages to load. Spanish and Catalan are here because the corpus this is
# aimed at is a Barcelona property operation, and English because the MRZ and
# most technical documents are.
LANGS = os.getenv("OCR_LANGS", "eng+spa+cat")
TIMEOUT = int(os.getenv("OCR_TIMEOUT", "120"))
# Above this, OCR of a long scan costs more than the answer is worth in a
# request. Bulk import can raise it.
MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "20"))


def available() -> bool:
    return shutil.which("tesseract") is not None


def pdf_render_available() -> bool:
    return shutil.which("pdftoppm") is not None


def _run(cmd: list[str], timeout: int = TIMEOUT) -> str:
    out = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or b"").decode("utf-8", "replace")[:300])
    return (out.stdout or b"").decode("utf-8", "replace")


def image_text(path: str, langs: str = LANGS) -> dict[str, Any]:
    """Text from one image. `psm 3` is full page segmentation, which is right for
    a document scan and wrong for a single line, and a passport page is a page."""
    if not available():
        return {"text": "", "ok": False, "why": "tesseract is not installed"}
    try:
        txt = _run(["tesseract", path, "stdout", "-l", langs, "--psm", "3"])
        return {"text": txt.strip(), "ok": True, "engine": "tesseract", "langs": langs}
    except Exception as exc:                                    # noqa: BLE001
        return {"text": "", "ok": False, "why": str(exc)[:200]}


def pdf_text(path: str, langs: str = LANGS, max_pages: int = MAX_PAGES) -> dict[str, Any]:
    """OCR a PDF that carries no text layer, by rendering its pages first.

    A scan saved as a PDF is the single most common shape a document arrives in,
    and `pypdf` returns an empty string for every page of one. Without this,
    those documents ingest as blank.
    """
    if not available() or not pdf_render_available():
        return {"text": "", "ok": False,
                "why": "tesseract or pdftoppm is not installed"}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            # 200 dpi is the floor at which OCR-B in an MRZ reads reliably; 300
            # is better and costs about twice the time.
            _run(["pdftoppm", "-r", "200", "-png", "-l", str(max_pages),
                  path, os.path.join(tmp, "p")], timeout=TIMEOUT * 2)
        except Exception as exc:                                # noqa: BLE001
            return {"text": "", "ok": False, "why": f"render failed: {exc}"[:200]}
        pages = sorted(f for f in os.listdir(tmp) if f.endswith(".png"))
        parts = []
        for f in pages:
            r = image_text(os.path.join(tmp, f), langs)
            parts.append(r.get("text", ""))
        return {"text": "\n\n".join(p for p in parts if p).strip(), "ok": True,
                "engine": "tesseract", "langs": langs, "pages_ocred": len(pages)}
