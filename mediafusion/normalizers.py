import re
import unicodedata

def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = re.sub(r"\[[^\]]*\]|\([^)]*\)|（[^）]*）", " ", value)
    return re.sub(r"[^\w]+", "", value, flags=re.UNICODE).strip()
