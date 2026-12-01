# Проверка после публикационных попыток

В process убраны market.prepare/verify/compare, синхронный image_resolver и HTTP-переходы для store URL. Заранее собранные feed/store данные, собственная история и свежие кеши — единственные входы решения. Cache-only Lookup.cached не запускает weight worker. Валидная горячая цена trusted агрегатора отправляется до любых verifier calls. Неизвестный вес остаётся не указан; фото берётся только готовое из источника/кеша. Неизвестные ссылки/неразобранные цены остаются штатной очередью, не угадываются.

Main после process запускает одноразовую background verification phase: отдельный child, hard alarm и parent terminate deadline8s, частичные результаты атомарно пишутся в temporary file. 403/timeout/parser failure = unknown. Сериализуются только optional market/cache поля, не checkpoint/delivery facts. Store и peer наблюдения записываются в price DB; новые результаты доступны следующему проходу. Это работа внутри существующего прохода, не новый планировщик.

Source gathering RSS/каталогов естественно предшествует process и остаётся сетевым; это не per-offer verifier path. Сохранение durable outbox перед send также остаётся. Новая фаза не задерживает уже выполненные отправки; её общий срок8s может удлинить конец прохода. Weight workers запускаются только после попыток публикации; O5/late-edit OFF, поздние сообщения не редактируются.

Старый cached store price не считается C против нового fetched offer. Fresh exact variants обязательны; неизвестный вариант/403 не даёт противоречия. Новый verification_cache ограничен64entries/500KB, TTL1d, evidence freshness15m; validate/load/merge/restart и optional corruption сохраняют protected delivery facts.

Best Buy строго /site/<slug>/<digits>.p; reviews, другие /site и /product отвергаются, включая encoded reviews. Даже легитимный новый /product route по правилу владельца уйдёт в no-direct-link queue; SKU/URL не угадываются. Никаких обходов403/CAPTCHA, alternate endpoints или платных сервисов.

Регрессии: send-before-verifier event journal в fork child, hanging verifier hard deadline, unknown cache restart/merge, cache-only link recovery, no network for unresolved links, strict Best Buy routes, stale cached contradiction, ready image/weight. Полный offline suite/compileall и GitHub CI, числа/SHA в PR. Публикационные workflow/Telegram/новые расписания не запускались.
