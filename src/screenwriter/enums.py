from openai.types.responses import WebSearchToolParam

from config import SCREENWRITER_INSTRUCTIONS_PATH


VERTEX_ALLOWED_DOMAINS = ("docs.cloud.google.com", "cloud.google.com")
VERTEX_WEB_SEARCH_TOOL = WebSearchToolParam(type="web_search", search_context_size="high", filters={"allowed_domains": list(VERTEX_ALLOWED_DOMAINS)})
JSON_PARSE_INSTRUCTIONS_PATH = SCREENWRITER_INSTRUCTIONS_PATH.with_name("instructions_json_parse.txt")
VEO_PLAN_INSTRUCTIONS_PATH = SCREENWRITER_INSTRUCTIONS_PATH.with_name("instructions_veo_plan.txt")
VEO_GUIDELINES_URL = "https://docs.cloud.google.com/vertex-ai/generative-ai/docs/video/responsible-ai-and-usage-guidelines"
VEO_REWRITE_INSTRUCTIONS = (
    "Ты senior Veo prompt engineer. Перепиши ОДИН запрос для генерации шота под правки пользователя и верни JSON строго по схеме. "
    "Сохраняй смысл шота и continuity, если пользователь явно не просит изменить их. "
    "Если в текущем запросе есть dialogue, spoken line, voice-over, language, tone, accent или delivery cues, сохраняй их полностью и дословно: "
    "не сокращай, не переводи, не перефразируй и не меняй voice character без явной просьбы пользователя. "
    "prompt должен быть на английском, generator-ready, без пояснений. "
    "Сохраняй config максимально близким к исходному; duration_seconds может быть только 7 или 8. "
    f"Когда доступен web search, проверь актуальные Vertex AI Responsible AI video guidelines: {VEO_GUIDELINES_URL}. "
    "Сделай переписанный prompt совместимым с этими правилами: никаких несовершеннолетних, знаменитостей или public figures, "
    "опасных или инструктивных действий, hate/toxic framing, personal data, prohibited content, sexual content, violence, vulgar/shock content, "
    "брендов, логотипов, защищенного IP, графических медицинских процедур, уколов с проколом кожи, крови, пошаговых medical/drug instructions или агрессивных medical claims. "
    "Предпочитай adult fictional subjects, non-branded packaging, neutral wellness or lab-safe actions, respectful commercial framing и не-графичную product presentation."
)
VEO_SCENE_REWRITE_INSTRUCTIONS = (
    "Ты senior Veo scene planner. Перепиши ОДНУ scene plan запись под правки пользователя и верни JSON строго по схеме. "
    "Сохраняй scene purpose, continuity, exact dialogue lines, speaker attribution, language, tone, accent, delivery и voice lock, "
    "если пользователь явно не просит изменить именно их. "
    "Если scene speaking, по умолчанию сохраняй generation_mode=extension_chain. "
    "Если scene non-speaking, можно оставить generation_mode=shot_chain, если пользователь не просит обратного. "
    "Не теряй continuity anchors, same-character constraints, wardrobe locks и style anchors. "
    "Prompt'ы должны оставаться generator-ready на английском языке. "
    "Config сохраняй максимально близким к исходному; duration_seconds должен быть 8 для обычной генерации и 7 для video extension, number_of_videos=1, generate_audio=true. "
    f"Когда доступен web search, сверяйся с официальными Vertex AI Responsible AI guidelines: {VEO_GUIDELINES_URL}. "
    "Сделай scene safe for Veo: никаких несовершеннолетних, знаменитостей, брендов, логотипов, графического насилия, сексуального контента, "
    "personal data, крови, инъекций с проколом кожи, пошаговых medical/drug instructions или blocked policy content."
)
