"""İsim karşılaştırma yardımcıları (Türkçe karakterler dahil)."""
import re
import unicodedata

_MAP = str.maketrans({"ı": "i", "İ": "i", "ł": "l", "Ł": "l", "ø": "o", "Ø": "o", "đ": "d", "Đ": "d", "ß": "ss", "æ": "ae", "Æ": "ae"})


def fold(s):
    s = unicodedata.normalize("NFKD", (s or "").translate(_MAP))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def tokens(name):
    """'Güçlü, A. D.' ve 'A.D. Güçlü' -> ('a', 'd', 'guclu')"""
    name = name or ""
    if name.count(",") == 1:
        last, first = name.split(",")
        name = first + " " + last
    return tuple(t for t in re.split(r"[^a-z0-9]+", re.sub(r"['’`]", "", fold(name))) if t and t not in ("jr", "sr"))


def key(name):
    return " ".join(tokens(name))


def _tok(a, b):
    return a == b or (len(a) == 1 and b.startswith(a)) or (len(b) == 1 and a.startswith(b))


def _given_ok(short, long_):
    i = 0
    for t in long_:
        if i < len(short) and _tok(short[i], t):
            i += 1
    return i == len(short)


def compatible(a, b):
    """İki isim aynı kişiye ait olabilir mi? Soyadı aynı, adlar sırayla uyumlu olmalı."""
    a, b = (tokens(x) if isinstance(x, str) else x for x in (a, b))
    if len(a) < 2 or len(b) < 2 or a[-1] != b[-1]:
        return False
    ga, gb = a[:-1], b[:-1]
    if len(ga) > len(gb):
        ga, gb = gb, ga
    return _given_ok(ga, gb)


def has_full_given(name):
    t = tokens(name) if isinstance(name, str) else name
    return len(t) >= 2 and any(len(x) > 1 for x in t[:-1])
