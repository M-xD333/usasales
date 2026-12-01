# Приёмка исправлений аудита usasales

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


Текущая offline-задача 2026-11-27 отменяет прежние разрешения на production merge/правки и автоматизации. O5 и late-edit закрыты до отдельного решения; ниже также сохранена история предыдущих фаз.

Регрессии проверяются без внешних магазинов и Telegram: сетевые ответы воспроизводятся фикстурами, Git-конфликты — настоящими временными репозиториями. Исходный `results.json` содержит наблюдения старого поведения, а не тестовые утверждения; ниже каждому из его 24 сценариев сопоставлена проверка желаемого результата. Все тесты запускаются через `python -m pytest -q`.

| Сценарий исходного results.json | Требуемый результат | Проверка в tests/ |
|---|---|---|
| coupon_amount | $100 − $20 = $80; уже итоговая сумма не уменьшается повторно | test_regressions.PriceRegression.test_coupon_arithmetic_and_already_final_price |
| 90_percent_discount | Trusted — сразу с предупреждением; unvetted — hold | PriceRegression.test_extreme_merchant_published_immediately_with_warning |
| verified_coupon | MPN сохраняется, подтверждённые $80 публикуются | PriceRegression.test_coupon_identity_is_independent_of_eligibility; test_confirmed_coupon_publishes_correct_final_price |
| repeat_after_3_days | По уточнённому правилу от 2026-11-09 прежняя цена блокируется и после 24 часов | QueueRegression.test_same_price_is_blocked_after_legacy_duplicate_window |
| reclassified_same_price | Исправленная категория переоценивается | QueueRegression.test_corrected_category_reassessed_at_same_price |
| no_tradein | Отрицание не создаёт условную цену | PriceRegression.test_negations_and_actual_condition |
| hardware_with_accessory | Главный товар сохраняет категорию | PriceRegression.test_free_accessories_do_not_replace_primary_category |
| transient_delivery_pending | Очередь переживает ошибку и пустую следующую ленту | QueueRegression.test_temporary_delivery_survives_empty_next_feed |
| first_checkpoint_pending_tail | Весь хвост сохранён до отправки | QueueRegression.test_entire_tail_saved_before_first_delivery_and_fatal_error |
| cached_old_price | Новая цена обходит кэш, включая добавление в process | PriceRegression.test_changed_price_forces_refresh; LastMileRegression.test_process_refreshes_changed_price_after_queue_cache_add |
| unverified_msrp | Явное отсутствие товара не преодолевается MSRP | PriceRegression.test_structured_condition_and_stock_take_precedence |
| expired_enters_history | Старое/expired наблюдение не добавляется как свежее | QueueRegression.test_expired_observation_never_contaminates_baseline |
| unknown_shipping | Без доставки рыночное сравнение не подтверждается; запись остаётся pending | AdditionalAuditRegression.test_unknown_shipping_is_pending_not_final_rejection |
| search_starvation | Все 20 товаров получают запрос за пять проходов | PriceRegression.test_twenty_products_all_searched_in_five_cycles |
| music_store_allowlist | Товар Sweetwater разрешён; поиск и корзина запрещены | SafeRedirectRegression.test_music_links_allowed_but_search_and_cart_rejected |
| condition_mismatch | Структурированное Refurbished имеет приоритет | PriceRegression.test_structured_condition_and_stock_take_precedence |
| fetch_deadline | Реальное завершение зависшего дочернего процесса | SafeRedirectRegression.test_hung_source_cannot_hold_whole_cycle |
| null_state | Ошибка вместо обнуления; валидная резервная копия восстанавливается | CheckpointRegression.test_null_legacy_state_raises_instead_of_reset; test_corrupt_primary_recovers_valid_previous_generation |
| remote_state_overwritten | Объединение отправок при конкурентном push | test_workflow_git.RunnerSyncTests.test_concurrent_delivery_records_survive_push_race |
| valid_mpn_rejected | Короткие и числовые структурированные MPN принимаются | PriceRegression.test_short_and_numeric_structured_mpn; AdditionalAuditRegression.test_structured_parser_keeps_short_mpn |
| wrong_direct_candidate | Прямая ссылка основного товара сохраняет приоритет | QueueRegression.test_primary_product_link_wins_over_secondary_link |
| canonical_redirect_rejected | Безопасный 301 проходит; внешний/HTTP запрещён, переходы ограничены | SafeRedirectRegression.test_same_store_canonical_redirect_followed; test_external_or_insecure_redirect_never_fetched; test_redirect_chain_is_bounded |
| conflicting_markup_product_dropped | Каталог сохраняет неоднозначную карточку для перепроверки без выбора цены наугад | AdditionalAuditRegression.test_conflicting_catalog_prices_retained_for_verification |
| stale_pending_overrides_fresh | $400 заменяет $500 и публикуется; старый quote не побеждает | QueueRegression.test_fresh_400_replaces_pending_500_and_is_published; test_old_quote_cannot_replace_new |

Дополнительно проверяются: отсутствие повтора при росте/возврате к прежней цене, версия правил, 429 с длинным retry_after, сохранение sending до запроса, неопределённая доставка, корректность HTML, атомарность при падении экспорта, канонический artifact без совместимых экспортов, конкурентное изменение только history, нулевой расход поисковой квоты, разрешённые купонные виджеты, сохранение pending вопреки старому processed.

## Границы проверки

Тесты подтверждают логику на воспроизводимых входах. Они не гарантируют доступность Amazon/Newegg с IP GitHub Actions, актуальность купонов вне проверенной карточки или изображение в предпросмотре Telegram. Неизвестные данные остаются поводом для повторной проверки. Строгое совпадение версии товара и требование двух независимых магазинов для рыночного сравнения сохранены; MSRP не превращается в рыночную котировку. Категории `pixel` и `music_gear` сохранены для совместимости правил и истории.


## Уточнение 2026-11-09: ежедневные повторы

Прежнее требование разрешать повтор одинаковой акции после TTL заменено: время само по себе не делает предложение новым. `tests/test_publication_history.py` проверяет дни 1/2/3/7/30, более низкую цену, запрет более высокой и возврата к прежней, смену ленты/ID/заголовка/меток URL, два одинаковых товара в одном проходе, старые записи `posted`, разные варианты/состояние, сбой доставки, перезапуск и конкурентное Git-слияние постоянной истории.


## O4: вес упаковки, 2026-11-27

Shipping Weight теперь разрешён и приоритетен; прежняя политика исключения упаковки отменена владельцем. Package/net не смешиваются, каждое значение имеет единицу и происхождение. Ожидание карточки не задерживает отправку; неизвестный вес сохраняет публикацию.

| Сценарий | Требование | Регрессия |
|---|---|---|
| package vs net | Package приоритетен; net явно «без упаковки» | test_package_weight.test_explicit_field_names; test_dry_run_five_cases_and_photo_fallback |
| Amazon Package Dimensions | Только масса после `;`, не размеры/диапазоны | test_amazon_package_dimensions_not_dimensions_and_bullets_both_kinds |
| ambiguity/challenge | Не выдумывать вес, не обходить защиту | test_ambiguous_unitless_conflicting_and_variants_stay_unknown; test_real_html_fragments_and_compound_mass_are_not_mislabelled |
| bundle | Только полный набор, подпись «сумма комплектующих» | test_dry_run_five_cases_and_photo_fallback |
| O5 | Оценки OFF, явная маркировка при включении | test_estimates_require_explicit_switch_after_test_approval |
| deadline | Hung lookup не задерживает mock-доставку | test_lookup_hard_deadline_and_publication_never_waits |
| knowledge | <=500 КБ, restart, package/net раздельно, строгие варианты | test_knowledge_size_cap_and_merge; test_knowledge_restart_cross_store_separate_kinds_and_variant_safety |
| state | validate/load/merge, статус аудита, старые строки unmeasured | test_state_validate_restart_merge_and_weight_audit |
| Git | Два писателя и повреждённый необязательный кеш не трогают posted | test_workflow_git.RunnerSyncTests.test_weight_knowledge_concurrent_merge_and_corrupt_optional_snapshot |

API и редактирование отправленных постов — дизайн, без запросов/изменений Telegram. Обычные business-пороги, posted, delivery и publication_history floors не меняются. PARSER_VERSION=5, RULES_VERSION=7.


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


Шаг10: Discord OFF-дизайн, собственный bot token/Follow, никакого runtime/пользовательских токенов или перепубликации. Реальное событие Telegram ещё необходимо для proof4; зелёные тесты/merge не подменяют его. Текущий отчёт docs/owner-steps-2026-11-27.md.


Финальная регрессия O4: ProductGroup/hasVariant/isVariantOf в прямом каталоге не передают parent-weight в пакет или net. Правило уже действовало для целого HTML и теперь одинаково для source product_meta и кеша. PARSER_VERSION=7, RULES_VERSION=8; tests/test_variant_weight_safety.py. Не меняет price/publication floors.


Уточнение измерения O4: вычисленная сумма компонентов не является измеренным net/package всего товара. weight_status для суммы source=components,kind=unknown,found=false; coverage считает derived_sum отдельно, включая старые строки с этим reason. Ни формат поста, ни кеш package/net, ни floors не меняются; regression test_derived_sum_is_not_measured_net_or_package.


## Offline-приёмка без публикаций, 2026-11-27

| Правило | Регрессия tests/test_offline_owner_rules.py |
|---|---|
| Owner lock сильнее ENV и public-preview flag | test_owner_gates_block_environment_and_preview; test_invalid_policy_never_grants_approval |
| Заблокированный O5 не запрашивает даже category estimate | test_locked_o5_does_not_request_category_estimates |
| Generic UPC не становится net/pkg и не активируется runtime | test_upc_untyped_weight_cannot_enter_runtime_cache |
| Best Buy не угадывает причину недоступности | test_bestbuy_unavailable_label_does_not_guess_network_or_history |
| Все пять подписей веса различимы | test_weight_display_kinds_are_exclusive (5 cases) |
| Canary только до24ч, не в/после границы | test_canary_24_hour_window_strict (4 cases); test_preflight_crossing_deadline_prevents_attempt; test_stale_cycle_timestamp_cannot_extend_real_24_hour_window |
| Только подтверждённая provenance | test_edit_requires_valid_measured_provenance |
| Строго weight-line, без изменения названия/цены/URL | test_edit_changes_exact_weight_line_not_title_price_or_link |

Предыдущие test_weight_edits сохраняют проверки one-attempt/restart/timeout, TTL/size cap и preflight ручных изменений. Полный suite исполняется с DRY_RUN=1 и HTTP guard, fixtures в temporary directories; реальных receipts/постов не создаётся. Линтер не подменять compileall: отдельный линтер в репозитории не настроен.
