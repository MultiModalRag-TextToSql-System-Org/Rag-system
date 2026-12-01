#!/usr/bin/env python3
"""
Fixes "I upload an image, ask about it, and the answer says the data isn't there".

Why it happens: for images the text comes ONLY from OCR (PaddleOCR). The VLM step is told
"do NOT transcribe the text", so when OCR fails the image is indexed with no text at all
(or with the literal marker NO_VISUAL_INFORMATION).

What this patch does to ProcessController.get_image_content:
  1. If OCR returns no text, the VLM (GPT vision) is asked to transcribe the text instead.
  2. The NO_VISUAL_INFORMATION marker is no longer indexed as if it were content.

Run from the project root (the folder that contains src/):

    python apply_ocr_fallback.py --check    # dry run
    python apply_ocr_fallback.py            # apply (backup: ProcessController.py.bak_ocr)

If the expected code is not found, NOTHING is changed.
"""

import pathlib
import shutil
import sys

DRY = "--check" in sys.argv
ROOT = pathlib.Path(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv else pathlib.Path(".")
TARGET = ROOT / "src/controllers/ProcessController.py"

FALLBACK_BLOCK = r'''

                    if not ocr_text.strip():

                        # OCR returned nothing (for example the OCR engine is unavailable):
                        # let the VLM read the text instead of indexing an empty image.
                        self.logger.warning(
                            f"OCR returned no text for {file_id}; "
                            f"using VLM transcription fallback"
                        )

                        prompt = """
Transcribe ALL the text in this document image exactly as written,
in its original language (Arabic and/or English), keeping the reading order.
Keep numbers, dates, names and article numbers exactly as they appear.
Render tables as Markdown tables.
Do NOT summarize, translate, explain or add comments.
If there are stamps, signatures, logos or handwriting, mention them briefly in [square brackets].

If the image contains no readable text, return exactly:

NO_VISUAL_INFORMATION
"""'''

FILTER_BLOCK = r'''{indent}# do not index the "nothing to add" marker as if it were content
{indent}if vlm_text.strip().upper().startswith("NO_VISUAL_INFORMATION"):
{indent}    vlm_text = ""

'''


def patch(s: str) -> str:
    if "VLM transcription fallback" in s:
        return s

    # 1) fallback prompt, placed right after the original VLM prompt string
    marker = "Return a short plain-text answer only."
    i = s.find(marker)
    if i < 0:
        raise ValueError("could not find the VLM prompt ('Return a short plain-text answer only.')")
    end = s.find('"""', i)
    if end < 0 or end - i > 200:
        raise ValueError("could not find the end of the VLM prompt string")
    end += 3
    s = s[:end] + FALLBACK_BLOCK + s[end:]

    # 2) filter the marker, right before the OCR + VLM parts are combined
    c = s.find("# Combine OCR + VLM")
    if c < 0:
        raise ValueError("could not find '# Combine OCR + VLM'")
    cp = s.find("content_parts = []", c)
    if cp < 0 or cp - c > 400:
        raise ValueError("could not find 'content_parts = []' after '# Combine OCR + VLM'")
    line_start = s.rfind("\n", 0, cp) + 1
    indent = s[line_start:cp]
    if indent.strip():
        raise ValueError("unexpected layout around 'content_parts = []'")
    s = s[:line_start] + FILTER_BLOCK.format(indent=indent) + s[line_start:]

    return s


def main() -> int:
    if not TARGET.exists():
        print(f"NOTHING WAS CHANGED: {TARGET} not found (run this from the project root).")
        return 1

    original = TARGET.read_text(encoding="utf-8")
    try:
        updated = patch(original)
    except ValueError as e:
        print(f"NOTHING WAS CHANGED: {e}\nSend me this message and I will fix the script.")
        return 1

    if updated == original:
        print(f"already patched: {TARGET}")
        return 0

    if DRY:
        print(f"would patch: {TARGET}\n\nDry run only, nothing written.")
        return 0

    shutil.copy2(TARGET, str(TARGET) + ".bak_ocr")
    TARGET.write_text(updated, encoding="utf-8")
    print(f"patched: {TARGET}   (backup: {TARGET.name}.bak_ocr)\n\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
