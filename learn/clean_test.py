from pathlib import Path
from policypilot.ingest.parser import parse_pdf
from policypilot.ingest.cleaner import clean_pages

pages = clean_pages(parse_pdf("data/raw/star_comprehensive_wording.pdf"))

lines = []
for p in pages:
    lines.append(f"########## PAGE {p['page']} START | {len(p['text'])} characters")
    lines.append(p["text"])
    lines.append(f"########## PAGE {p['page']} END")
    lines.append(f"---------- removed from page {p['page']}: {len(p['removed'])} lines")
    for r in p["removed"]:
        lines.append(f"   REMOVED: {r}")
    lines.append("")

Path("learn/star_cleaned.txt").write_text("\n".join(lines), encoding="utf-8")
print("Saved learn/star_cleaned.txt")