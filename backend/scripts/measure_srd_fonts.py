"""TEMPORARY: print font/size span counts for an SRD PDF. Removed before ready."""
import sys
from collections import Counter, defaultdict

import pymupdf

counts: Counter = Counter()
samples: dict = defaultdict(list)
with pymupdf.open(sys.argv[1]) as doc:
    print("pages", len(doc))
    for n, page in enumerate(doc, 1):
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    t = s["text"].strip()
                    if not t:
                        continue
                    k = (s["font"], round(s["size"], 1))
                    counts[k] += 1
                    if len(samples[k]) < 6:
                        samples[k].append((n, t[:40]))
for k, c in sorted(counts.items(), key=lambda kv: -kv[1]):
    print(k, c, samples[k])
