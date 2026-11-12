#!/usr/bin/env python3
"""
Normalize + chunk the Egyptian Civil Code (one chunk per article).

Usage:
    python chunk_civil_code.py civil_code.txt chunks.jsonl --start-at "الباب التمهيدي"

Each output line (JSONL):
    id, article, part, heading, text (display, cleaned), text_norm (for BM25)
"""
import argparse
import json
import re
import unicodedata
from collections import Counter

# ---------------------------------------------------------------- cleaning
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
TASHKEEL = re.compile(r"[\u064B-\u0652\u0670\u0640]")  # harakat + tatweel
AR_WORD = re.compile(r"[\u0621-\u064A]+")

# In this PDF the letter ك was extracted as آ ("آل" instead of "كل").
# Words that really contain آ stay untouched (keep this list tiny and review the report).
REAL_MADDA = {"القرآن", "قرآن"}

# Known extraction errors seen in the RAGAS rows (add more as you find them).
FIXES = [
    ("استئنافية", "استثنائية"),            # art. 147/2
    ("ينقضي مقدار التعويض", "ينقص مقدار التعويض"),  # art. 216
    ("ينقض التعويض", "ينقص التعويض"),      # art. 192
    ("العيوب الحفية", "العيوب الخفية"),    # art. 351
]

HEADING_RE = re.compile(
    r"(?:الكتاب|الباب|الفصل)\s+"
    r"(?:التمهيدي|الأول|الاول|الثاني|الثالث|الرابع|الخامس|السادس|السابع|الثامن|التاسع|العاشر)"
    r"\s*[–\-]\s*([^\d§]{1,70}?)(?=\s+\d+\s*[–\-]|\s+مادة|\s*$)"
)

# "مادة 163" as a real header: not preceded by an Arabic letter,
# so cross-references like "بالمادة 208" / "المادتين 221" are ignored.
ARTICLE_RE = re.compile(r"(?<![\u0621-\u064A])مادة\s*(\d{1,4})(?!\d)")
MAX_JUMP = 25  # article numbers must increase, with a bounded gap


def fix_madda(text: str, changed: Counter) -> str:
    def repl(m):
        w = m.group(0)
        if w in REAL_MADDA or "آ" not in w:
            return w
        new = w.replace("آ", "ك")
        changed[(w, new)] += 1
        return new

    return AR_WORD.sub(repl, text)


def merge_broken_words(text: str) -> str:
    """Re-join words split by line breaks (e.g. 'المض رور' -> 'المضرور')
    using corpus frequency: both halves rare, the joined word common."""
    toks = text.split(" ")
    freq = Counter(toks)
    out, i = [], 0
    while i < len(toks):
        if i + 1 < len(toks):
            a, b = toks[i], toks[i + 1]
            if (AR_WORD.fullmatch(a) and AR_WORD.fullmatch(b)
                    and freq[a] <= 2 and freq[b] <= 2 and freq[a + b] >= 3):
                out.append(a + b)
                i += 2
                continue
        out.append(toks[i])
        i += 1
    return " ".join(out)


def normalize(raw: str, changed: Counter) -> str:
    t = unicodedata.normalize("NFKC", raw).translate(ARABIC_DIGITS)
    t = TASHKEEL.sub("", t)
    t = re.sub(r"\s+", " ", t)
    t = fix_madda(t, changed)
    for a, b in FIXES:
        t = t.replace(a, b)
    t = re.sub(r"\)\s*(\d)\s*\(", r" (\1) ", t)      # ")2 (" -> " (2) "
    t = re.sub(r"\s+([.,،:؛])", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    return merge_broken_words(t)


def norm_for_search(t: str) -> str:
    """Aggressive normalization for BM25 only (never shown to the LLM)."""
    t = TASHKEEL.sub("", t)
    t = re.sub("[إأآ]", "ا", t).replace("ى", "ي").replace("ة", "ه")
    return t


# ---------------------------------------------------------------- chunking
def split_articles(text: str):
    raw_hits = [(m.start(), m.end(), int(m.group(1))) for m in ARTICLE_RE.finditer(text)]
    hits, last = [], 0
    for i, (s, e, n) in enumerate(raw_hits):
        nxt = raw_hits[i + 1][2] if i + 1 < len(raw_hits) else None
        small_jump = last < n <= last + MAX_JUMP
        # resync after a big gap (e.g. a lost page): accept if the next header follows n
        resync = last < n and nxt is not None and n < nxt <= n + 3
        if small_jump or resync:
            hits.append((s, e, n))
            last = n
    for i, (_, end, n) in enumerate(hits):
        stop = hits[i + 1][0] if i + 1 < len(hits) else len(text)
        yield n, text[end:stop].strip(" -–:")


def split_long(body: str, max_chars: int):
    if len(body) <= max_chars:
        return [body]
    pieces = re.split(r"(?=\(\d\)\s)", body)  # split at paragraph markers
    parts, cur = [], ""
    for p in pieces:
        if cur and len(cur) + len(p) > max_chars:
            parts.append(cur.strip())
            cur = ""
        cur += p
    if cur.strip():
        parts.append(cur.strip())
    return parts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--max-chars", type=int, default=1800)
    ap.add_argument("--start-at", default=None,
                    help="text where the code itself starts (skips the promulgation law)")
    args = ap.parse_args()

    raw = open(args.input, encoding="utf-8").read()
    changed = Counter()
    text = normalize(raw, changed)
    if args.start_at:
        idx = text.find(args.start_at)
        if idx == -1:
            raise SystemExit(f"--start-at text not found: {args.start_at!r}")
        text = text[idx:]

    heading, seen, n_chunks = "", [], 0
    with open(args.output, "w", encoding="utf-8") as f:
        for art, body in split_articles(text):
            # headings embedded in the body belong to the NEXT articles
            new_heading = heading
            for hm in HEADING_RE.finditer(body):
                new_heading = hm.group(0).strip()
            body = HEADING_RE.sub("", body).strip()
            if not body:
                heading = new_heading
                continue
            for k, part in enumerate(split_long(body, args.max_chars)):
                content = f"مادة {art}: {part}"
                rec = {
                    "id": f"art-{art}" + (f"-p{k + 1}" if k else ""),
                    "article": art,
                    "part": k + 1,
                    "heading": heading,
                    "text": content,
                    "text_norm": norm_for_search(content),
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                n_chunks += 1
            seen.append(art)
            heading = new_heading

    # ------------------------------------------------------------ report
    full = set(range(seen[0], seen[-1] + 1)) if seen else set()
    missing = sorted(full - set(seen))
    print(f"articles: {len(seen)}  chunks: {n_chunks}  range: {seen[:1]}..{seen[-1:]}")
    print(f"missing numbers ({len(missing)}): {missing[:40]}{' ...' if len(missing) > 40 else ''}")
    print("top آ->ك replacements (review for real-آ words):")
    for (a, b), c in changed.most_common(25):
        print(f"  {a} -> {b}  x{c}")


if __name__ == "__main__":
    main()
