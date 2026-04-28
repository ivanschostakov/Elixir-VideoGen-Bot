from aiogram.fsm.state import State, StatesGroup

class CreateScreenForm(StatesGroup):
    topic = State()
    format = State()
    duration = State()
    mood = State()
    must_include = State()
    must_avoid = State()
    personage_selection = State()
    characters = State()
    location = State()
    final_effect = State()


class CreatePersonageForm(StatesGroup):
    method = State()
    txt_upload = State()
    name = State()
    role = State()
    appearance = State()
    clothing = State()
    age_marker = State()
    personality = State()
    voice_style = State()
    backstory = State()
    motivation = State()
    habits = State()
    signature_gestures = State()
    props = State()
    relationships = State()
    boundaries = State()
    review = State()
    card_edit_feedback = State()
    photo_review = State()
    photo_edit_feedback = State()


class CreateVideoForm(StatesGroup):
    script_upload = State()
    personage_selection = State()
    references = State()
    generation_mode = State()
    review_shot = State()
    shot_edit_feedback = State()
    final_review = State()
    final_revision_feedback = State()
