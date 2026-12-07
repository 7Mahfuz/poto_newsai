"""Text out of the files editors attach to a workspace: Word, PDF, PowerPoint, Excel, CSV, text, subtitles,
web pages and pictures. Only the text is kept, so the original file never has to be stored.
"""

from __future__ import annotations

import csv
import html
import io
import re
import zipfile
from dataclasses import dataclass, field

from app.services.llm import vision
from app.services.transcript import TranscriptError, clean_transcript, docx_text

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = 400_000  # about 70,000 words: a whole book is more than any event needs
MAX_SHEET_ROWS = 2_000
SCANNED_CHARS_PER_PAGE = 80  # a PDF with less text than this per page is a scan: the AI reads it instead

IMAGE_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "heic": "image/heic",
    "heif": "image/heif",
}
TEXT_EXTS = {"txt", "md", "markdown", "text", "log"}
TRANSCRIPT_EXTS = {"vtt", "srt"}
ACCEPTED = sorted({"pdf", "docx", "pptx", "xlsx", "csv", "htm", "html", *TEXT_EXTS, *TRANSCRIPT_EXTS, *IMAGE_TYPES})


class DocumentError(ValueError):
    """The file can't be read; the message tells the editor what to do instead."""


@dataclass
class Extracted:
    kind: str  # document | image | transcript
    text: str
    mime_type: str
    meta: dict = field(default_factory=dict)


def ext_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pdf(data: bytes) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:  # noqa: BLE001
                raise DocumentError("This PDF is password-protected. Save a copy without the password and attach that.") from e
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
    except PdfReadError as e:
        raise DocumentError("This PDF couldn't be opened. It may be damaged; try exporting it again.") from e
    text = "\n\n".join(f"[Page {i}]\n{t}" for i, t in enumerate(pages, 1) if t)
    meta = {"pages": len(pages)}
    if len(re.sub(r"\s", "", text)) < SCANNED_CHARS_PER_PAGE * max(1, len(pages)):
        # A scan (pictures of pages): let the AI read the pages instead.
        try:
            read, model = vision.read(data, "application/pdf", document=True)
        except vision.VisionError as e:
            meta["warning"] = f"This PDF looks scanned and the AI couldn't read it: {e}"
        else:
            text, meta["read_by"] = read, model
    return Extracted("document", text, "application/pdf", meta)


def _pptx(data: bytes) -> Extracted:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise DocumentError("This isn't a readable PowerPoint (.pptx) file.") from e

    def number(name: str) -> int:
        m = re.search(r"(\d+)\.xml$", name)
        return int(m.group(1)) if m else 0

    def texts(xml: str) -> str:
        paras = re.findall(r"<a:p>(.*?)</a:p>", xml, flags=re.S)
        lines = [html.unescape("".join(re.findall(r"<a:t>(.*?)</a:t>", p, flags=re.S))).strip() for p in paras]
        return "\n".join(line for line in lines if line)

    names = z.namelist()
    slides = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=number)
    out = []
    for i, name in enumerate(slides, 1):
        body = texts(z.read(name).decode("utf-8", errors="replace"))
        notes_name = f"ppt/notesSlides/notesSlide{number(name)}.xml"
        notes = texts(z.read(notes_name).decode("utf-8", errors="replace")) if notes_name in names else ""
        block = f"[Slide {i}]\n{body}"
        if notes:
            block += f"\nSpeaker notes: {notes}"
        out.append(block)
    return Extracted(
        "document", "\n\n".join(out), "application/vnd.openxmlformats-officedocument.presentationml.presentation", {"slides": len(slides)}
    )


def _xlsx(data: bytes) -> Extracted:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001 - openpyxl raises many types
        raise DocumentError("This isn't a readable Excel (.xlsx) file.") from e
    out, cut = [], False
    for ws in wb.worksheets:
        rows = []
        for n, row in enumerate(ws.iter_rows(values_only=True)):
            if n >= MAX_SHEET_ROWS:
                cut = True
                break
            cells = ["" if v is None else str(v).strip() for v in row]
            if any(cells):
                rows.append(" | ".join(cells).rstrip(" |"))
        if rows:
            out.append(f"[Sheet: {ws.title}]\n" + "\n".join(rows))
    wb.close()
    meta = {"warning": f"Only the first {MAX_SHEET_ROWS:,} rows of each sheet were read."} if cut else {}
    return Extracted("document", "\n\n".join(out), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", meta)


def _csv(data: bytes) -> Extracted:
    text = _decode_text(data)
    rows = [" | ".join(c.strip() for c in row) for row in csv.reader(io.StringIO(text))][:MAX_SHEET_ROWS]
    return Extracted("document", "\n".join(r for r in rows if r.strip(" |")), "text/csv")


def _html(data: bytes) -> Extracted:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(_decode_text(data), "lxml")
    for tag in soup(["script", "style", "nav", "footer", "noscript"]):
        tag.decompose()
    return Extracted("document", soup.get_text("\n"), "text/html")


def extract(filename: str, data: bytes) -> Extracted:
    """Read one attached file. Raises DocumentError when it can't be used."""
    if not data:
        raise DocumentError("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError(f"The file is {len(data) / 1024 / 1024:.0f} MB; files can be up to {MAX_FILE_BYTES // 1024 // 1024} MB.")
    ext = ext_of(filename)
    if ext == "pdf" or data[:5] == b"%PDF-":
        out = _pdf(data)
    elif ext == "docx":
        try:
            out = Extracted("document", docx_text(data), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        except TranscriptError as e:
            raise DocumentError(str(e)) from e
    elif ext == "pptx":
        out = _pptx(data)
    elif ext == "xlsx":
        out = _xlsx(data)
    elif ext == "csv":
        out = _csv(data)
    elif ext in ("htm", "html"):
        out = _html(data)
    elif ext in TRANSCRIPT_EXTS:
        out = Extracted("transcript", clean_transcript(_decode_text(data)), "text/vtt" if ext == "vtt" else "application/x-subrip")
    elif ext in TEXT_EXTS:
        out = Extracted("document", _decode_text(data), "text/plain")
    elif ext in IMAGE_TYPES:
        mime = IMAGE_TYPES[ext]
        meta: dict = {}
        try:
            text, meta["read_by"] = vision.read(data, mime)
        except vision.VisionError as e:
            text, meta["warning"] = "", f"The picture is attached, but the AI couldn't read it: {e}"
        out = Extracted("image", text, mime, meta)
    elif ext in ("doc", "ppt", "xls", "pages", "key", "numbers", "rtf"):
        raise DocumentError(f"Old or Apple .{ext} files can't be read. Save it as PDF or as .docx / .pptx / .xlsx, then attach that.")
    else:
        raise DocumentError(f"NewsAI can't read .{ext or 'unknown'} files. Use PDF, Word, PowerPoint, Excel, CSV, text or a picture.")
    out.text = _tidy(out.text)
    if len(out.text) > MAX_TEXT_CHARS:
        out.text = out.text[:MAX_TEXT_CHARS]
        out.meta["warning"] = f"The file is very long; only the first {MAX_TEXT_CHARS:,} characters were kept."
    if not out.text and out.kind != "image" and "warning" not in out.meta:
        raise DocumentError("No text was found in this file.")
    return out
