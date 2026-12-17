# Discord: источник discord-bapcs, OFF до Variable

Источник `discord-bapcs` (type=discord, trust=unvetted) активен только при Variable `DISCORD_SIGNALS_ENABLED=1` **и** Secret `DISCORD_BOT_TOKEN`; `DISABLE_SOURCES=discord-bapcs` выключает его. Только официальный Follow announcement-канала в собственный сервер владельца и чтение владельческим bot account. User token/self-bot, чтение чужого сервера напрямую, обход отсутствующего Follow/прав доступа запрещены.

## Ручные шаги владельца

1. Создать собственный Discord-сервер и отдельный destination-канал для сигналов. У владельца на destination требуется Manage Webhooks.
2. В выбранном исходном **Announcement**-канале нажать Follow и выбрать свой сервер/destination. Если Follow нет или владелец источника не разрешил доступ, остановиться. Не заменять Follow скрейпером. В свой сервер попадут только опубликованные источником announcements, не вся история обсуждений.
3. В Discord Developer Portal создать собственное application и Bot, сохранить BOT_TOKEN как секрет, никогда не передавать пользовательский токен/пароль/cookies. Запросить и включить Message Content Intent только если нужны content/embeds; условия privileged intent должны быть выполнены.
4. Пригласить этого бота только в свой сервер официальным OAuth2 с scope bot. Минимальные права destination: View Channel и Read Message History; Send Messages и Administrator для чтения сигналов не нужны. Не давать боту доступ ко всем остальным каналам.
5. Зафиксировать server/channel IDs и проверить одним ручным примером, что Follow действительно доставляет опубликованные announcements. Владелец выполняет эти действия сам; мы не создавали application, сервер, webhook и не подключались к Discord.
6. Перед будущей реализацией проверить разрешения источника, Discord Developer Policy и необходимость Message Content Intent/approval. Ключ и IDs передать только через GitHub Secrets/Variables, не коммитить. До этого `DISCORD_SIGNALS_ENABLED=0`.
7. Будущий read-only consumer: не чаще 5 мин, небольшой latest batch только из destination своего сервера, Bot-token авторизация, уважать429 и rate headers. Хранить только cursor/message ID и короткоживущий сигнал, не полный текст/архив пользователей. Новый cursor пойдёт через validate/load/merge и отдельные тесты.
8. Сигнал → точный merchant URL/MPN/model → независимая проверка магазина → собственная карточка предложения. Не копировать Discord-текст, вложения, оформление, фото или обсуждения в Telegram. Follow в своём сервере не является разрешением на внешнюю коммерческую перепубликацию.
9. Включение только отдельным будущим PR после owner setup/проверки прав. Сейчас нет runtime collector, новых env-secret bindings, каналов, токенов и публикаций Discord.

Официальные источники проверены 2026-11-27: [Following FAQ](https://support.discord.com/hc/en-us/articles/360028384531-Channel-Following-FAQ), [Announcement FAQ](https://support.discord.com/hc/en-us/articles/360032008192-Announcement-Channel-FAQ), [Message Content / Privileged Intents](https://support-dev.discord.com/hc/en-us/articles/6207308062871-What-are-Privileged-Intents). Для небольшого проекта отдельный постоянный сервер не обязателен: возможен ограниченный scheduled read; это проектирование, а не уже включённая интеграция.

## Состояние на 2026-12-17

Владелец выполнил шаги 1–4: свой сервер, канал-приёмник, Follow канала #buildapcsales сервера Build a PC Sales (сервер сам помечает его как followable announcement channel; это кросспост r/buildapcsales), приватный бот (Public Bot OFF, без install link), Message Content Intent ON, права только View Channel + Read Message History. ID — в Variables, токен — только GitHub Secret `DISCORD_BOT_TOKEN`.

`discord_signals.fetch()` — один GET последних ≤50 сообщений после cursor, Bot-авторизация, 429/ошибки сохраняют cursor и не повторяются. `signal()` даёт только title, заявленную цену (неоднозначная → None), category hint, прямой merchant URL через `store_links.merchant_url` и короткие ссылки как непроверенные кандидаты, без сетевого раскрытия. Реакции Discord не являются голосами и не копируются; `verified=False`.

Подключение (RULES_VERSION=17): опрос не чаще 300 с по решению владельца 2026-12-17 (1800 после ошибки) через `sources.fetch_discord`; cursor хранится в `state.sources['discord-bapcs'].discord_cursor`, невалидный отбрасывается при validate, merge никогда не уводит его назад. Сообщение → обычная feed-запись (цена из заголовка, `price_origin=feed`, `community_score=None`) и дальше проходит все правила unvetted: tier_b caps/audit, discount_basis, history, дедупликация. Семья tier_b — `buildapcsales` (та же, что Reddit), поэтому Discord+Reddit не считаются двумя независимыми подтверждениями. Workflow прокидывает `DISCORD_BOT_TOKEN` (Secret), `DISCORD_SIGNALS_ENABLED` (Variable, по умолчанию 0) и необязательный `DISCORD_SIGNALS_CHANNEL_ID` (по умолчанию #deals-feed владельца). Новое env требует нового workflow run. Тесты: `tests/test_discord_signals.py`.
