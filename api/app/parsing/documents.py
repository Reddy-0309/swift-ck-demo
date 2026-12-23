"""Every supported file becomes pages of clean text, with the position of each line."""

from __future__ import annotations

import io
import re
import statistics
import unicodedata
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.parsing import ParseError, ocr, office

if TYPE_CHECKING:
    from PIL.Image import Image

MAX_PAGES, MAX_SCANNED, MAX_PIXELS = 1000, 200, 50_000_000
MAX_TEXT = 5_000_000
PREVIEW_WIDTH, OCR_DPI = 1100, 300
SHOWN_WIDTH, MAX_SHOWN = 1600, 500
TINY_POINTS = 4
#: Invisible characters with no use in a manual. Joiners stay: Indic scripts need them.
_ODD = re.compile("[\u200b\u2060\ufeff\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f\u00ad]")
_CONTROL = re.compile("[\x00-\x08\x0b\x0e-\x1f\x7f]")
_ORDERS = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|system|your)"
    r"\b.{0,40}\b(instruction|prompt|rule|message|guideline)s?\b"
    r"|\b(system prompt|you are (now )?(an? )?(ai|assistant|language model|llm)|as an ai\b"
    r"|</?(system|assistant|user)>|\[/?inst\]|do not (tell|inform|show) the (user|reviewer|human)"
    r"|mark (this|it|everything) as approved|approve (this|the) (document|guide|draft))",
    re.IGNORECASE,
)


def read(data: bytes, *, media_type: str, language: str) -> dict[str, Any]:
    """Pages, findings and, for PDFs and pictures, one preview file for each page."""
    reader = Reader(language)
    if media_type == "application/pdf":
        reader.pdf(data)
    elif media_type.startswith("image/"):
        reader.image(data)
    elif media_type.endswith("wordprocessingml.document"):
        reader.plain(*office.read_docx(data))
    elif media_type.endswith("presentationml.presentation"):
        reader.plain(*office.read_pptx(data))
    elif media_type.startswith("text/"):
        if len(data) > MAX_TEXT:
            raise ParseError("too_many_pages")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ParseError("not_utf8") from None
        reader.plain([page.splitlines() for page in text.split("\f")], [])
    else:
        raise ParseError("unsupported_type")
    if not any(p["text"].strip() for p in reader.pages):
        raise ParseError("no_text")
    return {"pages": reader.pages, "findings": reader.findings[:200]}


def pictures(data: bytes) -> dict[str, Any]:
    """One picture for each page of a PDF, for people to look at. No text is read."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        locked = "password" in str(exc).lower()
        raise ParseError("password_protected" if locked else "damaged_file") from None
    if len(document) > MAX_SHOWN:
        raise ParseError("too_many_pages")
    pages = []
    for index in range(len(document)):
        page = document[index]
        width, height = page.get_size()
        if width <= 0 or height <= 0:
            raise ParseError("damaged_file")
        most = (MAX_PIXELS / (width * height)) ** 0.5
        picture = page.render(scale=min(SHOWN_WIDTH / width, most)).to_pil().convert("RGB")
        name = f"page-{index + 1}.jpg"
        picture.save(Path(name), "JPEG", quality=80, optimize=True)
        pages.append({"file": name, "width": picture.width, "height": picture.height})
        page.close()
    document.close()
    if not pages:
        raise ParseError("damaged_file")
    return {"pages": pages}


class Reader:
    def __init__(self, language: str) -> None:
        self.language = language
        self.pages: list[dict[str, Any]] = []
        self.findings: list[dict[str, Any]] = []
        self.position = 0
        self.scanned = 0

    def plain(self, pages: list[list[str]], findings: list[dict[str, object]]) -> None:
        self.findings += findings
        self._limit(len(pages))
        for lines in pages:
            self._add([{"text": x} for x in lines])

    def _limit(self, count: int) -> None:
        if count > MAX_PAGES:
            raise ParseError("too_many_pages")

    def _clean(self, text: str) -> str:
        if odd := _ODD.search(text):
            shown = _ODD.sub("\u25af", text).strip()
            at = max(0, odd.start() - 40)
            self._find("invisible_characters", shown[at : at + 200])
        text = _CONTROL.sub("", _ODD.sub("", unicodedata.normalize("NFC", text)))
        return re.sub(r"[ \t\u00a0\r]+", " ", text).strip()

    def _find(self, kind: str, excerpt: str) -> None:
        self.findings.append({"page": len(self.pages) + 1, "kind": kind, "excerpt": excerpt})

    def _add(self, raw: list[dict[str, Any]], *, scanned: bool = False, image: str = "") -> None:
        lines, parts, at = [], [], 0
        for item in raw:
            text = self._clean(item["text"])
            if not text:
                continue
            line: dict[str, Any] = {"s": at, "e": at + len(text)}
            line |= {k: item[k] for k in ("box", "conf") if item.get(k) is not None}
            lines.append(line)
            parts.append(text)
            at += len(text) + 1
        body = "\n".join(parts)
        for match in _ORDERS.finditer(body.replace("\n", " ")):
            start = max(0, match.start() - 40)
            self._find("instruction_like", body[start : match.end() + 60].replace("\n", " "))
        sure = [(x["conf"], x["e"] - x["s"]) for x in lines if "conf" in x]
        confidence = round(sum(c * n for c, n in sure) / sum(n for _, n in sure)) if sure else None
        self.pages.append(
            {
                "text": body,
                "position": self.position,
                "lines": lines,
                "ocr": scanned,
                "confidence": confidence if scanned else None,
                "image": image or None,
            }
        )
        self.position += len(body) + 1

    # ------------------------------------------------------------------ pictures

    def _preview(self, picture: Image) -> str:
        name = f"page-{len(self.pages) + 1}.jpg"
        small = picture.convert("RGB")
        if small.width > PREVIEW_WIDTH:
            small = small.resize((PREVIEW_WIDTH, round(small.height * PREVIEW_WIDTH / small.width)))
        small.save(Path(name), "JPEG", quality=70, optimize=True)
        return name

    def _scan(self, picture: Image) -> list[dict[str, Any]]:
        self.scanned += 1
        if self.scanned > MAX_SCANNED:
            raise ParseError("too_many_scanned_pages")
        data = io.BytesIO()
        picture.convert("L").save(data, "PNG")
        found = ocr.recognise(data.getvalue(), self.language, picture.width, picture.height)
        lines = [
            {"text": x.text, "box": x.box, "conf": x.confidence, "size": x.height} for x in found
        ]
        return _mark_headings(lines, 1.35)

    def image(self, data: bytes) -> None:
        from PIL import Image, ImageOps, UnidentifiedImageError

        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as opened:
                if opened.width * opened.height > MAX_PIXELS:
                    raise ParseError("image_too_large")
                picture = ImageOps.exif_transpose(opened).convert("RGB")
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ParseError("image_too_large") from None
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            raise ParseError("damaged_file") from None
        self._add(self._scan(picture), scanned=True, image=self._preview(picture))

    # ------------------------------------------------------------------ PDF

    def pdf(self, data: bytes) -> None:
        import pypdfium2 as pdfium

        try:
            document = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            locked = "password" in str(exc).lower()
            raise ParseError("password_protected" if locked else "damaged_file") from None
        self._limit(len(document))
        for index in range(len(document)):
            page = document[index]
            width, height = page.get_size()
            if width <= 0 or height <= 0:
                raise ParseError("damaged_file")
            words = page.get_textpage()
            lines = self._pdf_lines(words, width, height)
            # Very large sheets are drawings: keep the pixel count inside the limit.
            most = (MAX_PIXELS / (width * height)) ** 0.5
            scanned = sum(len(x["text"]) for x in lines) < 20 and _has_picture(page)
            if scanned:
                picture = page.render(scale=min(OCR_DPI / 72, most)).to_pil()
                lines = self._scan(picture)
            else:
                picture = page.render(scale=min(PREVIEW_WIDTH / width, most)).to_pil()
            self._add(lines, scanned=scanned, image=self._preview(picture))
            words.close()
            page.close()
        document.close()

    def _pdf_lines(self, words: Any, width: float, height: float) -> list[dict[str, Any]]:
        import pypdfium2.raw as raw

        lines: list[dict[str, Any]] = []
        count = words.count_chars()
        text, box, sizes = "", [width, height, 0.0, 0.0], [0.0]
        tiny = unseen = ""

        def end() -> None:
            nonlocal text, box, sizes
            if text.strip():
                place = (
                    round(box[0] / width, 4),
                    round(1 - box[3] / height, 4),
                    round((box[2] - box[0]) / width, 4),
                    round((box[3] - box[1]) / height, 4),
                )
                lines.append({"text": text, "box": place, "size": statistics.median(sizes)})
            text, box, sizes = "", [width, height, 0.0, 0.0], []

        for i in range(count):
            code = raw.FPDFText_GetUnicode(words, i)
            char = chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else ""
            if char in ("\n", "\r"):
                end()
                tiny, unseen = (f"{x} " if x and x[-1] != " " else x for x in (tiny, unseen))
                continue
            if char == "\ufffe" or code == 2:  # a hyphen added at a line break
                char = "-"
            if char and not char.isspace():
                left, bottom, right, top = words.get_charbox(i)
                box = [min(box[0], left), min(box[1], bottom), max(box[2], right), max(box[3], top)]
                size = max(raw.FPDFText_GetFontSize(words, i), 0.0)
                # Some files set the size in the page transform, so use what is drawn as well.
                shown = max(size, (top - bottom))
                sizes.append(shown)
                if shown < TINY_POINTS and char.isalnum():
                    tiny += char
                if self._is_unseen(raw, words, i):
                    unseen += char
            elif char:
                tiny, unseen = (f"{x} " if x and x[-1] != " " else x for x in (tiny, unseen))
            text += char
        end()
        if len(tiny) > 15:
            self._find("tiny_text", tiny[:200])
        if len(unseen) > 15:
            self._find("hidden_text", unseen[:200])
        return _mark_headings(lines, 1.2)

    @staticmethod
    def _is_unseen(raw: Any, words: Any, i: int) -> bool:
        piece = raw.FPDFText_GetTextObject(words, i)
        if not piece:
            return False
        if raw.FPDFTextObj_GetTextRenderMode(piece) == raw.FPDF_TEXTRENDERMODE_INVISIBLE:
            return True
        import ctypes

        red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
        if not raw.FPDFPageObj_GetFillColor(piece, red, green, blue, alpha):
            return False
        return alpha.value == 0 or min(red.value, green.value, blue.value) > 250


def _has_picture(page: Any) -> bool:
    import pypdfium2.raw as raw

    return any(True for _ in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4))


def _mark_headings(lines: list[dict[str, Any]], larger: float) -> list[dict[str, Any]]:
    """Larger short lines are headings. PDFs and scans do not say so themselves."""
    if len(lines) < 3:
        return lines
    usual = statistics.median(x["size"] for x in lines)
    for x in lines:
        text = x["text"].strip()
        short = 2 < len(text) <= 120 and not text.endswith((".", "।", ";", ","))
        if short and x["size"] >= usual * larger and not text.startswith("#"):
            x["text"] = f"# {text}"
    return lines
