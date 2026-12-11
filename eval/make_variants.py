"""Make "phone photo" versions of page 1 of each sample bill, to test beyond clean PDFs.

Usage: python -m eval.make_variants      -> eval/variants/<bill>__<variant>.jpg (gitignored, reproducible)
Each variant copies one thing that goes wrong when a customer photographs a paper bill.
"""
import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageChops, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eval" / "variants"
PHOTO_EDGE = 2400      # long edge of a typical phone photo of an A4 page, after the phone's own resize
TABLE = (96, 86, 74)   # dark table colour around the paper


def page_image(pdf: bytes, edge: int = PHOTO_EDGE) -> Image.Image:
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    zoom = edge / max(page.rect.width, page.rect.height)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
    return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")


def tilt(img):  # held at an angle, table visible around the page
    return img.rotate(6, expand=True, fillcolor=TABLE, resample=Image.BICUBIC)


def perspective(img):  # photographed from below: top edge narrower than bottom
    w, h = img.size
    d = int(w * 0.08)
    quad = (-d, 0, 0, h, w, h, w + d, 0)  # source corners: UL, LL, LR, UR
    return img.transform(img.size, Image.QUAD, quad, resample=Image.BICUBIC, fillcolor=TABLE)


def blur(img):  # slightly out of focus / hand shake
    return img.filter(ImageFilter.GaussianBlur(2.0))


def shadow(img):  # phone shadow / uneven light: one side 45% darker
    grad = Image.linear_gradient("L").rotate(90).resize(img.size).point(lambda v: 140 + v * 115 // 255)
    return ImageChops.multiply(img, Image.merge("RGB", [grad] * 3))


def sideways(img):  # photo taken in landscape, no EXIF rotation saved
    return img.rotate(90, expand=True)


def combo(img):  # a realistic bad photo: all mild problems together
    return blur(shadow(tilt(perspective(img))))


VARIANTS = {"tilt": tilt, "perspective": perspective, "blur": blur, "shadow": shadow,
            "sideways": sideways, "combo": combo}
JPEG_QUALITY = {"combo": 45}  # heavy compression only on the worst case; others like a normal phone (80)


def make(pdf_path: Path) -> list[Path]:
    base = page_image(pdf_path.read_bytes())
    out = []
    for name, fn in VARIANTS.items():
        path = OUT / f"{pdf_path.stem}__{name}.jpg"
        fn(base).save(path, "JPEG", quality=JPEG_QUALITY.get(name, 80))
        out.append(path)
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pdfs = sorted((ROOT / "samples").glob("*.pdf"))
    if not pdfs:
        raise SystemExit("Δεν βρέθηκαν PDF στο samples/ (δείτε samples/README.md)")
    for pdf in pdfs:
        for p in make(pdf):
            print(p.relative_to(ROOT))


if __name__ == "__main__":
    main()
