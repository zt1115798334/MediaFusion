import re
import unicodedata

NOISE_TOKEN = re.compile(
    r"(?:国语|粤语|中字|中文字幕|双语|内嵌|外挂|高清|超清|蓝光|修复版|未删减|完整版|"
    r"导演剪辑版|加长版|重制版|BD|BluRay|HD|HDR|DV|4K|8K|2160P|1080P|720P|WEB-?DL|REMUX|"
    r"X264|X265|HEVC|AVC|AAC|DTS|AC3)",
    re.IGNORECASE,
)
SEASON_TOKEN = re.compile(r"(?:S\d{1,2}(?:E\d{1,3})?|第[一二三四五六七八九十0-9]+季|Season\s*\d+)",
                          re.IGNORECASE)


def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = re.sub(r"\[[^\]]*\]|\([^)]*\)|（[^）]*）", " ", value)
    return re.sub(r"[^\w]+", "", value, flags=re.UNICODE).strip()


def clean_query_title(value: str) -> str:
    """Strip release-tag noise so a TVBox display name can be used as a TMDB query.

    ``【高清修复版】流浪地球 1080P`` becomes ``流浪地球``. Only tokens that never
    carry meaning inside a title are removed, so ordinary names such as ``战狼2``
    survive untouched.
    """
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"【[^】]*】|\[[^\]]*\]|\([^)]*\)|（[^）]*）", " ", value)
    value = SEASON_TOKEN.sub(" ", value)
    value = NOISE_TOKEN.sub(" ", value)
    value = re.sub(r"[._\-—–·]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" -_|/")
    return value
