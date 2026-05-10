from aiogram.types.inline_keyboard_button import InlineKeyboardButton
from aiogram.types.inline_keyboard_markup import InlineKeyboardMarkup

from config import DATETIME_FORMAT, UFA_TZ
from src.bot import enums as bot_enums


def _screen_button_text(screen) -> str:
    topic = " ".join((screen.topic or "").split()) or "Без названия"
    topic = f"{topic[:37]}..." if len(topic) > 40 else topic
    created_at = screen.created_at.astimezone(UFA_TZ) if getattr(screen.created_at, "tzinfo", None) else screen.created_at
    return f"{topic} • {created_at.strftime(DATETIME_FORMAT)}"


def user_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧍 Персонажи", callback_data="personages:menu")],
        [InlineKeyboardButton(text="🧑🏻‍💻 Сценарии", callback_data="screens:menu")],
        [InlineKeyboardButton(text="🎬 Видео", callback_data="videos:menu")],
    ])


main_menu_button = InlineKeyboardButton(text="🔙 Главное меню", callback_data="main_menu")
main_menu = InlineKeyboardMarkup(inline_keyboard=[[main_menu_button]])
back_to_personages_button = InlineKeyboardButton(text="⬅️ К разделу Персонажи", callback_data="personages:menu")
back_to_screens_button = InlineKeyboardButton(text="⬅️ К разделу Сценарии", callback_data="screens:menu")
back_to_video_source_button = InlineKeyboardButton(text="⬅️ К выбору источника", callback_data="videos:script_source:menu")

personages_root_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="📚 Просмотреть", callback_data="personages:list"), InlineKeyboardButton(text="➕ Создать", callback_data="personages:create:library")],
    [main_menu_button],
])

screens_root_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="📚 Просмотреть", callback_data="screens:list"), InlineKeyboardButton(text="➕ Создать", callback_data="screens:new")],
    [main_menu_button],
])

video_root_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="➕ Новое видео", callback_data="videos:new")],
    [InlineKeyboardButton(text="🕘 История", callback_data="videos:history")],
    [main_menu_button],
])


def video_root_menu_with_resume(run_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ Продолжить незавершённое", callback_data=f"videos:resume:{run_id}")],
        [InlineKeyboardButton(text="➕ Новое видео", callback_data="videos:new")],
        [InlineKeyboardButton(text="🕘 История", callback_data="videos:history")],
        [main_menu_button],
    ])


def video_resume_menu(run_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ Продолжить production", callback_data=f"videos:resume:{run_id}")],
        [InlineKeyboardButton(text="➕ Начать новое видео", callback_data="videos:new")],
        [InlineKeyboardButton(text="🕘 Открыть историю", callback_data="videos:history")],
        [main_menu_button],
    ])

video_script_source_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="📚 Выбрать из существующих", callback_data="videos:script_source:saved")],
    [InlineKeyboardButton(text="📄 Загрузить .txt", callback_data="videos:script_source:upload")],
    [main_menu_button],
])

video_script_menu = InlineKeyboardMarkup(inline_keyboard=[
    [back_to_video_source_button],
    [main_menu_button],
])

video_references_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="➡️ К способу генерации", callback_data="videos:references:next"), InlineKeyboardButton(text="⏭ Без фото", callback_data="videos:references:skip")],
    [InlineKeyboardButton(text="🗑 Удалить все фото", callback_data="videos:clear_refs")],
    [InlineKeyboardButton(text="⬅️ К выбору персонажей", callback_data="videos:personages:menu")],
    [main_menu_button],
])

video_input_menu = video_references_menu

personage_age_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="18-25", callback_data="personages:age:adult_18_25"), InlineKeyboardButton(text="26-40", callback_data="personages:age:adult_26_40"), InlineKeyboardButton(text="40+", callback_data="personages:age:adult_40_plus")],
    [main_menu_button],
])

personage_preview_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✅ Карточка ок, генерировать фото", callback_data="personages:review:generate")],
    [InlineKeyboardButton(text="✍️ Внести правки", callback_data="personages:review:edit")],
    [InlineKeyboardButton(text="🔄 Начать заново", callback_data="personages:restart")],
    [main_menu_button],
])

personage_photo_review_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✅ Сохранить фото", callback_data="personages:photo:approve"), InlineKeyboardButton(text="🔁 Перегенерировать", callback_data="personages:photo:regenerate"), InlineKeyboardButton(text="✍️ Внести правки", callback_data="personages:photo:edit")],
    [main_menu_button],
])

personage_creation_method_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="❓ Ответами на вопросы", callback_data="personages:method:questions"), InlineKeyboardButton(text="📄 Загрузить .txt", callback_data="personages:method:txt")],
    [main_menu_button],
])


def personages_menu(personages: list, *, script_mode: bool = False) -> InlineKeyboardMarkup:
    inline_keyboard: list[list[InlineKeyboardButton]] = []
    origin = "script" if script_mode else "library"

    for personage in personages: inline_keyboard.append([InlineKeyboardButton(text=personage.name, callback_data=f"personages:view:{personage.id}:{origin}")])
    create_callback = "screens:personages:create" if script_mode else "personages:create:library"
    inline_keyboard.append([InlineKeyboardButton(text="➕ Создать персонажа", callback_data=create_callback)])
    if script_mode: inline_keyboard.append([InlineKeyboardButton(text="⬅️ К выбору для сценария", callback_data="screens:personages:menu")])
    else: inline_keyboard.append([back_to_personages_button])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def personage_card_menu(personage_id: int, *, origin: str, selected: bool = False) -> InlineKeyboardMarkup:
    inline_keyboard: list[list[InlineKeyboardButton]] = []
    if origin == "script":
        button_text = "✅ Выбрано для сценария" if selected else "☑️ Выбрать для сценария"
        inline_keyboard.append([InlineKeyboardButton(text=button_text, callback_data=f"screens:personages:toggle:{personage_id}")])
        inline_keyboard.append([InlineKeyboardButton(text="⬅️ К выбору для сценария", callback_data="screens:personages:menu")])
    else: inline_keyboard.append([InlineKeyboardButton(text="⬅️ К списку персонажей", callback_data="personages:list")])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def script_personage_selection_menu(personages: list, selected_ids: set[int], *, prefix: str = "screens:personages", allow_skip: bool = True, back_callback: str | None = None, back_text: str = "⬅️ Назад") -> InlineKeyboardMarkup:
    inline_keyboard: list[list[InlineKeyboardButton]] = []
    for personage in personages:
        toggle_text = f"✅ {personage.name}" if personage.id in selected_ids else personage.name
        inline_keyboard.append([InlineKeyboardButton(text=toggle_text, callback_data=f"{prefix}:toggle:{personage.id}")])

    inline_keyboard.append([InlineKeyboardButton(text="➕ Создать нового", callback_data=f"{prefix}:create")])
    if allow_skip: inline_keyboard.append([InlineKeyboardButton(text="Продолжить", callback_data=f"{prefix}:continue"), InlineKeyboardButton(text="Пропустить", callback_data=f"{prefix}:skip")])
    else: inline_keyboard.append([InlineKeyboardButton(text="Продолжить", callback_data=f"{prefix}:continue")])
    if back_callback: inline_keyboard.append([InlineKeyboardButton(text=back_text, callback_data=back_callback)])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def screens_library_menu(screens: list) -> InlineKeyboardMarkup:
    inline_keyboard = [[InlineKeyboardButton(text=_screen_button_text(screen), callback_data=f"screens:view:{screen.id}")] for screen in screens]
    inline_keyboard.append([InlineKeyboardButton(text="➕ Создать новый", callback_data="screens:new")])
    inline_keyboard.append([back_to_screens_button])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def screen_card_menu(screen_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📄 Скачать .txt", callback_data=f"screens:download:{screen_id}")],
        [InlineKeyboardButton(text="⬅️ К списку сценариев", callback_data="screens:list")],
        [main_menu_button],
    ])


def video_saved_screens_menu(screens: list) -> InlineKeyboardMarkup:
    inline_keyboard = [[InlineKeyboardButton(text=_screen_button_text(screen), callback_data=f"videos:screen:select:{screen.id}")] for screen in screens]
    inline_keyboard.append([back_to_video_source_button])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def video_generation_mode_menu(selected_mode: str | None = None) -> InlineKeyboardMarkup:
    extension_text = "✅ Непрерывная сцена" if selected_mode == bot_enums.VIDEO_GENERATION_MODE_EXTENSION else "Непрерывная сцена"
    start_frame_text = "✅ От последнего кадра" if selected_mode == bot_enums.VIDEO_GENERATION_MODE_START_FRAME else "От последнего кадра"
    inline_keyboard = [[InlineKeyboardButton(text=extension_text, callback_data=f"videos:mode:{bot_enums.VIDEO_GENERATION_MODE_EXTENSION}")], [InlineKeyboardButton(text=start_frame_text, callback_data=f"videos:mode:{bot_enums.VIDEO_GENERATION_MODE_START_FRAME}")]]
    if selected_mode: inline_keyboard.append([InlineKeyboardButton(text="🎬 Начать генерацию", callback_data="videos:start")])
    inline_keyboard.append([InlineKeyboardButton(text="⬅️ К фото-референсам", callback_data="videos:references:menu")])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)

production_final_review_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✅ Утвердить финал", callback_data="videos:final:approve")],
    [InlineKeyboardButton(text="🔁 Перезапустить тот же генератор", callback_data="videos:final:regenerate")],
    [InlineKeyboardButton(text="✍️ Дать правки", callback_data="videos:final:revise")],
    [main_menu_button],
])


def video_history_menu(briefs: list, latest_runs: dict[int, object]) -> InlineKeyboardMarkup:
    inline_keyboard: list[list[InlineKeyboardButton]] = []
    for brief in briefs:
        latest_run = latest_runs.get(brief.id)
        provider = bot_enums.VIDEO_PROVIDER_LABELS.get(str(getattr(brief, "provider", "") or "").strip(), "без провайдера")
        status = str(getattr(latest_run, "status", "") or getattr(brief, "status", "") or "unknown")
        topic = " ".join((getattr(brief, "goal", "") or "").split()) or "Без названия"
        topic = f"{topic[:28]}..." if len(topic) > 31 else topic
        inline_keyboard.append([InlineKeyboardButton(text=f"{topic} • {provider} • {status}", callback_data=f"videos:history:view:{brief.id}")])
    inline_keyboard.append([InlineKeyboardButton(text="⬅️ К разделу Видео", callback_data="videos:menu")])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def video_history_brief_menu(brief_id: int, *, has_final_video: bool, resumable_run_id: int | None = None) -> InlineKeyboardMarkup:
    inline_keyboard: list[list[InlineKeyboardButton]] = []
    if resumable_run_id is not None:
        inline_keyboard.append([InlineKeyboardButton(text="▶️ Продолжить незавершённый запуск", callback_data=f"videos:history:continue:{resumable_run_id}")])
    if has_final_video:
        inline_keyboard.append([InlineKeyboardButton(text="▶️ Открыть финал", callback_data=f"videos:history:open:{brief_id}")])
    inline_keyboard.append([InlineKeyboardButton(text="🔁 Новый запуск по брифу", callback_data=f"videos:history:rerun:{brief_id}")])
    inline_keyboard.append([InlineKeyboardButton(text="⬅️ К истории", callback_data="videos:history")])
    inline_keyboard.append([main_menu_button])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


veo_scene_review_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✅ Принять сцену", callback_data="veo:approve"), InlineKeyboardButton(text="✍️ Внести правки", callback_data="veo:edit")],
    [InlineKeyboardButton(text="🔁 Повторить последний фрагмент", callback_data="veo:retry"), InlineKeyboardButton(text="♻️ Пересобрать сцену", callback_data="veo:rebuild")],
    [InlineKeyboardButton(text="⬇️ Собрать по коротким фрагментам", callback_data="veo:downgrade"), InlineKeyboardButton(text="✂️ Разделить сцену", callback_data="veo:split")],
    [InlineKeyboardButton(text="⏭ Пропустить сцену", callback_data="veo:skip")],
    [main_menu_button],
])

veo_scene_no_video_menu = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="🔁 Повторить последний фрагмент", callback_data="veo:retry"), InlineKeyboardButton(text="♻️ Пересобрать сцену", callback_data="veo:rebuild")],
    [InlineKeyboardButton(text="⬇️ Собрать по коротким фрагментам", callback_data="veo:downgrade"), InlineKeyboardButton(text="✂️ Разделить сцену", callback_data="veo:split")],
    [InlineKeyboardButton(text="✍️ Внести правки", callback_data="veo:edit"), InlineKeyboardButton(text="⏭ Пропустить сцену", callback_data="veo:skip")],
    [main_menu_button],
])

veo_shot_review_menu = veo_scene_review_menu
veo_shot_no_video_menu = veo_scene_no_video_menu
