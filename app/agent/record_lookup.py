"""Which lead or appointment a message is about, decided by code and never by the model.

The model fills in an id even when the user gave only a name, and the made-up number may also appear
in the message as an hour or a date. So an id counts only when the user wrote it as one; a name is
looked up among the records the user may open.
"""

import re
from types import SimpleNamespace
from app.agent.name_sounds import NOT_NAMES, sounds_alike
from app.agent.memory import (
    APPOINTMENT_NUMBER,
    CHOICE_QUESTIONS,
    LEAD_NUMBER,
    RECORD_MARK,
    ConversationTurn,
    Resolution,
    describe_for_planner,
)

LEAD_TOOLS = {
    "mark_lead_contacted",
    "qualify_lead",
    "disqualify_lead",
    "assign_lead",
    "auto_assign_lead",
    "schedule_appointment",
    "prepare_lead_email",
    "convert_lead_to_opportunity",
}
PAST_APPOINTMENT_TOOLS = {
    "complete_appointment",
    "mark_no_show",
}
APPOINTMENT_TOOLS = {
    "update_appointment",
    "cancel_appointment",
} | PAST_APPOINTMENT_TOOLS
MAX_CHOICES = 10

MONTHS = r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|يناير|فبراير|مارس|[أا]بريل|مايو|يونيو|يوليو|[أا]غسطس|سبتمبر|[أا]كتوبر|نوفمبر|ديسمبر"
CLOCK = r"[ap]\.?m\b|o'?clock|صباح|الصبح|مساء|العصر|الضهر|الظهر|المغرب|العشا|بالليل|بليل|الفجر"
UNITS = (
    CLOCK
    + r"|(?:min(?:ute)?|hour|hr|day|week|month)s?\b|دقيق|دقا[يئ]ق|ساع|[أا]?يام|يوم|[أا]سبوع|[أا]سابيع|شهر|شهور"
)
# Hours, dates and lengths of time. Their numbers are not ids.
TIMES = re.compile(
    "|".join(
        (
            r"\d{4}-\d{1,2}-\d{1,2}(?:[t ]\d{1,2}:\d\d\S*)?",
            r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}",
            r"\d{1,2}/\d{1,2}",
            r"\d{1,2}:\d\d",
            r"(?:\bfrom|\bbetween|\bمن)\s*\d{1,2}\s*(?:to|and|till|until|-|–|لـ?|[إا]لى|لحد|و)\s*\d{1,2}(?!\d)",
            r"(?:\bat|\buntil|\btill|الساع[ةه]|\bيوم|\bday)\s*\d{1,2}(?!\d)",
            rf"(?:{MONTHS})\s*\d{{1,2}}(?!\d)",
            rf"\d+(?:st|nd|rd|th)?\s*(?:of\s+)?(?:{MONTHS})",
            rf"\d+\s*(?:{UNITS})",
        )
    ),
    re.IGNORECASE,
)


def without_times(
    text: str,
) -> str:
    return TIMES.sub(" ", text)


def written_ids(
    key: str,
    text: str,
) -> set[int]:
    """Ids written as such: "lead 5", "العميل رقم 5". "Appointment 5 pm" is an hour, and "appointment 5 March" a day."""
    times = [match.span() for match in TIMES.finditer(text)]
    found = set()
    for match in (LEAD_NUMBER if key == "lead_id" else APPOINTMENT_NUMBER).finditer(
        text
    ):
        plain = key == "appointment_id" and not re.search(
            r"رقم|#|number|no\b|id\b", match.group(0), re.IGNORECASE
        )
        if re.match(
            rf"\d|:\d\d|\s*(?:{CLOCK})", text[match.end() :], re.IGNORECASE
        ) or (plain and any(start <= match.start(1) < end for start, end in times)):
            continue
        found.add(int(match.group(1)))
    return found


def bare_numbers(
    text: str,
) -> set[int]:
    """Numbers that are neither a time nor said to be another record, as in "qualify 5"."""
    rest = LEAD_NUMBER.sub(" ", APPOINTMENT_NUMBER.sub(" ", without_times(text)))
    return {
        int(number) for number in re.findall(r"(?<![\w.])\d{1,9}(?![\w.]*\d)", rest)
    }


def words_of(
    text: str,
) -> list[str]:
    """Words in one spelling: case, Arabic vowel marks and the letters people write in several ways do not count."""
    text = re.sub(r"[\u064b-\u0652\u0640]", "", text.casefold())
    return re.findall(r"\w+", text.translate(str.maketrans("أإآىة", "ااايه")))


def _same_word(
    written: str,
    name: str,
) -> bool:
    # A joined letter: "لمنى" (to Mona), "ومنى" (and Mona).
    return written == name or (
        written[:1]
        in (
            "ل",
            "و",
            "ب",
            "ف",
        )
        and written[1:] == name
    )


def _same_sound(
    written: str,
    name: str,
    closeness: float = 0.5,
    least: int = 1,
) -> bool:
    """The same name in the other alphabet, with or without a joined letter: "لجريس" (to Grace)."""
    return written not in NOT_NAMES and any(
        sounds_alike(word, name, closeness, least)
        for word in (
            {written, written[1:]}
            if written[:1]
            in (
                "ل",
                "و",
                "ب",
                "ف",
            )
            and len(written) > 2
            else {written}
        )
    )


def _either(
    written: str,
    name: str,
) -> bool:
    return _same_word(written, name) or _same_sound(written, name)


def match_names(
    text: str,
    rows: list,
    leave_out: str = "",
) -> tuple[list, bool]:
    """The rows whose full_name the text gives, and whether it gives the whole name. Otherwise those sharing most of it."""
    ignored = words_of(leave_out)
    words = [
        word
        for word in words_of(text)
        if not any(_either(word, part) for part in ignored)
    ]
    names = [(row, words_of(row.full_name)) for row in rows]
    for same in (
        _same_word,
        _either,
    ):
        # One word that only sounds like a name is not enough for a whole name.
        whole = [
            (row, name)
            for row, name in names
            if len(name) > (same is _either)
            and any(
                all(map(same, words[start : start + len(name)], name))
                for start in range(len(words) - len(name) + 1)
            )
        ]
        if whole:
            break
    if whole:
        # "Sara Ali Hassan" is not also "Sara Ali".
        return [
            row
            for row, name in whole
            if not any(
                len(other) > len(name) and " ".join(name) in " ".join(other)
                for _, other in whole
            )
        ], True
    shared = [
        (
            row,
            sum(
                len(part) > 2
                and any(
                    _same_word(word, part)
                    or _same_sound(word, part, closeness=0.6, least=2)
                    for word in words
                )
                for part in name
            ),
        )
        for row, name in names
    ]
    most = max((count for _, count in shared), default=0)
    return ([row for row, count in shared if count == most] if most else []), False


def match_search(
    search: str,
    rows: list,
) -> list:
    """For a search that found nothing: leads whose name or company has every word of it, in either alphabet."""
    words = [word for word in words_of(search) if word not in NOT_NAMES]
    return [
        row
        for row in rows
        if words
        and all(
            any(
                _either(word, part)
                for part in words_of(f"{row.full_name} {row.company_name or ''}")
            )
            for word in words
        )
    ]


def lead_record(
    row,
) -> str:
    """Written like the records of the conversation memory, so a later "the second one" finds it."""
    clean = lambda value: " ".join(str(value).replace(",", " ").split())
    return ", ".join(
        f"{key}={clean(value)}"
        for key, value in (
            ("lead_id", row.id),
            ("full_name", row.full_name),
            ("company_name", row.company_name),
            ("status", row.status.value),
        )
        if value
    )


ORDINALS = {
    "first": 0,
    "1st": 0,
    "الاول": 0,
    "اول": 0,
    "الاولي": 0,
    "الاولاني": 0,
    "second": 1,
    "2nd": 1,
    "التاني": 1,
    "تاني": 1,
    "الثاني": 1,
    "التانيه": 1,
    "third": 2,
    "3rd": 2,
    "التالت": 2,
    "الثالث": 2,
    "التالته": 2,
    "last": -1,
    "الاخير": -1,
    "اخر": -1,
    "الاخيره": -1,
}
FILLERS = set(
    "the one lead client appointment number no id it is its i mean please with for of رقم العميل عميل العميله الميعاد ميعاد هو هي واحد واحده ده دي قصدي اقصد بتاع مع".split()
)


def picked_choice(
    message: str,
    history: list[ConversationTurn],
) -> Resolution | None:
    """ "The first one", "2" or a name, right after "Which one do you mean?", completes the request that led to the question."""
    if not history or not history[-1].assistant.startswith(CHOICE_QUESTIONS):
        return None
    lines = [line.split(") ", 1)[-1] for line in history[-1].references.splitlines()]
    words = [word for word in words_of(message) if word not in FILLERS]
    if not words:
        return None
    rows = []
    for line in lines:
        fields = dict(part.split("=", 1) for part in line.split(", ") if "=" in part)
        rows.append(
            SimpleNamespace(
                line=line,
                id=fields.get("appointment_id") or fields.get("lead_id"),
                full_name=fields.get("full_name") or fields.get("lead_name") or "",
            )
        )
    if len(words) == 1 and words[0] in ORDINALS:
        picked = rows[ORDINALS[words[0]] :][:1]
    elif len(words) == 1 and words[0].isdecimal():
        # Either the number in the list or the record's own number; when they differ, ask again.
        picked = [
            row
            for place, row in enumerate(rows, start=1)
            if words[0] in (str(place), row.id)
        ]
    else:
        named, _ = match_names(" ".join(words), rows)
        picked = [
            row
            for row in named
            if all(
                any(_either(word, part) for part in words_of(row.full_name))
                for word in words
            )
        ]
    if len(picked) != 1:
        return None
    return Resolution(
        text=f"{history[-1].user}{RECORD_MARK}{describe_for_planner(picked[0].line)}]"
    )


def only_of(
    search: str,
    name: str,
) -> bool:
    """Whether every word of the search belongs to this name, so that it adds nothing to it."""
    return all(
        any(_either(word, part) for part in words_of(name)) for word in words_of(search)
    )


def which_employee_text(
    names: list[str],
    arabic: bool,
) -> str:
    return (
        "تقصد أنهي موظف؟ اكتب اسمه بالكامل: "
        if arabic
        else "Which employee do you mean? Write the full name: "
    ) + ("، " if arabic else ", ").join(names)


def not_found_text(
    kind: str,
    arabic: bool,
    name: str = "",
) -> str:
    if kind == "no_appointment":
        return (
            f"مالقيتش ميعاد ينفع معاه الطلب ده لـ {name}، وما اتغيّرش أي حاجة. اكتب رقم الميعاد لو تعرفه."
            if arabic
            else f"I found no appointment for {name} that fits this request, and nothing was changed. Give the appointment number if you know it."
        )
    if kind == "appointment_id":
        return (
            "مش عارف تقصد أنهي ميعاد، وما اتغيّرش أي حاجة. اكتب اسم العميل زي ما هو متسجّل، أو رقم الميعاد."
            if arabic
            else "I do not know which appointment you mean, and nothing was changed. Write the client's name as it is saved, or the appointment number."
        )
    return (
        "مش عارف تقصد أنهي عميل، وما اتغيّرش أي حاجة. اكتب اسمه زي ما هو متسجّل، أو رقمه."
        if arabic
        else "I do not know which lead you mean, and nothing was changed. Write the name as it is saved, or the lead number."
    )
