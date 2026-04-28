from __future__ import annotations

from collections.abc import Mapping

from src.bot import enums as bot_enums


def _clean_brief_value(value: object) -> str:
    cleaned = str(value or "").strip()
    return cleaned if cleaned else "Не указано"


def _clip_preview(value: object, limit: int = 180) -> str:
    normalized = " ".join(str(value or "").split())
    if len(normalized) > limit:
        return f"{normalized[:limit - 3]}..."
    return normalized


def _format_selected_personages(personages: list[Mapping[str, object]] | None) -> str:
    if not personages:
        return "Не выбрано"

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
                    f"voice: {_clean_brief_value(personage.get('voice_style'))}",
                    f"boundaries: {_clean_brief_value(personage.get('boundaries'))}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_reference_notes(state_data: dict[str, object]) -> str:
    reference_images = state_data.get("veo_reference_images") or []
    if not reference_images:
        return "Не добавлены"

    lines: list[str] = []
    for index, reference in enumerate(reference_images, start=1):
        instruction = getattr(reference, "instruction", None)
        reference_type = getattr(getattr(reference, "reference_type", None), "value", None) or getattr(reference, "reference_type", None)
        kind = "style" if str(reference_type or "").strip() == "style" else "asset"
        lines.append(f"{index}. {kind}: {_clip_preview(instruction, limit=180)}")
    return "\n".join(lines)


def build_production_brief_prompt(state_data: dict[str, object]) -> str:
    return f"""
Ты — AI-сценарист и creative strategist для Telegram-first SMM production studio.

На основе брифа ниже создай production-ready документ для коммерческого AI-видео. Документ должен быть полезен для Veo3.

=== SMM БРИФ ===
1. Цель:
{_clean_brief_value(state_data.get("goal"))}

2. Аудитория:
{_clean_brief_value(state_data.get("audience"))}

3. Главный герой:
{_clean_brief_value(state_data.get("main_hero"))}

4. Главная идея ролика:
{_clean_brief_value(state_data.get("main_idea"))}

5. Платформа / формат:
{_clean_brief_value(state_data.get("platform"))}

6. Длительность:
{_clean_brief_value(state_data.get("duration"))}

7. Продукт / оффер:
{_clean_brief_value(state_data.get("offer"))}

8. CTA:
{_clean_brief_value(state_data.get("cta"))}

9. Hook angle:
{_clean_brief_value(state_data.get("hook_angle"))}

10. Tone / style:
{_clean_brief_value(state_data.get("tone_style"))}

11. Что обязательно показать:
{_clean_brief_value(state_data.get("must_show"))}

12. Чего избегать:
{_clean_brief_value(state_data.get("must_avoid"))}

13. Сохранённые персонажи:
{_format_selected_personages(state_data.get(bot_enums.SELECTED_PERSONAGES_KEY))}

14. Визуальные референсы:
{format_reference_notes(state_data)}

=== ЧТО НУЖНО ===
Сделай один цельный production-ready документ:
- краткий коммерческий бриф;
- сильную концепцию;
- шотлист;
- generator-ready prompts;
- постпродакшн заметки;
- безопасные допущения для AI-видеогенерации.

ВАЖНО:
- Сохраняй safe commercial framing.
- Если тема рискованная, смягчай её до Veo-friendly формы без потери коммерческого смысла.
- Пиши конкретно и практично.
""".strip()


def build_production_brief_rewrite_prompt(
    state_data: dict[str, object],
    *,
    current_document: str,
    rewrite_feedback: str,
) -> str:
    trimmed_document = str(current_document or "").strip()[:12000].rstrip()
    trimmed_feedback = str(rewrite_feedback or "").strip()
    return f"""
Ты переписываешь уже готовый production-ready документ для коммерческого AI-видео.

Ниже текущий SMM-бриф, текущая версия production-документа и правки пользователя.
Верни полностью обновлённый production-ready документ для Veo3.

=== SMM БРИФ ===
1. Цель:
{_clean_brief_value(state_data.get("goal"))}

2. Аудитория:
{_clean_brief_value(state_data.get("audience"))}

3. Главный герой:
{_clean_brief_value(state_data.get("main_hero"))}

4. Главная идея ролика:
{_clean_brief_value(state_data.get("main_idea"))}

5. Платформа / формат:
{_clean_brief_value(state_data.get("platform"))}

6. Длительность:
{_clean_brief_value(state_data.get("duration"))}

7. Продукт / оффер:
{_clean_brief_value(state_data.get("offer"))}

8. CTA:
{_clean_brief_value(state_data.get("cta"))}

9. Hook angle:
{_clean_brief_value(state_data.get("hook_angle"))}

10. Tone / style:
{_clean_brief_value(state_data.get("tone_style"))}

11. Что обязательно показать:
{_clean_brief_value(state_data.get("must_show"))}

12. Чего избегать:
{_clean_brief_value(state_data.get("must_avoid"))}

13. Сохранённые персонажи:
{_format_selected_personages(state_data.get(bot_enums.SELECTED_PERSONAGES_KEY))}

14. Визуальные референсы:
{format_reference_notes(state_data)}

=== ТЕКУЩИЙ ДОКУМЕНТ ===
{trimmed_document or "Не указано"}

=== ПРАВКИ ПОЛЬЗОВАТЕЛЯ ===
{trimmed_feedback or "Не указано"}

=== ЧТО НУЖНО ===
Верни один цельный production-ready документ:
- краткий коммерческий бриф;
- сильную концепцию;
- шотлист;
- generator-ready prompts;
- постпродакшн заметки;
- безопасные допущения для AI-видеогенерации.

ВАЖНО:
- Верни уже переписанный финальный документ целиком.
- Не пиши отдельное объяснение изменений.
- Сохраняй safe commercial framing и Veo-friendly формулировки.
""".strip()
