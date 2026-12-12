"""Turn an uploaded PDF/JPG/PNG into JPEG page images sized for the model.

Image input tokens scale with pixel count (Claude: ~ width*height/750), so we only
ever shrink, never enlarge. Byte size does not affect tokens; JPEG just keeps uploads small.
"""
import io

import pymupdf as fitz
from PIL import Image, ImageOps

JPEG_QUALITY = 85
MAX_PAGES = 3  # Greek bills have 1-4 pages and the 5 fields are on the first ones; caps cost on a wrong 300-page upload
MAX_PIXELS = 50_000_000  # ~7000x7000: larger "images" are decompression bombs, not phone photos


class UnsupportedFile(ValueError):
    pass


def sniff(data: bytes) -> str:
    """Detect type from magic bytes; never trust the filename or browser MIME."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    raise UnsupportedFile("Υποστηρίζονται μόνο αρχεία PDF, JPG ή PNG.")


def _to_jpeg(img: Image.Image, max_edge: int) -> bytes:
    img = img.convert("RGB")
    img.thumbnail((max_edge, max_edge), Image.LANCZOS)  # shrink only
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=JPEG_QUALITY)
    return buf.getvalue()


def _open_pdf(data: bytes) -> fitz.Document:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:  # pymupdf raises several types for broken files
        raise UnsupportedFile("Το PDF δεν ανοίγει: το αρχείο είναι χαλασμένο.") from e
    if doc.needs_pass:
        doc.close()
        raise UnsupportedFile("Το PDF έχει κωδικό. Ανέβασε αρχείο χωρίς κωδικό.")
    if doc.page_count == 0:
        doc.close()
        raise UnsupportedFile("Το PDF δεν έχει σελίδες.")
    return doc


def _open_image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))  # reads the header only
        if img.width * img.height > MAX_PIXELS:
            raise UnsupportedFile("Η εικόνα είναι υπερβολικά μεγάλη.")
        img.load()
        return ImageOps.exif_transpose(img)  # phone photos
    except UnsupportedFile:
        raise
    except Exception as e:  # truncated or corrupt file
        raise UnsupportedFile("Η εικόνα δεν ανοίγει: το αρχείο είναι χαλασμένο.") from e


def page_count(data: bytes) -> int:
    if sniff(data) != "pdf":
        return 1
    with _open_pdf(data) as doc:
        return doc.page_count


def to_images(data: bytes, max_edge: int = 1568, pages: str = "first") -> list[bytes]:
    """Return JPEG bytes per page. pages="first" or "all" (PDF only, at most MAX_PAGES)."""
    kind = sniff(data)
    if kind != "pdf":
        return [_to_jpeg(_open_image(data), max_edge)]

    out = []
    with _open_pdf(data) as doc:
        selected = [doc[0]] if pages == "first" else [doc[i] for i in range(min(doc.page_count, MAX_PAGES))]
        for page in selected:
            zoom = max_edge / max(page.rect.width, page.rect.height)
            try:
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            except Exception as e:
                raise UnsupportedFile("Μια σελίδα του PDF δεν διαβάζεται: το αρχείο είναι χαλασμένο.") from e
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            out.append(_to_jpeg(img, max_edge))
    return out
