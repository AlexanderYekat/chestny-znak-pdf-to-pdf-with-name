# Парсер PDF и генератор ярлыков

Скрипт для извлечения кода идентификации из PDF и создания PDF-ярлыка с DataMatrix и названием товара.

## Установка

### Windows

1. Установите Python 3.8 или выше
2. Установите зависимости:

```bash
pip install -r requirements.txt
```

**Важно:** Для работы `pylibdmtx` на Windows может потребоваться установка системной библиотеки `libdmtx`. 

Варианты установки:
- Скачайте dll файлы с [GitHub releases](https://github.com/dmtx/libdmtx/releases) и добавьте их в PATH
- Или установите через conda: `conda install -c conda-forge libdmtx`

## Использование

### Базовое использование

```bash
python make_label.py --pdf test.pdf --csv ki.csv
```

### С параметрами

```bash
python make_label.py --pdf test.pdf --csv ki.csv --out label.pdf --font path/to/font.ttf --debug
```

### Параметры

- `--pdf` - Путь к входному PDF файлу (обязательно)
- `--csv` - Путь к CSV файлу с картой товаров (обязательно)
- `--out` - Путь к выходному PDF файлу (по умолчанию: out.pdf)
- `--font` - Путь к TTF шрифту для кириллицы (опционально)
- `--debug` - Режим отладки (опционально)

## CSV файл

CSV файл должен иметь следующий формат:

```csv
Код,Наименование товара
"0104645679232046215dFC*)OM-hoYu",МАСЛО МОТ.Gazpromneft   5w40 Super 1л
```

- Первый столбец - код идентификации
- Второй столбец - название товара

Кодировки поддерживаются: UTF-8, Windows-1251, CP1251.

## Поддержка кириллицы

Для корректного отображения русского текста необходимо установить TTF шрифт.

### Варианты получения шрифта:

1. **DejaVu Sans** - бесплатный шрифт с поддержкой кириллицы
   - Скачать: https://dejavu-fonts.github.io/download.html
   - Использовать файл: `DejaVuSans.ttf`

2. **Arial** - если установлен в системе
   - Обычно находится в: `C:\Windows\Fonts\arial.ttf`

3. **Другие шрифты с кириллицей**
   - Times New Roman: `C:\Windows\Fonts\times.ttf`
   - Verdana: `C:\Windows\Fonts\verdana.ttf`

### Использование:

```bash
python make_label.py --pdf test.pdf --csv ki.csv --font "C:\Windows\Fonts\arial.ttf"
```

**Важно:** Без параметра `--font` кириллические символы будут отображаться как черные квадраты.

## Тесты

Запуск тестов:

```bash
python test_extract.py
```

## Структура проекта

- `make_label.py` - основной скрипт
- `test_extract.py` - тесты извлечения текста
- `ki.csv` - файл с картой товаров
- `test.pdf` - пример входного PDF
- `requirements.txt` - зависимости

## Алгоритм работы

1. Извлекает текст из всех страниц PDF
2. Удаляет пробелы и переносы строк
3. Ищет точное совпадение в первом столбце CSV
4. Генерирует DataMatrix код
5. Создаёт PDF ярлык с DataMatrix и названием товара

## Примечания

- Скрипт использует точный поиск в CSV (без валидации GS1)
- Для кириллицы рекомендуется использовать шрифт DejaVu Sans
- При отсутствии `pylibdmtx` создаётся заглушка вместо DataMatrix

