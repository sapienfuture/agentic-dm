"""TEMPORARY: dump the heading skeleton of an SRD PDF. Removed before ready."""
import sys

import pymupdf

with pymupdf.open(sys.argv[1]) as doc:
    for n, page in enumerate(doc, 1):
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    t = s["text"].strip()
                    sz = round(s["size"], 1)
                    if t and "GillSans-SemiBold" == s["font"] and sz in (26.0, 18.0, 14.0, 14.8, 12.0):
                        print("H", n, sz, t[:50])
                    elif t and sz in (12.0, 14.8) and "SemiBold" not in s["font"]:
                        print("O", n, sz, s["font"], t[:40])
