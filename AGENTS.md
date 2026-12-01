# usasales: рабочие инструкции

## Итог текущего поручения, 2026-12-01: RULES_VERSION=15 / PARSER_VERSION=12
Актуальный приоритет над историческими матрицами ниже: обычные merchant-каталоги не публикуются без достаточного сигнала; оба порога категории и минимум $15 (или больший порог категории). Известная экономия <=$10 не проходит через trust или tier_b; если есть подтверждённое/заявленное большее снижение, маленькая разница с другим одновременно распродающим магазином сама по себе не отменяет hot deal. Неверный seller-was не отменяет реальное большое снижение по comparable history/peers: C публикуется ценой без процента с предупреждением. Для холодного manufacturer-предложения большой явный MSRP reference может быть publish signal, но MSRP остаётся только подписанным ориентиром, не рыночным baseline/процентом. Private/plan условия не становятся unconditional %. /mo, /month, per month не являются полной cash price; Subscribe/App Only/Cash Back и отрицания различаются.
Шаги3–6 реализованы отдельными PR: tier_b с persisted caps/self-audit/hold; bounded daily/weekly price DB; строго cache-only per-offer pre-send; post-send hard deadline; Best Buy только /site/<slug>/<sku>.p; regression acceptance. Unknown phone/tablet variant записывается, но не сравнивается. Неизвестный bundle не сравнивается с компонентом и не получает %. Старый other/review/networking pending пересматривается без нового feed; уже разрешённый combo определяется до истории. Verification cursor предотвращает starvation при cache64/queue500; кеш ссылок привязан к модели/варианту. Audit coalesces одинаковые события за день, сохраняет latest provenance, не склеивает реальные публикации/policy switches.
O5 и late-edit остаются OFF. Никаких новых расписаний/автоматизаций, publishing workflow, реальных Telegram-проб или ручных правок data/floors. Разрешение push/PR/squash после зелёного CI остаётся только для текущего поручения. Итоги и ограничения измерений: docs/remaining-steps-2026-12-01.md.


## Шаг 5: только локальные проверки до send, RULES_VERSION=14/PARSER_VERSION=11
process не вызывает prepare/verify/compare, HTTP image resolver или сетевой redirect resolver. Вес — Lookup.cached, URL — только явная локальная ссылка/кеш; неоднозначная цена — только уже готовая cached product. Неизвестная ссылка остаётся в очереди. Сбор исходных RSS/каталогов по-прежнему сетевой; запрет относится к проверке перед отправкой конкретного оффера. После всех отправок background_verification.run запускает один deadline-limited child <=8s, собирает только market/cache поля (не delivery facts), сохраняет unknown при 403/timeout. Store/peer наблюдения попадают в price DB. Verification_cache validate/load/merge/restart; испорченный optional cache отбрасывается без сброса floors. Старый кеш страницы не доказывает противоречие новой горячей цене. Best Buy: только /site/<slug>/<digits>.p, /site/reviews и /product отвергаются; SKU/URL не выводить и не угадывать. O5/late-edit OFF, никаких новых периодических задач или publishing run.


## Шаг 4: price DB, RULES_VERSION=13
price_db.Database + GitShards: plain JSON по hash-prefix/product/date, ring90d, старше30d weekly, raw cap8MB и <=64KB/shard, evict stale>180d затем least-observed. n — уникальные store+observation-day события; RSS replay использует исходный publication day, несколько feed не увеличивают n, store/peer одного дня не удваиваются. Сохраняются значения событий при weekly compaction, иначе медиана была бы ложной. Baseline предпочитает реальные store_page/peer, только затем biased deal_feed. Условия, expired/out-of-stock и promo-kind изолированы. Наблюдаются и удержанные предложения; новая БД не переносит/не очищает checkpoint/floors. Batch flush после отправок, одинаковые наблюдения не пишут файлы. Snapshot/load/semantic merge/recovery и Git deletion соблюдают cap. При недоступности БД публикация продолжается без её истории. O5/late-edit OFF.


## Шаг 3: tier_b, RULES_VERSION=12
Raw/unvetted: a — достаточная скидка; b — одна точная identity+variant+condition ±1% у двух независимых семей за 6 ч; c — не выше ранее наблюдавшегося минимума n>=1 (без вывода minimum/median до n>=3). Все SD — одна семья. Без C/extreme/final и без прямой ссылки публикации нет. Лимиты по env TIER_B_HOUR_CAP/TIER_B_DAY_CAP с жёсткими максимумами 3/час/семью и 12/rolling24h; reservation до отправки, неоднозначная попытка удерживает квоту. Audit 72h, last30/family, >40% bad при n>=10 -> hold7d -> половинные cap. Новое checkpoint поле tier_b валидируется, загружается и семантически объединяется; tombstones не дают повторно аудитить при merge. Переключения в audit ledger и summary каждого прохода. Это не расписание: работает только в существующем проходе бота. Floors/posted/delivery не сбрасывать. Merchant anti-spam из шага RULES11 сохраняется. O5/late-edit OFF.


## Срочное исправление каталогов, 2026-12-01
RULES_VERSION=11. По новому указанию владельца merchant больше не получает безусловный допуск: нужны оба порога категории и минимум $15 экономии (или больший порог категории). E0/только MSRP/недостаток истории/противоречие не публикуются из прямого каталога; $5–10 не проходят. Curated/community/editorial остаются быстрыми источниками. Это исключение имеет приоритет над прежней матрицей merchant E0/C выше/ниже. Audit в main передаётся bound redacted method, иначе facts терялись за lambda. Остальные шаги продолжаются; O5/late-edit OFF, без публикационных запусков/автоматизаций/data PR.


## Основания скидки, шаг 2 от 2026-12-01
RULES_VERSION=10 / PARSER_VERSION=10. discount_basis.py не делает I/O: facts с provenance отделены от basis E0–E4/C и eligibility. Curated/community/editorial/merchant публикуются при недостатке данных и C; C — цена без процента и предупреждение, >85% — предупреждение доверенным, hold unvetted. Возраст/наличие/условные телефоны/дедупликация остаются отдельными ограничениями. Голоса не выдумывать и не требовать как блокирующее условие для доверенного community. MSRP не является baseline; условные выгоды и неполные bundles без %. Новые факты сохраняются только в capped audit ledger через validate/decode/merge, не в publication_history. O5/late-edit OFF; реальные отправки и publishing workflow не запускать. Tier B, новый price DB и полное устранение сетевых ожиданий — отдельные последующие шаги, не выдавать их за завершённые.


## Актуальное поручение владельца 2026-12-01: расширение охвата

Это поручение заменяет запрет production merge от 2026-11-27 только для отдельных PR текущих шагов: после зелёных GitHub-проверок разрешены push, PR и squash merge без дополнительного согласования. Публикационные workflow и сообщения/правки Telegram не запускать. Никаких расписаний, автоматизаций, ожидания новых постов или anti-bot обходов. O5 и late-edit остаются OFF. data/, publication_history, posted и delivery вручную не менять и в PR не включать.
Шаг 1: категории гаджетов и точные сетевые существительные вместо голого Wi-Fi; RULES_VERSION=9, PARSER_VERSION=9. Условные цены телефонов сохраняют прежний запрет. Новые RSS включать только после одного успешного HTTP 200 с записями на runner; review-check/gadgets — только ручной read-only probe без публикаций. Неполный журнал не выдавать за полный семидневный объём.


## Запрещено: повторяющиеся задачи и автоматизации

Актуальное решение владельца от 2026-11-27 имеет приоритет над историческими разрешениями ниже.

- Не создавать расписания, cron-задачи, повторяющиеся автоматизации, heartbeat, «тихие» проверки или периодические запуски в Codex, GitHub Actions и других сервисах без прямого запроса в текущем сообщении.
- Не создавать задачи, новые чаты/поручения и автоматические сообщения вида «продолжи проверку» без прямого запроса. Ожидание результата не разрешает создавать расписание или отложенное продолжение.
- Не ждать новых Telegram-постов и не проверять их в цикле: публикацию владелец проверяет сам.
- Не публиковать и не редактировать сообщения в Telegram, Reddit, Discord и других каналах. Не запускать publishing workflow без прямой команды владельца; текущая задача — только локальный код и offline-тесты.
- Не создавать тестовые посты и не выдавать вымышленные веса, message_id, цены или ссылки за реальные данные. Существующие изолированные mock/fixture-тесты не являются публикациями или доказательством доставки.
- Не менять data/ и файлы состояния (weight_edits.json.gz и подобные) вручную; код использует штатные validate/load/merge/save. Не сбрасывать незакоммиченные изменения и не перезаписывать пользовательский workspace.
- Не включать Woot без ключа и подключения; не подавать заявки Reddit/Discord. Никаких платных сервисов, anti-bot обходов или Discord user-token.
- Обычный O5 ON и обычный режим late-edit остаются заблокированными до нового прямого решения владельца. Тесты/merge/runtime/публичное превью сами по себе не разрешают включение.
- Не разворачивать изменения в production, не делать production merge и не запускать публикацию в рамках этой задачи. Никаких force-push, публикационных probe или ручных правок publication_history/posted/delivery.
- Тесты, merge и runtime не считаются доказательством публикации. Отчёт должен раздельно отмечать локальные проверки и внешние проверки, которые не выполнялись.

## Начало
- Основная архитектура: CLAUDE.md; карта регрессий: AUDIT_ACCEPTANCE.md.
- Использовать shallow clone --depth 1: полная история состояния очень большая.
- Отчёты владельцу по-русски, до 15 строк на фазу; rg и чтение по диапазонам.
- Не печатать data/*.json: агрегировать Python/jq, до 40 строк и 200 символов на строку.

## Инварианты
- Тесты DRY_RUN=1; реальные посты/правки запрещены. Production merge разрешён только в рамках актуального поручения 2026-12-01 после зелёных GitHub-проверок.
- Не удалять/reset posted, publication_history floors или факты доставки.
- Никогда не коммитить data/ в PR. Runtime state-коммиты разрешены; факты доставки/floors не сбрасывать.
- Никаких CAPTCHA/anti-bot bypass (включая Best Buy403 и CamelCamelCamel), платных сервисов или Discord user-token. Best Buy API/Keepa вне объёма.
- Недостаток подтверждений не означает фейк; экстремальная скидка требует проверки.
- Фото и прямой товарный URL. O4: приоритет веса упаковки, net отдельно; источник/поле/время обязательны, неизвестный вес не блокирует публикацию.
- O5 ON заблокирован до прямого решения владельца; диапазоны estimate_v1 не являются измеренным весом. Вес не ожидается в потоке отправки.
- Новые поля состояния: validate/load/merge и restart regression.
- Не заменять живые словари pending/assessment_cache при очистке.
- Никаких force-push. Коммиты состояния могут приходить параллельно.
- Целевая ветка изменений codex/*; один коммит на фазу; Phase 0 отдельный PR.
- Изменение публикаций/парсинга: регрессия и оценка RULES_VERSION/PARSER_VERSION.
- Сначала targeted pytest -q -x -k ..., полный suite один раз на фазу.
- Доказательства раздельно: tests / pushed / runner picked up / Telegram confirmed.
- Запуск нового probe не должен попадать в publishing loop, save/artifact/chain.

## Повторно используемые роли
### usasales-probe
- tools/probe.py: честный UA, один GET на endpoint, максимум 25, без обходов.
- Запуск на GitHub runner; JSON-таблица status/type/bytes/entries; не печатать HTML.
### usasales-funnel
- tools/funnel.py: read-only checkpoint; причины/источники/категории/магазины.
- Различать текущие pending и историческую воронку: отсутствующие события не выдумывать.
### usasales-coverage
- tools/coverage.py: публичный конкурент только для калибровки, не перепубликовывать.
- caught требует свидетельства покрытия, не одного успешного classify/assess.

## Сеть и эксплуатация
- Нет платных сервисов и внешнего Newegg collector без решений O1/O2.
- Не менять 24/7 loop, стратегию веток состояния или частоту коммитов без согласования.
- workflow_git.py предназначен только для disposable Actions checkout, не локального reset.
- Не считать старую ошибку billing/403 нынешним состоянием; проверять текущий run.


Уточнение владельца 2026-11-27, шаг 1: обычные карточки читаются фоном с hard deadline 6 с (прежде 2 с), отправка не ждёт. Никаких альтернатив для Best Buy 403/CamelCamelCamel. Runtime печатает commit/PARSER_VERSION и сохраняет копию строки в optional audit; merge выбирает свежую. `weight_runner_probe` — до 25 обычных URL, один GET/URL, отдельный read-only runner/artifact. PR никогда не содержит data/. O5 одобрен ON; Best Buy API и Keepa вне объёма. Последующие изменения — тесты, отдельный squash PR и проверка публичного поста; три сбойных прохода или сломанный формат требуют revert кода без reset фактов доставки.

Шаг 1, измерение GitHub #45954386923: Corsair 8/8 HTTP200 (max2.133с), но только ambiguous Weight; Amazon/агрегаторы 13 challenge из14, обходов нет. Best Buy403 не перепроверялся альтернативами. Подтверждённый вес0/22; успешный HTTP не считается найденным весом. Артефакт и реальный HTML — docs/evidence/weight-runner-2026-11-27.json и tests/fixtures/weight/corsair-runner-real.html.


Шаг 2 / O5=ON: диапазоны из config/estimate_v1.json, метка «≈ … кг (оценка по категории)», default ON; WEIGHT_ESTIMATES=0 выключает. Только измеренные package-веса уточняют диапазон (>=3 уникальных наблюдений, границы расширяются с запасом, не сужаются). Package/net provenance не содержит оценок; для комплекта полное покрытие всех компонентов обязательно, метка «≈ сумма». Unknown category остаётся неизвестной. PARSER_VERSION=6. Тесты test_estimate_ranges: диапазоны/флаг/комплекты/калибровка/validate+restart.


Шаг 3: optional weight_edits.json.gz <=400КБ/2000 записей, TTL24ч; отдельный validate/load/merge/artifact, без изменения publication_history/posted/delivery. Копируется message_id из реального receipt, сохраняется точный send payload/hash. Одна попытка редактирования только строки веса, preflight публичного превью запрещает перезапись ручной цены/ссылок. text→editMessageText, photo→editMessageCaption. Неопределённый ответ не повторяется. config/late_weight_edit.json=canary (одна попытка); штатный ON запрещён, пока public_preview_verified=false. OFF: LATE_WEIGHT_EDITS=off. После наблюдаемой реальной правки разрешён переход ON; до этого proof4 pending. Регрессии: test_weight_edits.


Шаг 4: Best Buy от curated/community агрегатора может публиковаться с явной пометкой непроверенной цены при недоступной карточке. Только основной URL/явный store+товарный кандидат, не вторичная ссылка roundup. Реальные community votes/пороги и явное противоречие магазина сохраняют силу; unvetted Best Buy не получает fast path. Best Buy403 не обходится, никакого API. RULES_VERSION=8. Замер до изменения: в сохранённых pending и audit0 доказуемо атрибутированных Best Buy; непрозрачные ссылки не считаются Best Buy наугад. Регрессии test_bestbuy_aggregator.


Шаг 5: tools/feed_probe.py — один GET на каждый из6 Tom US/UK/news и Slickdeals RSS endpoint, только отдельный GH read-only job. Никаких обходов, редиректов или выдуманных голосов; фиксируются entry_keys/реальные score-поля, новости не заменяются до доказанного parseable US deals feed. Тесты test_feed_probe.

Результат шага5, GH #45955886357: Tom US deals RSS200/50, UK200/50, news200/50. Источник tomshardware заменён на US deals (editorial, publish=True), существующий ENABLE_SOURCES сохраняется. SD computer parts / pc components / frontpage200/25; добавлены первые2 unvetted поисковые ленты. Реальный headlinefixture и was/now (synthetic) проверяют цены; «cents per GB» не превращаются в общую цену. media_thumbnail не является thumb score.


Шаг6 остановлен по результату измерения: Slickdeals RSS0/75 entries с реальным score/thumb/vote. Ничего не маппировать и не менять пороги; media_thumbnail — не голоса. Подробности docs/slickdeals-score-2026-11-27.md, regression test_feed_probe.test_thumbnails_are_not_real_community_votes.


Шаг7 Woot: официальный бесплатный Developer API, header x-api-key, feed/Computers и feed/Electronics. woot_api.fetch без WOOT_API_KEY не выполняет запрос. Адаптер не зарегистрирован в publishing loop; включение после ключа требует scheduler>=900с/2feeds (<=192/день при квоте1000). Диапазоны вариантов/App-only сохраняются как неоднозначные кандидаты, не минимальная цена. HTTP429 не повторять, ключ не логировать. Официальный пример fixtures/woot, тесты test_woot_api; подробности docs/woot-api-design.md.


Шаг8: UPCitemdb только /prod/trial, без ключей/оплаты. Probe до20 товаров, batch2, sequential lookup>=10.2с, search>=31с, максимум25 запросов, stop429/исчерпание. Старые pending не содержат GTIN: выборка получена из бесплатного поиска брендов, не объявляется покрытием текущих офферов бота. Поле weight без package/net семантики не заносится в измеренный package/net кеш. Код не активирует runtime fallback; результат станет основанием решения. Тесты test_upc_free_probe.

Результат шага8: GH #45956781056, 20/20 продуктов,12/20 с weight+unit, package/net вид не определён→0 подтверждённых pkg/net.14 запросов200,429нет. Runtime fallback не активировать по generic weight; docs/upc-weight-coverage.md.


Шаг9: по одному GET r/buildapcsales/.rss (404) и old.reddit/.rss (302), без переходов/повторов/обхода. Заявка docs/reddit-access-request.md раскрывает публичный Telegram и требует честного статуса монетизации. Не подавалась; API не активирован до явного approval и условий бесплатного доступа. Профили пользователей и полные архивы не собираются; Reddit-тексты не перепубликуются.


Шаг10: Discord — только OFF-дизайн, docs/discord-signal-design.md. Follow разрешённого announcement в свой сервер, собственный bot token и минимальные права, только сигнал→проверка магазина; никакого копирования постов. После каждого зелёного CI владелец разрешил squash merge без повторного подтверждения. Три подряд сбойных прохода/сломанный пост→git revert кода без force-push/reset фактов. proof4 требует реального нового поста/правки, не fixtures; пока нет события — pending.


Финальная регрессия O4: ProductGroup/hasVariant/isVariantOf в прямом каталоге не передают parent-weight в пакет или net. Правило уже действовало для целого HTML и теперь одинаково для source product_meta и кеша. PARSER_VERSION=7, RULES_VERSION=8; tests/test_variant_weight_safety.py. Не меняет price/publication floors.


Уточнение измерения O4: вычисленная сумма компонентов не является измеренным net/package всего товара. weight_status для суммы source=components,kind=unknown,found=false; coverage считает derived_sum отдельно, включая старые строки с этим reason. Ни формат поста, ни кеш package/net, ни floors не меняются; regression test_derived_sum_is_not_measured_net_or_package.
