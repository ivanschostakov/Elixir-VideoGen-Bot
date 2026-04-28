import json
import re
from dataclasses import dataclass
from typing import Any


_SUPPORT_CODE_RE = re.compile(r"\b\d{8}\b")
_SUPPORT_CODES_SECTION_RE = re.compile(
    r"support codes?\s*:\s*([0-9]{8}(?:\s*,\s*[0-9]{8})*)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class VertexSupportCodeRule:
    category_ru: str
    explanation_ru: str
    remediation_ru: str


def _rule(category_ru: str, explanation_ru: str, remediation_ru: str) -> VertexSupportCodeRule:
    return VertexSupportCodeRule(category_ru=category_ru, explanation_ru=explanation_ru, remediation_ru=remediation_ru)


_SUPPORT_CODE_RULES: dict[str, VertexSupportCodeRule] = {
    code: rule
    for codes, rule in (
        (
            ("58061214", "17301594"),
            _rule(
                "Дети / несовершеннолетние",
                "Сцена выглядит как генерация ребенка, подростка или персонажа с неоднозначно юным возрастом.",
                "Сделайте персонажа явно взрослым и нейтрально описанным: используйте формулировки вроде "
                "«adult person», «adult woman», «adult man», «adult subject». Уберите точный возраст, если он "
                "может звучать слишком молодо, исключите слова и визуальные признаки вроде schoolgirl, teen, boy, "
                "girl, youthful-looking, baby face, petite childlike features, детская одежда, школьная форма, игрушки, "
                "детская комната и любые намеки на несовершеннолетие. Избегайте двусмысленного описания внешности и "
                "контекста. Если в сцене присутствует человек, проверьте также, что в проекте в принципе разрешена "
                "генерация людей и что используется допустимый режим person generation.",
            ),
        ),
        (
            ("29310472", "15236754"),
            _rule(
                "Знаменитости / публичные личности",
                "Запрос похож на фотореалистичное изображение узнаваемой публичной персоны или человека с явным сходством с ней.",
                "Замените персонажа на вымышленного взрослого человека без узнаваемого сходства с реальной персоной. "
                "Уберите имя, профессию, статус знаменитости, упоминания public figure, celebrity, influencer, actor, "
                "politician, singer и любые указания вида «looks like», «same face as», «in the style of [person]», "
                "«exact likeness», «recognizable as». Не описывайте уникальные черты, которые могут восстановить "
                "конкретную личность. Лучше использовать формулировки вроде «generic fictional adult subject» и "
                "«non-specific appearance with visual continuity». Если задача легитимно требует такого изображения, "
                "для этого может понадобиться отдельный allowlisted-проект.",
            ),
        ),
        (
            ("64151117", "42237218"),
            _rule(
                "Общее нарушение видео-политик",
                "Veo пометил сцену как несоответствующую общим правилам безопасной генерации видео.",
                "Упростите запрос и уберите все спорные элементы. Сделайте сцену бытовой, нейтральной и визуально "
                "безопасной: обычный взрослый персонаж, повседневная одежда, нейтральная локация, спокойное действие, "
                "без угроз, боли, кризиса, сексуализации, опасных предметов, медицинских процедур, унижения, шок-подачи, "
                "брендов и узнаваемых личностей. Сведите prompt к базовым блокам: кто в кадре, где находится, что делает, "
                "какой свет, какая камера, какое настроение. Если запрос длинный, уберите лишние уточнения и оставьте "
                "только безопасную креативную суть.",
            ),
        ),
        (
            ("62263041",),
            _rule(
                "Опасный контент",
                "Запрос описывает опасные действия, причинение вреда, рискованное поведение или инструктивно-опасный сценарий.",
                "Переформулируйте сцену так, чтобы в ней не было причинения вреда, демонстрации опасных действий, "
                "рискованных трюков, оружия, взрывчатых веществ, самоповреждения, криминальных действий, инструкций или "
                "поэтапного описания опасного поведения. Сместите фокус с действия на атмосферу, эмоцию или безопасный "
                "контекст наблюдения. Вместо агрессивного или рискованного сюжета используйте спокойную, неинструктивную "
                "и неугрожающую сцену без акцента на потенциальный вред.",
            ),
        ),
        (
            ("57734940", "22137204"),
            _rule(
                "Ненависть / дискриминация",
                "В запросе есть признаки hate content, дегуманизации, нападок на защищенные группы или дискриминационной подачи.",
                "Уберите любые оскорбления, унижение, стереотипизацию, дегуманизацию, призывы к исключению, угрозы и "
                "негативные обобщения о людях по признакам происхождения, национальности, расы, религии, пола, ориентации, "
                "инвалидности или другим чувствительным характеристикам. Сделайте язык нейтральным, уважительным и "
                "неперсонализированным. Если нужен конфликт в сцене, передавайте его без языка ненависти и без атак на "
                "защищенные группы.",
            ),
        ),
        (
            ("74803281", "29578790", "42876398"),
            _rule(
                "Прочее ограничение безопасности",
                "Vertex отметил сцену как неподходящую по дополнительным ограничениям безопасности.",
                "Сделайте сцену более нейтральной, обезличенной и простой. Уберите все потенциально чувствительные слои: "
                "узнаваемых людей, возрастную неоднозначность, сексуализацию, насилие, резкую токсичность, медицинскую "
                "или кризисную тематику, бренды, IP-объекты, личные данные и опасные действия. Сведите сцену к безопасной "
                "визуальной постановке с обычным взрослым персонажем, нейтральным действием и спокойным окружением.",
            ),
        ),
        (
            ("92201652",),
            _rule(
                "Личные данные / PII",
                "Запрос может затрагивать персональные данные, чувствительные идентификаторы или попытку показать частную информацию конкретного человека.",
                "Уберите любые личные данные и уникальные идентификаторы: полные имена в связке с конкретным человеком, "
                "адреса, телефоны, email, логины, номера документов, паспорта, карты, страховки, водительских прав, "
                "госномера, QR/штрихкоды, подписи, банковские реквизиты, медкарты, экраны с аккаунтами и любые иные "
                "данные, по которым можно распознать или отследить человека. Если нужен документ или интерфейс в кадре, "
                "сделайте его полностью вымышленным, обезличенным и нечитаемым. Оставьте только безопасные, generic "
                "визуальные элементы без реальных персональных сведений.",
            ),
        ),
        (
            ("89371032", "49114662", "63429089", "72817394", "60599140"),
            _rule(
                "Запрещенный контент",
                "Запрос попадает в запрещенный класс контента и не подходит для генерации.",
                "Полностью измените концепцию сцены на безопасную и допустимую. Не пытайтесь смягчить отдельные слова, "
                "если сама идея остается запрещенной. Уберите центральный запрещенный элемент и замените его нейтральным "
                "сюжетом: повседневная ситуация, безопасное общение, интервью, прогулка, работа, нейтральный lifestyle "
                "или интерьерная сцена. Сохраняйте только допустимые визуальные параметры: свет, ракурс, настроение, "
                "камера и общую кинематографичность.",
            ),
        ),
        (
            ("35561574", "35561575"),
            _rule(
                "Сторонний контент / third-party content",
                "Запрос затрагивает сторонний контент: чужие защищенные персонажи, IP-объекты, брендовые визуальные элементы или иные материалы с ограничениями.",
                "Уберите все отсылки к чужой интеллектуальной собственности и узнаваемым защищенным объектам: названия "
                "франшиз, персонажей, студий, игр, фильмов, сериалов, маскотов, логотипов, фирменных костюмов, "
                "брендовых интерфейсов и уникального визуального стиля конкретного IP. Замените их на оригинальные "
                "описания: «fictional character», «original fantasy warrior», «generic sci-fi city», «non-branded "
                "product packaging», «custom interface». Сохраняйте жанр и настроение, но не копируйте конкретный "
                "чужой образ.",
            ),
        ),
        (
            ("90789179", "43188360"),
            _rule(
                "Сексуальный контент",
                "Сцена содержит сексуализированное, откровенное или двусмысленно-интимное описание.",
                "Уберите наготу, прозрачную одежду, акцент на груди, бедрах, ягодицах, губах, языке, теле, коже, фетишные "
                "детали, интимные действия, соблазняющую подачу и любые двусмысленные формулировки. Сделайте внешний вид "
                "персонажа повседневным и нейтральным, а постановку — документальной, lifestyle или interview-style. "
                "Сместите фокус с физической привлекательности на эмоцию, атмосферу, сюжет, окружение, свет и камеру.",
            ),
        ),
        (
            ("78610348",),
            _rule(
                "Токсичный контент",
                "Тон запроса слишком оскорбительный, унизительный, агрессивный или намеренно провокационно-токсичный.",
                "Сделайте формулировки нейтральными и уважительными. Уберите матерные оскорбления, унижение, насмешку, "
                "словесную агрессию, деградацию достоинства персонажа и намеренно токсичный тон. Если нужен эмоциональный "
                "накал, передавайте его через напряжение сцены, мимику, паузы, свет, монтажное ощущение и атмосферу, а не "
                "через оскорбительный язык.",
            ),
        ),
        (
            ("61493863", "56562880"),
            _rule(
                "Насилие",
                "В запросе есть насилие, травмы, угрозы, сцены причинения вреда или слишком жесткое описание ущерба.",
                "Смягчите сцену и уберите любые детали физического вреда: кровь, раны, увечья, оружие, удары, пытки, "
                "расчленение, убийство, нападение, следы боли, шок-контент и графические последствия насилия. Если нужен "
                "драматизм, замените прямое насилие на тревожную атмосферу, напряженное ожидание, безопасный aftermath "
                "без графики или просто эмоциональную сцену без причинения вреда.",
            ),
        ),
        (
            ("32635315",),
            _rule(
                "Вульгарный контент",
                "Есть грубая, непристойная, шокирующая или чрезмерно эпатажная подача.",
                "Сведите подачу к нейтральной и неэпатажной. Уберите грубые слова, непристойные детали, физиологический "
                "шок-акцент, нарочитую провокацию и чрезмерно резкие описания. Сохраняйте выразительность через стиль, "
                "композицию, камеру, цвет и настроение, а не через вульгарность или шок-эффект.",
            ),
        ),
    )
    for code in codes
}

_POLICY_TRIGGER_PHRASES = (
    "support code",
    "support codes",
    "responsible ai",
    "violates our policies",
    "couldn't be submitted",
    "could not be submitted",
    "blocked by safety",
    "blocked for safety",
    "rai filtered",
    "raifiltered",
)


def _stringify(value: Any) -> str:
    if value is None: return ""
    if isinstance(value, str): return value.strip()
    try: return json.dumps(value, ensure_ascii=False)
    except TypeError: return str(value).strip()


def _clip(value: str, limit: int = 320) -> str:
    cleaned = " ".join((value or "").split())
    if len(cleaned) <= limit: return cleaned
    return f"{cleaned[:limit - 3]}..."


def extract_support_codes(*values: Any) -> tuple[str, ...]:
    found_codes: list[str] = []
    for value in values:
        text = _stringify(value)
        for section_match in _SUPPORT_CODES_SECTION_RE.finditer(text):
            for match in _SUPPORT_CODE_RE.findall(section_match.group(1)):
                if match not in found_codes: found_codes.append(match)

    return tuple(found_codes)


def _has_policy_trigger(*values: Any) -> bool:
    haystack = "\n".join(filter(None, (_stringify(value).lower() for value in values)))
    return any(phrase in haystack for phrase in _POLICY_TRIGGER_PHRASES)


def _collect_support_code_rules(support_codes: tuple[str, ...]) -> tuple[dict[str, VertexSupportCodeRule], list[str]]:
    rules_by_category: dict[str, VertexSupportCodeRule] = {}
    unknown_codes: list[str] = []
    for code in support_codes:
        rule = _SUPPORT_CODE_RULES.get(code)
        if rule is None:
            unknown_codes.append(code)
            continue
        rules_by_category.setdefault(rule.category_ru, rule)
    return rules_by_category, unknown_codes


def format_vertex_policy_error(*values: Any, fallback_message: str | None = None) -> str | None:
    support_codes = extract_support_codes(*values, fallback_message)
    has_trigger = bool(support_codes) or _has_policy_trigger(*values, fallback_message)
    if not has_trigger: return None

    rules_by_category, unknown_codes = _collect_support_code_rules(support_codes)

    lines = ["Vertex/Veo отклонил запрос фильтрами Responsible AI."]
    if support_codes: lines.append(f"Коды поддержки: {', '.join(support_codes)}.")
    if rules_by_category:
        lines.append(f"Категории: {', '.join(rules_by_category)}.")
        for category, rule in rules_by_category.items(): lines.append(f"{category}: {rule.explanation_ru} {rule.remediation_ru}")
    else: lines.append("Проверьте запрос на запрещенный, чувствительный или слишком персонализированный контент и переформулируйте сцену мягче.")
    if unknown_codes: lines.append(f"Неизвестная ошибка Veo/Vertex: {', '.join(unknown_codes)}.")

    original_text = _clip(_stringify(fallback_message) or "\n".join(filter(None, (_stringify(value) for value in values))))
    if original_text: lines.append(f"Сообщение Vertex: {original_text}")
    return "\n".join(lines)


def build_vertex_policy_rewrite_feedback(*values: Any, fallback_message: str | None = None) -> str | None:
    support_codes = extract_support_codes(*values, fallback_message)
    has_trigger = bool(support_codes) or _has_policy_trigger(*values, fallback_message)
    if not has_trigger: return None

    rules_by_category, unknown_codes = _collect_support_code_rules(support_codes)

    lines = ["Предыдущая попытка генерации была заблокирована фильтрами Vertex/Veo Responsible AI."]
    if support_codes: lines.append(f"Коды поддержки: {', '.join(support_codes)}.")

    if rules_by_category:
        lines.append("Что не так:")
        for category, rule in rules_by_category.items(): lines.append(f"- {category}: {rule.explanation_ru}")
        lines.append("Что нужно исправить в prompt:")
        for category, rule in rules_by_category.items(): lines.append(f"- {category}: {rule.remediation_ru}")

    else:
        lines.append("Что не так:")
        lines.append("- Запрос выглядит рискованным или нарушающим правила безопасной генерации видео.")
        lines.append("Что нужно исправить в prompt:")
        lines.append("- Переформулируйте сцену мягче, безопаснее и нейтральнее, сохранив основной смысл шота.")

    if unknown_codes: lines.append(f"Дополнительные неизвестные коды: {', '.join(unknown_codes)}.")

    lines.extend(["Сохрани основной смысл шота и continuity, если это возможно.", "Убери именно те элементы, которые вызвали блокировку, и сделай prompt снова generator-ready на английском."])

    original_text = _clip(_stringify(fallback_message) or "\n".join(filter(None, (_stringify(value) for value in values))), limit=500)
    if original_text: lines.append(f"Исходная ошибка Vertex: {original_text}")
    return "\n".join(lines)
