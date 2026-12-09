# Чек-лист перед отправкой (дедлайн: пт 11 декабря 2026, 18:00 PT = сб 12 декабря, 02:00 UTC)

## 0. Сверить правила (Devpost не открылся для автоматического чтения — 403)
- [ ] Открыть https://relate.devpost.com/rules в браузере и проверить: шаблон README, требование к режиму
      хранения, обязательные GitHub topics, длину видео. При расхождении поправить README.
- [ ] Из анонса подтверждено: описание проекта, **публичный** GitHub-репозиторий с README, видео **1–2 минуты**,
      рабочий код. Критерии (равный вес): креативность, полезность, полнота, ясность, использование связанного
      контекста, использование AI/агентных возможностей.

## 1. Репозиторий
- [ ] `git init` в папке `blast-radius/`, проверить `.gitignore` (`.venv/`, `.cache/` не попадают).
- [ ] `git add -A && git status` — в коммите должны быть `data/httpx.rl` (7 МБ), `bench/*.json`, `.mcp.json`,
      `CLAUDE.md`, `docs/`, `tests/`, `blast_radius/`, `pyproject.toml`, `README.md`.
- [ ] Добавить `LICENSE` (Apache-2.0, как в `pyproject.toml`) — проще всего при создании репо на GitHub.
- [ ] Создать **публичный** репозиторий `blast-radius`, push.
- [x] README указывает на https://github.com/BekdauletBol/blast-radius.
- [ ] GitHub → About → **Topics**: `relate`, `relate-neo4j-hackathon`, плюс `neo4j`, `graph-database`,
      `cypher`, `mcp`, `ai-agents`, `code-intelligence`, `python`.
- [ ] About → описание = one-line pitch; Website = ссылка на видео.

## 2. Проверка «глазами судьи» (на чистом клоне, ~5 минут)
- [ ] `git clone <url> /tmp/br && cd /tmp/br && python3 -m venv .venv && .venv/bin/pip install .`
- [ ] `.venv/bin/python -m blast_radius stats` — таблица узлов/связей.
- [ ] `.venv/bin/python -m blast_radius impact "BaseClient._merge_cookies"` — дерево, тесты, провенанс.
- [ ] `.venv/bin/python -m blast_radius impact "ASGITransport.handle_async_request"` — `wsgi.py` в hidden coupling.
- [ ] `.venv/bin/python -m blast_radius demo-watch` — `functions_added: _build_scope`, новое ребро CALLS.
- [ ] `.venv/bin/python -m blast_radius bench` — 18% / 55% / 69% recall.
- [ ] `.venv/bin/pip install pytest && .venv/bin/python -m pytest -q tests` — 5 passed.
- [ ] `claude` в папке → одобрить MCP-сервер → вопрос про ASGITransport → агент вызывает `blast_radius`.

## 3. Видео (сценарий: `docs/DEMO_VIDEO.md`)
- [ ] Записать 85–95 секунд, английская озвучка, крупный шрифт терминала.
- [ ] Загрузить на YouTube (Unlisted или Public) / Vimeo, проверить, что открывается без логина.
- [ ] Ссылку — в Devpost и в README (строка под заголовком).

## 4. Devpost (текст: `docs/DEVPOST.md`)
- [ ] Name, tagline, «Built with», все разделы story — скопировать из `docs/DEVPOST.md`.
- [ ] Ссылка на GitHub-репозиторий + видео.
- [ ] 2–3 скриншота в галерею: отчёт `impact` (дерево + провенанс), hidden coupling, таблица бенчмарка,
      Claude Code с вызовом MCP-инструмента. Обложка 3:2.
- [ ] Указать, что вся работа сделана в период хакатона (проект новый).
- [ ] Нажать **Submit** (не только Save draft) до дедлайна; проверить статус «Submitted».

## 5. После отправки
- [ ] Поделиться ссылкой ради приза зрительских симпатий (Community favorite — публичное голосование).
- [ ] Не пушить ломающие изменения до объявления победителей (17 декабря).
