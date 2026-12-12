"""Uploaded file -> page images (app/preprocess.py): size, page cap, broken files."""
import io

import pymupdf as fitz
import pytest
from PIL import Image

from app import preprocess
from tests.fakes import make_pdf


def png(size=(400, 300), mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, "white").save(buf, "PNG")
    return buf.getvalue()


def test_pdf_first_page_is_shrunk():
    imgs = preprocess.to_images(make_pdf(), max_edge=1000)
    assert len(imgs) == 1
    assert max(Image.open(io.BytesIO(imgs[0])).size) <= 1000


def test_small_image_is_not_enlarged():
    img = Image.open(io.BytesIO(preprocess.to_images(png(), max_edge=1568)[0]))
    assert img.size == (400, 300)


def test_all_pages_is_capped():
    assert len(preprocess.to_images(make_pdf(10), max_edge=300, pages="all")) == preprocess.MAX_PAGES
    assert len(preprocess.to_images(make_pdf(2), max_edge=300, pages="all")) == 2


def test_unsupported_type_rejected():
    with pytest.raises(preprocess.UnsupportedFile):
        preprocess.sniff(b"GIF89a....")


@pytest.mark.parametrize("data", [
    b"%PDF-1.4 cut in the middle",
    png()[:60],                       # truncated PNG
    b"\xff\xd8\xff" + b"\x00" * 40,   # JPEG header, no image
])
def test_broken_file_is_a_clear_error_not_a_crash(data):
    with pytest.raises(preprocess.UnsupportedFile):
        preprocess.to_images(data)


def test_password_protected_pdf_rejected():
    doc = fitz.open()
    doc.new_page()
    locked = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(preprocess.UnsupportedFile, match="κωδικό"):
        preprocess.to_images(locked)


def test_huge_image_rejected_before_decoding():
    with pytest.raises(preprocess.UnsupportedFile, match="μεγάλη"):
        preprocess.to_images(png((9000, 8000), mode="1"))
