"""Turn an uploaded PDF/JPG/PNG into JPEG page images sized for the model.

Image input tokens scale with pixel count (Claude: ~ width*height/750), so we only
ever shrink, never enlarge. Byte size does not affect tokens; JPEG just keeps uploads small.
"""
import io

import pymupdf as fitz
from PIL import Image, ImageOps

JPEG_QUALITY = 85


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


def page_count(data: bytes) -> int:
    if sniff(data) != "pdf":
        return 1
    with fitz.open(stream=data, filetype="pdf") as doc:
        return doc.page_count


def to_images(data: bytes, max_edge: int = 1568, pages: str = "first") -> list[bytes]:
    """Return JPEG bytes per page. pages="first" or "all" (PDF only)."""
    kind = sniff(data)
    if kind != "pdf":
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))  # phone photos
        return [_to_jpeg(img, max_edge)]

    out = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.page_count == 0:
            raise UnsupportedFile("Το PDF δεν έχει σελίδες.")
        selected = [doc[0]] if pages == "first" else list(doc)
        for page in selected:
            zoom = max_edge / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            out.append(_to_jpeg(img, max_edge))
    return out
