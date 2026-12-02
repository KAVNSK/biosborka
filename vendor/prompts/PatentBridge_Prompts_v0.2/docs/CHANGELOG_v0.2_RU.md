# Changelog — PatentBridge Prompts v0.2

1. Единый Output Envelope для всех задач; Planning больше не использует отдельный несогласованный формат.
2. Input Contract ссылается на неизменённую Scientific Data Schema.
3. Claims Sidecar в Output Schema ссылается на неизменённую Claim Schema.
4. Добавлен Evidence admissibility policy: роль источника, verification, readability и kind.
5. Добавлен `markush_handoff` как согласуемый adapter snapshot; генератор не реконструирует переменные.
6. Добавлен `unresolved_relationships` staging object для неразрешённых связей без ложного Compound ID.
7. Усилены четыре генератора:
   - Summary: разделение активности и технического результата;
   - Detailed Description: химическое разнообразие и раскрытие Markush;
   - Examples: Synthetic / Characterization / Biological;
   - Claims: claim plan, subset logic, dependency graph, feature support.
8. Разведены обязанности LLM, детерминированного валидатора и эксперта.
9. Retry policy: время и расписание задаёт приложение.
10. Добавлены 25 поведенческих сценариев и статический валидатор пакета.

## Что не заявляется
- Реальные LLM-прогоны не выполнены.
- USP1 input-only benchmark в этой сборке не запускался.
- Качество генерации и юридическая приемлемость не подтверждены.
- Схемы участников №3 и №4 не изменялись.
