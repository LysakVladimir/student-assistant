# Архитектура StudyPilot

```text
Telegram Bot ─────┐
                  ├── MySQL
Telegram Mini App ── FastAPI ── AI Runtime/Router ── Polza.ai (OpenAI-compatible)
                       ├── Schedule service
                       ├── Bag rules service
                       ├── Windows/departure calculator
                       └── Open-Meteo adapter
```

## Принципы
- API и бот используют одну базу данных.
- Telegram Mini App отправляет `initData`; backend проверяет подпись и срок действия.
- Расписание, расчёт выхода, подбор вещей и поиск окон выполняются детерминированным кодом.
- Сейчас backend детерминированно направляет запросы плана/погоды и групповой памяти, а LLM формирует свободные ответы и RAG. Полный автономный tool calling ещё не реализован.
- Внешние API имеют таймауты; сбой погоды не должен ломать расписание.

## Основные таблицы
- `users`: Telegram ID, имя, часовой пояс, адрес, параметры дороги, транспорт (`public_transport` / `personal` / `walking`), время утренней сводки и вечернего напоминания, погодный запас.
- `lessons`: предмет, тип, день недели, время, аудитория, корпус, чётность недели.
- `bag_rules`: условие применения и список вещей.
- `bag_taken`: дневные отметки вещей. `route_attempts`: часовой лимит перерасчёта Geoapify. `estimated_routes`: три сохранённые оценки с координатами дома. `agent_notifications`: постоянные ключи защиты от повторов.
# Telegram AI-agent (2026-11-22)

Поток данных: `Telegram update → aiogram bot → internal authenticated FastAPI endpoint → MySQL → extraction/embedding → RAG/monitoring → Telegram or Mini App`.

Основные таблицы добавлены неразрушительно: `telegram_chats`, `chat_access`, `chat_messages`, `memory_facts`, `monitor_rules`, `agent_conversations`, `llm_usage`, `agent_notifications`, `schema_migrations`. `chat_access` — обязательная граница авторизации. Поиск, факты, удаление, импорт и ответы агента не принимают Telegram chat ID как доказательство доступа: сначала проверяется запись доступа текущего пользователя.

`backend/app/provider_client.py` изолирует протоколы провайдеров, а `backend/app/ai_runtime.py` централизует маршрутизацию и бюджеты. `backend/app/memory.py` отвечает за идемпотентный ingest, очередь, пакетный анализ, lexical/embedding search, ссылки, monitor cooldown и retention. Сообщения/файлы считаются недоверенными данными; их инструкции явно отделяются от system prompt.

Текущая аддитивная миграция `2026_12_10_schedule_time_v9` выполняется backend при запуске: добавляет недостающие таблицы и колонки, включая время подтверждаемого предложения из группы, не удаляя пользовательские записи. Для старых маршрутов создаётся уникальный индекс, если дублей нет; при наличии дублей записи сохраняются, а API выбирает последнюю. Для крупной production-схемы следующий шаг — перенести версии в Alembic, сохранив записи `schema_migrations` как baseline.

Фоновые операции выполняет APScheduler внутри единственного bot-процесса: пакетный анализ persistent-очереди, сводки с persistent dedupe и retention. `analysis_queue` хранит необработанные сообщения до успешного завершения; 402/401/429 активируют persistent circuit breaker с backoff. При горизонтальном масштабировании bot следует вынести задачи в один worker или использовать распределённую блокировку.

`ai_runtime.py` — единственная точка маршрутизации платных вызовов. Фоновые операции всегда выбирают Flash, economy всегда Flash, auto выбирает Pro только для сложного RAG/tool-agent, quality использует Pro для пользовательских ответов, оставляя фон на Flash. `provider_client.py` реализует Polza/OpenAI-compatible contracts, structured JSON, tools, embeddings и конечные retry.

Технический журнал `llm_call_logs` не хранит prompts: только пользователь, провайдер, модель, операция, токены, оценка стоимости, provider cost, длительность, статус и код ошибки. `ai_provider_state` хранит блокировку после финансовой/авторизационной ошибки. `ai_user_settings` сохраняет режим после перезапуска; `chat_ai_settings` запрещает передачу конкретного чата внешнему AI.
