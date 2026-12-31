from pathlib import Path
from pypdf import PdfReader

pdf = "data/raw/star_comprehensive_wording.pdf"
reader = PdfReader(pdf)

lines = []
for number, page in enumerate(reader.pages, start=1):
    text = page.extract_text()
    lines.append(f"########## PAGE {number} START | {len(text)} characters")
    lines.append(text)
    lines.append(f"########## PAGE {number} END")
    lines.append("")

Path("learn/star_pypdf.txt").write_text("\n".join(lines), encoding="utf-8")
print("Pages read:", len(reader.pages))