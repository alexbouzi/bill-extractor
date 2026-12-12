"""Build docs/PART_B.pdf: Part A results (3 bills) + Part B answers, with the mermaid diagrams drawn.

Needs: pip install markdown, and Chrome or Edge (headless print). The page loads mermaid.js from jsDelivr.
Usage: python docs/build_pdf.py
"""
import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/alexbouzi/bill-extractor/blob/main/"
BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "google-chrome", "chromium", "msedge"]

CSS = """
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10.5pt; line-height: 1.45; color: #111; }
h1 { font-size: 20pt; border-bottom: 2px solid #333; padding-bottom: 4px; }
h2 { font-size: 15pt; margin-top: 22px; border-bottom: 1px solid #aaa; page-break-after: avoid; }
h3 { font-size: 12pt; margin-top: 16px; page-break-after: avoid; }
table { border-collapse: collapse; margin: 8px 0; width: 100%; font-size: 9pt; page-break-inside: auto; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 3px 5px; vertical-align: top; text-align: left; }
th { background: #eee; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #f3f3f3; padding: 0 2px; }
.mermaid { text-align: center; margin: 10px 0; page-break-inside: avoid; }
.mermaid svg { max-height: 9cm; }
p:has(+ .mermaid) { page-break-after: avoid; }
hr { border: 0; border-top: 1px solid #ccc; margin: 18px 0; }
a { color: #0645ad; text-decoration: none; }
@page { size: A4; margin: 16mm 14mm; }
"""


def part_a() -> str:
    text = (ROOT / "results" / "README.md").read_text(encoding="utf-8")
    section = text.split("## Σύγκριση μοντέλων")[0].split("\n", 1)[1]  # drop the "# Αποτελέσματα" title
    section = re.sub(r"(?m)^## ", "### ", section.split("\n", 1)[1])
    return "## Μέρος Α: αποτελέσματα για τους 3 λογαριασμούς\n" + section


def to_html(md: str) -> str:
    md = re.sub(r"\]\((\.\./)?(results|app|docs|eval)/", lambda m: f"]({REPO}{m.group(2)}/", md)
    md = md.replace("](final_3_bills.json)", f"]({REPO}results/final_3_bills.json)")
    md = md.replace("](SUMMARY.md)", f"]({REPO}results/SUMMARY.md)")
    # GitHub allows a list right after a paragraph line; python-markdown needs a blank line.
    md = re.sub(r"(?m)^([^\s|#>-].*)\n((?:- |\d+\. ))", r"\1\n\n\2", md)
    body = markdown.markdown(md, extensions=["tables", "fenced_code", "sane_lists"])
    body = re.sub(r'<pre><code class="language-mermaid">(.*?)</code></pre>',
                  lambda m: f'<div class="mermaid">{html.unescape(m.group(1))}</div>', body, flags=re.S)
    return f"""<!DOCTYPE html><html lang="el"><head><meta charset="utf-8"><style>{CSS}</style>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>mermaid.initialize({{startOnLoad: true, theme: "neutral", flowchart: {{useMaxWidth: true}}}});</script>
</head><body>{body}</body></html>"""


def main():
    part_b = (ROOT / "docs" / "PART_B.md").read_text(encoding="utf-8")
    title, rest = part_b.split("\n", 1)
    md = ("# Λογαριασμός ρεύματος → φόρμα σύμβασης\n\n"
          f"Αλέξανδρος Μπουζιώτης · Κώδικας: {REPO.rsplit('/blob', 1)[0]}\n\n"
          + part_a() + "\n---\n\n" + "#" + title + "\n" + rest)
    browser = next((b for b in BROWSERS if Path(b).exists() or shutil.which(b)), None)
    if not browser:
        raise SystemExit("Χρειάζεται Chrome ή Edge.")
    out = ROOT / "docs" / "PART_B.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "part_b.html"
        page.write_text(to_html(md), encoding="utf-8")
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        "--virtual-time-budget=15000", f"--user-data-dir={tmp}/profile",
                        f"--print-to-pdf={out}", page.as_uri()], check=True, timeout=120)
    print(f"-> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
