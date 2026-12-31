from pathlib import Path
from docling.document_converter import DocumentConverter

##pdf = "data/raw/star_comprehensive_wording.pdf"
pdf = "data/raw/irdai_mc_protection_of_policyholders_2024.pdf"

converter = DocumentConverter()       # creates the PDF reader
result = converter.convert(pdf,page_range=(1, 3))       # reads the PDF: layout, tables, text

text = result.document.export_to_markdown()   # turns it into clean text with headings
##Path("learn/star_output.md").write_text(text, encoding="utf-8")
Path("learn/irdai_output.md").write_text(text, encoding="utf-8")

print("Characters extracted:", len(text))
print(text[:1000])                    # show the first 1000 characters