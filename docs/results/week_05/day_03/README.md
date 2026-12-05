# День 23: сохранённые прогоны

2026-12-06 прочитаны четыре локальных report.json, по 10 вопросов и 80 строк каждый.
Модель rewrite: gpt-6-luna; эмбеддинги: text-embedding-3-small. Агент новых API-вызовов не делал.
Полные тексты выдач и переформулировки остаются в data/week_05/day_03/<run_id>/report.json (игнорируется Git).
Публикуемая сводка параметров, метрик и SHA-256: summary.json.

Попадание — охват одного эталонного диапазона файла. Это прокси-метрика: эталоны требуют смысловой проверки.
«Вне эталона» — не доказанный мусор. Здесь не оцениваются ответы модели и ошибки генерации Дня 22.
Прогоны не гарантируют стабильную переформулировку. Меньший top-K снижает число возвращённых фрагментов,
поэтому сравнивать только абсолютное число «вне эталона» некорректно.

## 9ee7b4b436674f52bd3acb4dfe3963cc

Порог 0.54, top-K 15 → 4.

| Индекс | Вариант | Попаданий из 10 | Вне эталона, всего |
| --- | --- | ---: | ---: |
| fixed | vector | 5 | 35 |
| fixed | filtered | 0 | 2 |
| fixed | hybrid | 6 | 34 |
| fixed | rewrite | 3 | 37 |
| structure | vector | 6 | 34 |
| structure | filtered | 1 | 3 |
| structure | hybrid | 5 | 35 |
| structure | rewrite | 5 | 35 |

## d91d8d05bfdf4872add390191762c918

Порог 0.3, top-K 10 → 5.

| Индекс | Вариант | Попаданий из 10 | Вне эталона, всего |
| --- | --- | ---: | ---: |
| fixed | vector | 5 | 45 |
| fixed | filtered | 5 | 44 |
| fixed | hybrid | 6 | 44 |
| fixed | rewrite | 3 | 47 |
| structure | vector | 6 | 44 |
| structure | filtered | 6 | 41 |
| structure | hybrid | 7 | 43 |
| structure | rewrite | 4 | 46 |

## 962d1b5160834cafa7b5f3090d14ca72

Порог 0.15, top-K 4 → 2.

| Индекс | Вариант | Попаданий из 10 | Вне эталона, всего |
| --- | --- | ---: | ---: |
| fixed | vector | 3 | 17 |
| fixed | filtered | 3 | 17 |
| fixed | hybrid | 4 | 16 |
| fixed | rewrite | 2 | 18 |
| structure | vector | 6 | 14 |
| structure | filtered | 6 | 14 |
| structure | hybrid | 7 | 13 |
| structure | rewrite | 3 | 17 |

## 690388883f9e49d1a87e410897a91fec

Порог 0.24, top-K 16 → 3.

| Индекс | Вариант | Попаданий из 10 | Вне эталона, всего |
| --- | --- | ---: | ---: |
| fixed | vector | 4 | 26 |
| fixed | filtered | 4 | 26 |
| fixed | hybrid | 6 | 24 |
| fixed | rewrite | 1 | 29 |
| structure | vector | 6 | 24 |
| structure | filtered | 6 | 24 |
| structure | hybrid | 4 | 26 |
| structure | rewrite | 5 | 25 |
