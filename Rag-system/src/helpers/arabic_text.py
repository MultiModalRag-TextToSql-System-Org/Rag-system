import re
import unicodedata

# PDFs اللي خطها بيطلّع Presentation Forms هي نفسها اللي فيها مشكلة ك -> آ
PRESENTATION_FORMS = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
BIDI_MARKS = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
ALEF_MADDA_TOKEN = re.compile(r"\S*آ\S*")

# كلمات فيها آ حقيقية، ما نبدلهاش
REAL_ALEF_MADDA = (
    "آخر", "آثار", "آتي", "آتية", "آلات", "آمن", "آجال", "آجل",
    "منشآت", "مآل", "آية", "القرآن",
)

def _fix_token(m: re.Match) -> str:
    w = m.group(0)
    if any(stem in w for stem in REAL_ALEF_MADDA):
        return w
    return w.replace("آ", "ك")

def clean_arabic(text: str) -> str:
    if not text:
        return text
    legacy_font = bool(PRESENTATION_FORMS.search(text))  # قبل الـ NFKC
    text = unicodedata.normalize("NFKC", text)
    text = BIDI_MARKS.sub("", text)
    if legacy_font:
        text = ALEF_MADDA_TOKEN.sub(_fix_token, text)
    return text