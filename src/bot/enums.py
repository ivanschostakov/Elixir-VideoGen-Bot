from enum import Enum

from src.production.enums import ProductionVideoProvider


CHATGPT_PROVIDER = "chatgpt"
GEMINI_PROVIDER = "gemini"
CHATGPT_IMAGE_MODEL = "gpt-image-1"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-image-preview"

PERSONAGE_FIELD_ORDER = [
    "name",
    "role",
    "appearance",
    "clothing",
    "age_marker",
    "personality",
    "voice_style",
    "backstory",
    "motivation",
    "habits",
    "signature_gestures",
    "props",
    "relationships",
    "boundaries",
]

PERSONAGE_FIELD_LABELS = {
    "name": "Имя",
    "role": "Роль",
    "appearance": "Внешность",
    "clothing": "Одежда",
    "age_marker": "Возрастной маркер",
    "personality": "Характер",
    "voice_style": "Голос и речь",
    "backstory": "Предыстория",
    "motivation": "Мотивация",
    "habits": "Привычки",
    "signature_gestures": "Фирменные жесты",
    "props": "Реквизит",
    "relationships": "Отношения",
    "boundaries": "Ограничения",
}

AGE_MARKER_DISPLAY = {
    "Adult 18-25": "Взрослый 18-25",
    "Adult 26-40": "Взрослый 26-40",
    "Adult 40+": "Взрослый 40+",
}

AGE_MARKER_CHOICES = {
    "adult_18_25": "Adult 18-25",
    "adult_26_40": "Adult 26-40",
    "adult_40_plus": "Adult 40+",
}

PERSONAGE_EMOTION_LABELS = {
    "neutral": "Нейтрально",
    "sad": "Грустно",
    "joyful": "Радостно",
    "angry": "Злость",
    "surprised": "Удивление",
    "thoughtful": "Задумчиво",
}

PERSONAGE_DRAFT_KEY = "personage_draft"
PERSONAGE_RETURN_CONTEXT_KEY = "personage_return_context"
PERSONAGE_RETURN_CONTEXT_LIBRARY = "library"
PERSONAGE_RETURN_CONTEXT_SCRIPT = "script"
PERSONAGE_RETURN_CONTEXT_VIDEO_PRODUCTION = "video_production"
PERSONAGE_RETURN_CONTEXT_VIDEO_VEO = "video_veo"
SELECTED_PERSONAGE_IDS_KEY = "selected_personage_ids"
SELECTED_PERSONAGES_KEY = "selected_personages"
PERSONAGE_CREATION_MODE_KEY = "personage_creation_mode"
PERSONAGE_PHOTO_PROMPT_KEY = "personage_photo_prompt"
PERSONAGE_PHOTO_PREVIEW_PATH_KEY = "personage_photo_preview_path"
PERSONAGE_PHOTO_EDIT_FEEDBACK_KEY = "personage_photo_edit_feedback"
SELECTED_SCREEN_ID_KEY = "selected_screen_id"
VIDEO_PROVIDER_KEY = "video_provider"
VIDEO_SCRIPT_SOURCE_KEY = "video_script_source"
VIDEO_SCRIPT_FILENAME_KEY = "video_script_filename"
PRODUCTION_BRIEF_ID_KEY = "production_brief_id"
PRODUCTION_BRIEF_STATUS_KEY = "production_brief_status"
PRODUCTION_RUN_ID_KEY = "production_run_id"
PRODUCTION_GENERATED_SCRIPT_KEY = "production_generated_script"
PRODUCTION_CONVERSATION_ID_KEY = "production_conversation_id"
PRODUCTION_CREATIVE_CONTEXT_KEY = "production_creative_context"
PRODUCTION_DOCUMENT_VERSION_KEY = "production_document_version"
PRODUCTION_AVATAR_SPEECH_DRAFT_KEY = "production_avatar_speech_draft"
PRODUCTION_FINAL_VIDEO_PATH_KEY = "production_final_video_path"
PRODUCTION_FINAL_CAPTION_KEY = "production_final_caption"
PRODUCTION_FINAL_ASSET_ID_KEY = "production_final_asset_id"
PRODUCTION_REVISION_FEEDBACK_KEY = "production_revision_feedback"

VIDEO_SCRIPT_SOURCE_LIBRARY = "saved_screen"
VIDEO_SCRIPT_SOURCE_UPLOAD = "upload_txt"
VIDEO_PROVIDER_VEO = ProductionVideoProvider.VEO.value
VIDEO_PROVIDER_LABELS = {
    VIDEO_PROVIDER_VEO: "Veo3",
}

VIDEO_GENERATION_MODE_EXTENSION = "video_extension"
VIDEO_GENERATION_MODE_START_FRAME = "start_frame"
VIDEO_GENERATION_MODE_LABELS = {
    VIDEO_GENERATION_MODE_EXTENSION: "Непрерывная сцена до нужной длины",
    VIDEO_GENERATION_MODE_START_FRAME: "Каждый фрагмент начинается от последнего кадра предыдущего",
}


class CreateScreenForm(str, Enum):
    topic = ("1️⃣ Опишите <b>идею видеоролика</b>\n"
             " — О чем он?\n"
             " — Как Вы его представляете?\n"
             " — Есть ли наброски сценария?\n\n"
             "Минимум: <i>ответьте на данные вопросы в 2-3 предложениях</i>\n"
             "Желательно: <i>подробно распишите свои представления</i>")
    format = ("2️⃣ Выберите <b>формат видеоролика</b>\n"
              "YouTube — 16:9\n"
              "TikTok/Reels — 9:16\n\n"
              "Для выбора воспользуйтесь кнопками ниже ⬇️")
    duration = ("3️⃣ Отправьте <b>приблизительную длительность видеоролика</b> цифрами\n\n"
                "Качество и время создания видеоролика <i>могут разниться в худшую при слишком большой длительности</i>")
    mood = "4️⃣ Опишите <b>настроение видеоролика</b>"
    must_include = ("5️⃣ Что<b> обязательно показать</b> в видеоролике?\n"
                    "Перечислите важные объекты, сцены, действия или фразы.")
    must_avoid = ("6️⃣ Чего <b>нужно избежать</b> в видеоролике?\n"
                  "Перечислите, что исключить из ролика: темы, визуал, стиль, слова")
    characters = ("8️⃣ Добавьте <b>дополнительные детали по персонажам именно для этого ролика</b>\n"
                  "Сюда нужно писать только то, чего нет в сохранённых карточках:\n"
                  " — сцена и действия\n"
                  " — текущее состояние\n"
                  " — временные детали образа\n"
                  " — взаимодействие в конкретном ролике\n\n"
                  "Если сохранённых персонажей достаточно, напишите: <i>нет дополнительных деталей</i>.")
    location = ("9️⃣ Перечислите и опишите <b>локации и среду</b> видеоролика\n"
                "Где происходит действие, какое время суток и атмосфера")
    final_effect = (
        "🔟 Какой <b>финальный эффект</b> должен оставить видеоролик?\n"
        "Опишите, что зритель должен почувствовать или сделать после ролика\n\n"
    )


class CreatePersonageForm(str, Enum):
    method = (
        "Выберите, <b>как создать персонажа</b>:\n"
        "1. Пошагово ответить на вопросы.\n"
        "2. Прислать <code>.txt</code> с полным описанием персонажа."
    )
    txt_upload = (
        "Пришлите <b>описание персонажа</b> файлом <code>.txt</code>.\n\n"
        "В файле можно свободно описать персонажа: имя, роль, внешность, одежду, голос, характер, бэкграунд,"
        " мотивацию, привычки, реквизит, отношения и ограничения.\n"
        "Я разберу это описание в структурированную карточку и покажу её перед сохранением."
    )
    name = ("1️⃣ Как зовут персонажа?\n"
            "Напишите имя или короткий ярлык, под которым его будет удобно выбирать в сценариях.")
    role = ("2️⃣ Какая у него <b>роль</b>?\n"
            "Например: главный герой, эксперт, рассказчик, антагонист, комедийный напарник.")
    appearance = ("3️⃣ Опишите <b>внешность</b> персонажа.\n"
                  "Черты лица, телосложение, волосы, возрастное впечатление, узнаваемые детали.")
    clothing = ("4️⃣ Опишите <b>одежду и визуальный образ</b>.\n"
                "Что на нём надето, какие цвета, материалы, аксессуары.")
    age_marker = ("5️⃣ Выберите <b>возрастную категорию взрослого персонажа</b>.\n"
                  "Для safety в этой версии сохраняются только взрослые персонажи.")
    personality = ("6️⃣ Какой у персонажа <b>характер и манера поведения</b>?\n"
                   "Темперамент, энергия, настроение, поведение в кадре.")
    voice_style = ("7️⃣ Опишите <b>голос и речь</b>.\n"
                   "Тембр, скорость, язык, подача, любимые обороты.")
    backstory = ("8️⃣ Какая у персонажа <b>предыстория</b>?\n"
                 "Коротко: откуда он, какой у него бэкграунд и контекст.")
    motivation = ("9️⃣ Что персонажа <b>двигает</b>?\n"
                  "Цель, мотивация, внутренний конфликт или сильное желание.")
    habits = ("🔟 Какие у персонажа <b>привычки</b>?\n"
              "Повторяющиеся действия, ритуалы, особенности поведения.")
    signature_gestures = ("1️⃣1️⃣ Есть ли <b>фирменные жесты или мимика</b>?\n"
                          "Что он часто делает руками, лицом, позой.")
    props = ("1️⃣2️⃣ Какой у него <b>реквизит или предметы-ассоциации</b>?\n"
             "Например: блокнот, чашка, планшет, очки, куртка.")
    relationships = ("1️⃣3️⃣ Опишите <b>отношения с другими персонажами</b>.\n"
                     "Кого поддерживает, с кем конфликтует, как взаимодействует.")
    boundaries = ("1️⃣4️⃣ Какие есть <b>ограничения и табу</b> для этого персонажа?\n"
                  "Что нельзя менять, чего нельзя показывать, какие детали важно не нарушать.")


class CreateVideoForm(str, Enum):
    script_upload = (
        "Шаг 1. Пришлите <b>сценарий</b> файлом <code>.txt</code>.\n\n"
        "Новый видео-поток принимает один текстовый файл со сценарием, а дальше мы сразу перейдём к выбору персонажей и референсов."
    )
    references = (
        "Шаг 3. Пришлите <b>визуальные референсы</b>, если они нужны.\n\n"
        "Отправляйте по одному фото в сообщении и обязательно добавляйте подпись: как именно использовать изображение.\n"
        "Пример: <code>сделай главного героя в этой одежде</code>\n"
        "В сам запрос Veo уйдёт до 3 визуальных референсов; фото выбранных сохранённых персонажей тоже учитываются в этом лимите.\n"
        "Если фото задаёт именно стиль, начните подпись с <code>style:</code> или <code>стиль:</code>.\n\n"
        "Этот шаг можно пропустить."
    )
    personage_selection = (
        "Шаг 2. Выберите <b>сохранённых персонажей</b> для видео.\n\n"
        "Для Veo можно выбрать несколько персонажей или пропустить шаг."
    )
    generation_mode = (
        "Шаг 4. Выберите, <b>как собирать Veo3-видео</b>:\n\n"
        "1. <b>Непрерывная сцена</b> — бот будет тянуть сцену как единый кусок, пока не наберётся нужная длительность.\n"
        "2. <b>От последнего кадра</b> — каждый следующий фрагмент будет начинаться с финального кадра предыдущего.\n\n"
        "Для разговорных сцен чаще подходит первый вариант. Для более точного контроля переходов — второй.\n\n"
        "После выбора режима можно запускать генерацию."
    )
    final_review = (
        "Проверьте <b>финальный результат</b>.\n\n"
        "Можно утвердить видео, перезапустить тот же генератор заново или прислать правки для новой попытки."
    )
