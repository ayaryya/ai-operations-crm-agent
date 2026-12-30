"""Recognises a name written in the other alphabet: "جريس كيم" for Grace Kim, "Mona Adel" for "منى عادل".

Arabic leaves out short vowels and both alphabets share out some sounds differently, so the consonants
must agree and the vowels only have to be close. Several names can sound alike: callers must show the
match to the user before anything is changed.
"""

import re
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import product

ARABIC = re.compile(r"[\u0600-\u06ff]")
LATIN = re.compile(r"[a-z]")
VOWELS = "AIU"
ARABIC_SOUNDS = {
    "ا": "A",
    "أ": "A",
    "إ": "A",
    "آ": "A",
    "ع": "A",
    "ى": "A",
    "ة": "A",
    "ء": "",
    "ئ": "I",
    "ؤ": "U",
    "و": "U",
    "ي": "I",
    "ب": "b",
    "پ": "b",
    "ت": "t",
    "ط": "t",
    "ث": "t",
    "ج": "g",
    "چ": "g",
    "غ": "g",
    "ح": "h",
    "ه": "h",
    "خ": "k",
    "ق": "k",
    "ك": "k",
    "گ": "g",
    "د": "d",
    "ض": "d",
    "ذ": "d",
    "ز": "s",
    "ظ": "s",
    "س": "s",
    "ص": "s",
    "ش": "s",
    "ر": "r",
    "ف": "f",
    "ڤ": "f",
    "ل": "l",
    "م": "m",
    "ن": "n",
}
LATIN_SOUNDS = {
    "a": "A",
    "e": "I",
    "i": "I",
    "y": "I",
    "o": "U",
    "u": "U",
    "w": "U",
    "b": "b",
    "p": "b",
    "c": "k",
    "d": "d",
    "f": "f",
    "v": "f",
    "g": "g",
    "j": "g",
    "h": "h",
    "k": "k",
    "q": "k",
    "l": "l",
    "m": "m",
    "n": "n",
    "r": "r",
    "s": "s",
    "z": "s",
    "t": "t",
    "x": "ks",
}
# Spellings with one sound, or silent letters, longest first.
LATIN_GROUPS = (
    (r"^wr", "r"),
    (r"^kn", "n"),
    (r"^x", "s"),
    (r"ght", "t"),
    (r"sch|sh", "s"),
    (r"ph", "f"),
    (r"kh|ck", "k"),
    (r"gh", "g"),
    (r"dg", "g"),
    (r"th", "t"),
    (r"c(?=[eiy])", "s"),
)

# Everyday words of a request that can sound like a name: "بكرة" (tomorrow) and Baker.
NOT_NAMES = set(
    """
احجز احجزي ميعاد معاد موعد مواعيد الميعاد المواعيد مع بكره بكرا غدا النهارده اليوم بعد قبل الساعه ساعه يوم لمده دقيقه دقايق نص ربع عميل عملاء العميل العملاء العميله زبون سجل اني ان انه انها كلمت كلمته كلمتها
اتكلمت اتواصلت تواصلت اهل استبعد عين وزع لموظف موظف الموظف ابعت ابعتي اكتب اكتبي ايميل الايميل رساله جهز جهزي مسوده الغي الغاء انقل غير خلي حول لصفقه صفقه الصفقه رقم من الي على عن في فين مين ايه هات وريني اعرض
دور دورلي بيانات الصبح العصر الضهر الظهر المغرب العشا بالليل مساء صباح اسم اسمه اسمها شركه الشركه بتاع بتاعه بتاعت خليه خليها خليهم انقله انقلها الغيه الغيها احجزله احجزلها اكتبله اكتبلها ابعتله ابعتلها قوله قولها ده دي هو هي كل عايز عاوز ممكن لو سمحت شكرا تم خلص جه ماجاش ماحضرش مؤهل جديد
السبت الاحد الاثنين الاتنين الثلاثاء التلات الاربعاء الاربع الخميس الجمعه
book mark show find list send write email draft cancel move assign qualify disqualify convert contact contacted appointment meeting call lead leads client customer with for from the and to at on in as of
tomorrow today morning evening afternoon noon hour hours minute minutes day days week next please his her him them named called company number did not come done deal
monday tuesday wednesday thursday friday saturday sunday
""".split()
)


@lru_cache(maxsize=20000)
def _sounds(
    word: str,
) -> tuple[str, ...]:
    """How the word may sound: vowels as A, I or U, and one letter for consonants the other alphabet does not tell apart."""
    if ARABIC.search(word):
        found = ["".join(ARABIC_SOUNDS.get(letter, "") for letter in word)]
    else:
        spellings = {word}
        if "ch" in word:
            spellings = {
                word.replace("ch", sound)
                for sound in (
                    "sh",
                    "k",
                    "tsh",
                )
            }
        found = []
        for spelling in sorted(spellings):
            for pattern, sound in LATIN_GROUPS:
                spelling = re.sub(pattern, sound, spelling)
            found.append("".join(LATIN_SOUNDS.get(letter, "") for letter in spelling))
    return tuple(
        re.sub(
            r"(.)\1+",
            r"\1",
            re.sub(r"(?<=.)h$", "A" if ARABIC.search(word) else "", sound),
        )
        for sound in found
    )


def _consonants(
    sound: str,
) -> str:
    # An h is often silent (John) or dropped, so it only counts as a small difference.
    return re.sub(r"(.)\1+", r"\1", re.sub(rf"[{VOWELS}h]", "", sound))


def sounds_alike(
    first: str,
    second: str,
    closeness: float = 0.5,
    least: int = 1,
) -> bool:
    """Whether two words in different alphabets can be the same name. "least" is how many consonants it needs."""
    if bool(ARABIC.search(first)) == bool(ARABIC.search(second)) or not (
        LATIN.search(first) or LATIN.search(second)
    ):
        return False
    return any(
        _consonants(one) == _consonants(other)
        and len(_consonants(one)) >= least
        and (one[:1] in VOWELS + "h") == (other[:1] in VOWELS + "h")
        and SequenceMatcher(None, one, other, autojunk=False).ratio() >= closeness
        for one, other in product(_sounds(first), _sounds(second))
        if one and other
    )
