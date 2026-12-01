# Corsair spam: причина и исправление

PR #26 / RULES_VERSION=10 включил merchant в безусловную trusted-ветку assess. Это открывало обычные каталожные карточки, E0 и маленькую экономию без порога категории. В read-only снимке main a54823f найдено 17 published Corsair из 29 retained published, включая цену $339.99 без was. Это неполный журнал, не полный объём канала. Runtime receipt подтверждает PARSER_VERSION=10/RULES_VERSION=10.

Новое решение владельца: прямые каталоги требуют оба порога категории, минимум $15 экономии; если категория требует больше, действует больший порог. MSRP не baseline, E0 и C не открывают merchant-публикацию. Доверенные агрегаторы сохраняют fast-policy. Никаких новых лимитов публикаций или сбросов floors.

Дополнительно обнаружено, что main оборачивал ledger.record в lambda: process не видел ledger.__self__ и не сохранял discount_evidence. Bound record_redacted сохраняет provenance и существующее редактирование секретов. Отдельный regression воспроизводит путь process -> runtime wrapper -> ledger restart.

Проверки: offline pytest/compileall, GitHub read-only review-check на финальном commit; точные числа и SHA в PR. Тесты / pushed / runtime pickup / Telegram delivery — раздельные доказательства. Старый runtime подтверждён из журнала; новый проверяется отдельно без запуска publishing workflow. Никаких сообщений Telegram, автоматизаций или ручных изменений data/. O5 и late-edit OFF.
