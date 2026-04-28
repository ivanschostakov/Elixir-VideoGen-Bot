from collections.abc import Mapping


def _clean_brief_value(value: str | None) -> str:
    value = (value or "").strip()
    return value if value else "Не указано"


def _format_selected_personages(personages: list[Mapping[str, str]] | None) -> str:
    if not personages: return "Не выбрано"

    blocks: list[str] = []
    for index, personage in enumerate(personages, start=1):
        blocks.append(
            "\n".join(
                [
                    f"Персонаж {index}:",
                    f"name: {_clean_brief_value(personage.get('name'))}",
                    f"role: {_clean_brief_value(personage.get('role'))}",
                    f"appearance: {_clean_brief_value(personage.get('appearance'))}",
                    f"clothing: {_clean_brief_value(personage.get('clothing'))}",
                    f"age marker: {_clean_brief_value(personage.get('age_marker'))}",
                    f"personality: {_clean_brief_value(personage.get('personality'))}",
                    f"voice: {_clean_brief_value(personage.get('voice_style'))}",
                    f"backstory: {_clean_brief_value(personage.get('backstory'))}",
                    f"motivation: {_clean_brief_value(personage.get('motivation'))}",
                    f"habits: {_clean_brief_value(personage.get('habits'))}",
                    f"gestures: {_clean_brief_value(personage.get('signature_gestures'))}",
                    f"props: {_clean_brief_value(personage.get('props'))}",
                    f"relationships: {_clean_brief_value(personage.get('relationships'))}",
                    f"boundaries: {_clean_brief_value(personage.get('boundaries'))}",
                ]
            )
        )
    return "\n\n".join(blocks)


def build_script_prompt(state_data: dict[str, object]) -> str:
    return f"""
Ты — AI-сценарист и режиссёр-препродакшн ассистент.

Ниже — бриф от пользователя. На его основе создай материал, который можно использовать для генерации видео в Veo 3.1 или другом совместимом AI-видеогенераторе.

ОБЯЗАТЕЛЬНО:
- Сделай результат совместимым с Vertex AI / Veo Responsible AI guidelines.
- Избегай несовершеннолетних, знаменитостей и public figures, брендов и логотипов, опасных или инструктивных действий, крови, уколов с проколом кожи, sexualized imagery, violence, personal data и шок-контента.
- Для health / peptide / wellness темы используй safe commercial framing: adult fictional subjects, non-branded packaging, clean lab-safe handling, wellness routines, abstract scientific visuals.
- Не придумывай медицинские обещания, дозировки, терапевтические гарантии или risky medical details.

=== БРИФ ПОЛЬЗОВАТЕЛЯ ===
1. О чем ролик:
{_clean_brief_value(state_data.get("topic"))}

2. Формат:
{_clean_brief_value(state_data.get("format"))}

3. Длительность ролика:
{_clean_brief_value(state_data.get("duration"))}

4. Стиль / настроение:
{_clean_brief_value(state_data.get("mood"))}

5. Что обязательно показать:
{_clean_brief_value(state_data.get("must_include"))}

6. Что нельзя:
{_clean_brief_value(state_data.get("must_avoid"))}

7. Сохранённые персонажи:
{_format_selected_personages(state_data.get("selected_personages"))}

8. Дополнительные детали для этого ролика:
{_clean_brief_value(state_data.get("characters"))}

9. Локация / среда:
{_clean_brief_value(state_data.get("location"))}

10. Финальный эффект:
{_clean_brief_value(state_data.get("final_effect"))}

=== ЧТО НУЖНО ВЫДАТЬ ===
Сделай ответ строго в этой структуре:

1) КРАТКИЙ БРИФ
- Что ты понял
- Ключевая цель ролика
- Формат / длительность / стиль
- Допущения (если что-то не указано)

2) КОНЦЕПЦИЯ РОЛИКА
- Короткая идея (1–2 абзаца)
- Почему это сработает под задачу пользователя

3) СТРУКТУРА ПО ШОТАМ
Для каждого шота укажи:
- № шота
- Длительность (в секундах) и таймкоды
- Тип плана (общий / средний / крупный / деталь)
- Что в кадре
- Действие
- Кто и что говорит в кадре (если есть), на каком языке, с какой подачей
- Камера (static / pan / dolly / handheld / etc.)
- Переход к следующему шоту
- Continuity lock (что нельзя менять между шотами)

4) PROMPTS ДЛЯ VEO (ПО ШОТАМ)
Для каждого шота дай отдельный готовый prompt на генерацию:
- Визуальное описание
- Стиль / свет / атмосфера
- Движение камеры
- Что происходит в кадре
- Точная реплика / voice-over / spoken line (если есть) без потери языка, тона и манеры речи
- Ограничения (same character / same outfit / same location, если нужно)
- Safety guardrails (если нужно): adult fictional subject, non-branded packaging, no text in frame, no blood, no injections, no logos

5) NEGATIVE / AVOID (ОБЩИЕ ОГРАНИЧЕНИЯ)
Список того, чего нельзя добавлять/менять в генерации.

ВАЖНО:
- Пиши конкретно и без воды.
- Если пользователь дал точные реплики, сохраняй их дословно: не сокращай, не переводи, не перефразируй и не меняй язык, voice, tone или манеру речи без явной просьбы.
- Не придумывай новые реплики, если пользователь их не задал явно.
- Не пиши литературный сценарий с длинными диалогами, если это не требуется брифом.
- Делай результат практичным: чтобы его можно было сразу отправлять в Veo 3.1.
""".strip()
