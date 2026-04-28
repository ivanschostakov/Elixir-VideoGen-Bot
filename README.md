# veo3-flow

Telegram-first бот для AI-видеопродакшна.

Проект объединяет:
- библиотеку персонажей;
- генерацию и хранение сценариев;
- SMM production flow для видео;
- 3 генератора видео: `Veo`, `Kling Avatar`, `Kling Image-to-Video`.

Бот работает через Telegram polling, хранит данные в PostgreSQL и складывает медиафайлы локально в `media/`.

## Что умеет бот

### 1. Персонажи
- создание карточки персонажа по шагам или через `.txt`;
- генерация и сохранение фото персонажа;
- переиспользование персонажей в сценариях и видео.

### 2. Сценарии
- сбор брифа для ролика;
- генерация сценария через OpenAI;
- сохранение сценариев в базе;
- открытие и повторное использование сценариев.

### 3. Видео
- новый SMM production flow через `🎬 Видео`;
- отдельные шаги брифа: цель, аудитория, главный герой, главная идея, формат, длительность, оффер, CTA, hook, tone, must show, must avoid;
- production-document review gate перед выбором генератора;
- история запусков и повторные запуски из сохранённого брифа.

### 4. Генераторы
- `Veo`: scene-first генерация с review каждой сцены;
- `Kling Avatar`: talking head по фото персонажа + ElevenLabs voice/TTS;
- `Kling Image-to-Video`: короткий action clip по фото персонажа.

## Как устроен пользовательский путь

### `🧍 Персонажи`
1. Создать или открыть персонажа.
2. Сохранить карточку и фото.
3. Использовать персонажа дальше в сценариях или видео.

### `🧑🏻‍💻 Сценарии`
1. Ответить на вопросы по ролику.
2. Получить сценарий.
3. Сохранить его в библиотеку.

### `🎬 Видео`
1. Запустить `Новый продакшн`.
2. Пройти SMM brief.
3. Добавить референсы и персонажей.
4. Проверить production-документ.
5. Выбрать один генератор.
6. Пройти provider-specific шаги.
7. Утвердить финальное видео или перезапустить.

## Технологический стек

- Python 3.13
- Aiogram 3
- SQLAlchemy 2 + AsyncSession
- Alembic
- PostgreSQL
- OpenAI Responses API
- Google Vertex AI / Veo
- Kling AI API
- ElevenLabs API
- ffmpeg / ffprobe

## Быстрый старт

### 1. Подготовить окружение

```bash
cd /Users/paylakurusyan/Desktop/pythonProjects/veo3-flow
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Создать `.env`

Минимальный пример:

```env
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
ADMIN_TG_IDS=123456789

OPENAI_API_KEY=your_openai_api_key
VECTOR_STORE_ID=

ELEVENLABS_API_KEY=your_elevenlabs_api_key

KLING_ACCESS_KEY=your_kling_access_key
KLING_SECRET_KEY=your_kling_secret_key
KLING_BASE_URL=https://api-singapore.klingai.com

GOOGLE_APPLICATION_CREDENTIALS=/absolute/path/to/service-account.json
GOOGLE_CLOUD_PROJECT_ID=your-gcp-project
GOOGLE_CLOUD_LOCATION=us-central1

POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=veo3db
POSTGRES_USER=veo3user
POSTGRES_PASSWORD=your_password

LOG_LEVEL=INFO
```

## Какие переменные реально обязательны

### Для запуска самого Telegram-бота
- `TELEGRAM_BOT_TOKEN`
- `ADMIN_TG_IDS`
- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `OPENAI_API_KEY`

### Для `Veo`
- `GOOGLE_CLOUD_PROJECT_ID`
- `GOOGLE_CLOUD_LOCATION`
- `GOOGLE_APPLICATION_CREDENTIALS`

Альтернатива для локальной разработки:
- можно выполнить `gcloud auth application-default login`, если не хотите использовать service account JSON.

### Для `Kling Avatar` и `Kling Image-to-Video`
- `KLING_ACCESS_KEY`
- `KLING_SECRET_KEY`
- `KLING_BASE_URL`

### Для `Kling Avatar` озвучки и preview голосов
- `ELEVENLABS_API_KEY`

## База данных и миграции

После настройки `.env` примените миграции:

```bash
cd /Users/paylakurusyan/Desktop/pythonProjects/veo3-flow
source .venv/bin/activate
.venv/bin/python -m alembic upgrade head
```

Проверить текущую ревизию:

```bash
.venv/bin/python -m alembic current
```

Если видите ошибки вида `relation "production_briefs" does not exist`, почти всегда это значит, что миграции не были применены.

## Запуск

```bash
cd /Users/paylakurusyan/Desktop/pythonProjects/veo3-flow
source .venv/bin/activate
.venv/bin/python run.py
```

Бот стартует в polling-режиме.

## Где что лежит

- `run.py` — входная точка приложения
- `src/bot/` — Telegram handlers, FSM, клавиатуры
- `src/database/` — модели, CRUD, session
- `src/flow/` — Veo / Vertex логика
- `src/kling/` — Kling API клиент
- `src/elevenaudio/` — ElevenLabs клиент
- `src/screenwriter/` — OpenAI screenwriter слой
- `migrations/` — Alembic миграции
- `media/` — локально сохранённые фото, аудио и видео
- `logs/` — логи приложения

## Что важно знать перед продакшн-использованием

### 1. FSM storage сейчас in-memory
Это значит:
- при перезапуске бота незавершённые шаги wizard-сценариев сбросятся;
- уже сохранённые сущности в базе и файлы на диске останутся.

### 2. Нужен `ffmpeg`
Проект использует `ffmpeg` и `ffprobe` для:
- подготовки видео под Telegram;
- склейки сегментов;
- извлечения кадров.

Проверьте:

```bash
ffmpeg -version
ffprobe -version
```

### 3. Veo требует рабочую авторизацию GCP
Если Vertex не авторизован, генерация Veo не стартует.

### 4. Kling Avatar зависит от ElevenLabs
Без `ELEVENLABS_API_KEY` talking-head preview голоса и TTS для аватара не будут работать.

## Локальные тесты

Быстрые команды:

```bash
cd /Users/paylakurusyan/Desktop/pythonProjects/veo3-flow
source .venv/bin/activate
export PYTHONPATH=.
.venv/bin/python -m unittest discover -s tests
```

Отдельная заметка по тестам лежит в [TESTING.md](/Users/paylakurusyan/Desktop/pythonProjects/veo3-flow/TESTING.md).

## Типовые проблемы

### `relation "production_briefs" does not exist`
Нужно применить миграции:

```bash
.venv/bin/python -m alembic upgrade head
```

### `ModuleNotFoundError`
Переустановите зависимости:

```bash
source .venv/bin/activate
pip install -r requirements.txt
```

### `ffmpeg not found`
Установите `ffmpeg` в систему и убедитесь, что он доступен в `PATH`.

### Ошибка авторизации Veo / Vertex
Проверьте:
- `GOOGLE_APPLICATION_CREDENTIALS`
- `GOOGLE_CLOUD_PROJECT_ID`
- `GOOGLE_CLOUD_LOCATION`
- `gcloud auth application-default login`

### Не работает Kling Avatar
Проверьте:
- `ELEVENLABS_API_KEY`
- `KLING_ACCESS_KEY`
- `KLING_SECRET_KEY`
- `KLING_BASE_URL`

## Рекомендованный smoke-check после запуска

1. Открыть `🧍 Персонажи` и создать одного персонажа.
2. Открыть `🎬 Видео` -> `Новый продакшн`.
3. Пройти brief до production-документа.
4. Проверить, что работает выбор генератора.
5. Для `Kling Avatar` проверить:
   - выбор голоса;
   - pagination голосов;
   - preview голоса;
   - выбор эмоции;
   - финальную генерацию.
6. Для `История` проверить, что сохранённый brief открывается повторно.

## Для разработчика

Если меняете SQLAlchemy-модели:
1. создайте новую Alembic migration;
2. примените её локально;
3. только потом тестируйте bot flow на живой базе.

Если меняете production flow:
1. проверьте `tests/test_bot_video_flow.py`;
2. проверьте `tests/test_production_flow.py`;
3. после этого гоните полный `unittest discover`.
