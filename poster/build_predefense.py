"""Build the predefense presentation and copy the verified demonstration artifacts."""

import io
import json
import os
import re
import sys
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf as pdf
from PIL import Image, ImageChops
from docx import Document
from docx.oxml.ns import qn


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from patentbridge.docx_export import write_docx

WORK = ROOT / "work"
OUT = ROOT / "predefense"
RUNS = WORK / "submission_runs"
OLD, NEW, EN = (RUNS / name for name in ("first_ru", "second_ru", "second_en"))
FONT_DIR = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
INK, MUTED, TEAL, PALE, LINE = "#102442", "#466077", "#0c858b", "#e7f4f5", "#d0e0e9"
BG = "#fafcfd"


def color(hex_value):
    return tuple(int(hex_value[i:i+2], 16) / 255 for i in (1, 3, 5))


class Layout:
    def __init__(self, page, scale=1):
        self.page, self.scale = page, scale
        self.fonts = {}
        for key, file in (("normal", "arial.ttf"), ("bold", "arialbd.ttf")):
            path = FONT_DIR / file
            alias = "PBArial" + key
            page.insert_font(fontname=alias, fontfile=str(path))
            self.fonts[key] = (alias, pdf.Font(fontfile=str(path)))

    def rectangle(self, bounds):
        return pdf.Rect(*(x * self.scale for x in bounds))

    def box(self, x, y, w, h, fill, border=None, radius=0):
        rect = self.rectangle((x, y, x + w, y + h))
        self.page.draw_rect(rect, color=color(border) if border else None,
                            fill=color(fill), width=self.scale, radius=radius or None)

    def ellipse(self, bounds, fill):
        self.page.draw_oval(self.rectangle(bounds), color=None, fill=color(fill))

    def text(self, x, y, value, size, *, bold=False, ink=INK, width=None):
        alias, font = self.fonts["bold" if bold else "normal"]
        if width is not None and font.text_length(value, fontsize=size) > width:
            raise ValueError(f"Text does not fit ({width}pt): {value}")
        self.page.insert_text((x * self.scale, (y + size) * self.scale), value,
                              fontsize=size * self.scale, fontname=alias, color=color(ink))

    def wrap(self, x, y, value, size, width, *, bold=False, ink=MUTED, leading=1.38):
        _, font = self.fonts["bold" if bold else "normal"]
        for paragraph in value.split("\n"):
            line = ""
            for word in paragraph.split():
                candidate = f"{line} {word}".strip()
                if line and font.text_length(candidate, fontsize=size) > width:
                    self.text(x, y, line, size, bold=bold, ink=ink, width=width)
                    y += size * leading
                    line = word
                else:
                    line = candidate
            if line:
                self.text(x, y, line, size, bold=bold, ink=ink, width=width)
            y += size * leading
        return y

    def picture(self, x, y, w, h, stream):
        self.page.insert_image(self.rectangle((x, y, x + w, y + h)), stream=stream, keep_proportion=True)


def image_crop(path, crop=None):
    picture = Image.open(path).convert("RGB")
    if crop:
        picture = picture.crop(crop)
    background = Image.new("RGB", picture.size, "white")
    bbox = ImageChops.difference(picture, background).getbbox()
    if bbox:
        picture = picture.crop(bbox)
    stream = io.BytesIO()
    picture.save(stream, format="PNG")
    return stream.getvalue()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def runs():
    cases = {}
    for label, folder in (("Первый набор", OLD), ("Второй набор", NEW)):
        r = read(folder / "run_report.json")
        u = r["unified_markush"]
        if r["status"] != "ok" or u["observed"] != r["compounds"]:
            raise ValueError(f"Unverified run: {label}")
        cases[label] = {"compounds": r["compounds"], "formulas": u["variants"],
                        "ocr_images": r["images"], "assays": r["assay_counts"],
                        "pk_compounds": r["pk_compounds"], "model_remarks": r["model_review_items"],
                        "claims_status": r["claims_status"]}
    return cases


VISUALS = WORK / "predefense_slides"
WHITE, AQUA = "#ffffff", "#d9eff1"
COLUMNS = (54, 648)
DECK_FILE = "01_Презентация_PatentBridge.pdf"


def icon(p, name, x, y, size=34):
    shapes = {
        "folder": [[(2, 8), (2, 27), (30, 27), (30, 11), (17, 11), (13, 6), (2, 6), (2, 8)]],
        "upload": [[(3, 21), (3, 28), (29, 28), (29, 21)], [(16, 23), (16, 4)], [(8, 12), (16, 4), (24, 12)]],
        "structure": [[(16, 2), (28, 9), (28, 23), (16, 30), (4, 23), (4, 9), (16, 2)],
                      [(16, 2), (16, 16), (4, 23)], [(16, 16), (28, 23)]],
        "formula": [[(10, 4), (4, 4), (4, 28), (10, 28)], [(22, 4), (28, 4), (28, 28), (22, 28)],
                    [(12, 12), (20, 20)], [(12, 20), (20, 12)]],
        "check": [[(16, 2), (28, 6), (27, 18), (23, 25), (16, 30), (9, 25), (5, 18), (4, 6), (16, 2)],
                  [(10, 15), (14, 19), (22, 11)]],
        "document": [[(6, 2), (20, 2), (26, 8), (26, 30), (6, 30), (6, 2)],
                     [(20, 2), (20, 8), (26, 8)], [(11, 14), (21, 14)], [(11, 20), (21, 20)], [(11, 25), (19, 25)]],
        "next": [[(3, 29), (12, 17), (17, 22), (28, 7)], [(19, 7), (28, 7), (28, 16)]],
    }
    for path in shapes[name]:
        p.page.draw_polyline([(x + size * px / 32, y + size * py / 32) for px, py in path],
                             color=color(TEAL), width=2)


def slide(deck, title, subtitle, number, *, stage=None):
    p = Layout(deck.new_page(width=1280, height=720))
    p.box(0, 0, 1280, 720, BG)
    p.ellipse((914, -336, 1450, 82), AQUA)
    p.ellipse((-380, 703, 432, 805), AQUA)
    p.ellipse((990, 703, 1460, 805), AQUA)
    ref = VISUALS / "reference.png"
    if ref.is_file():
        with Image.open(ref) as image:
            left = image.crop((31, 12, 222, 52)).convert("RGB")
            right = image.crop((1045, 11, 1255, 49)).convert("RGB")
            for mark, x, y, w, h in ((left, 53, 26, 142, 31), (right, 1054, 23, 173, 33)):
                if x > 1000:
                    p.box(x - 5, y - 3, w + 10, h + 6, "#e5f4f4", radius=.20)
                stream = io.BytesIO()
                mark.save(stream, format="PNG")
                p.picture(x, y, w, h, stream.getvalue())
    else:
        p.text(54, 29, "BioChamp", 22, bold=True)
        p.text(1054, 27, "PatentBridge AI", 22, bold=True, ink=TEAL)
    p.text(54, 76, title, 46, bold=True, width=1172)
    if p.wrap(55, 142, subtitle, 23, 1170) > 200:
        raise ValueError(f"Subtitle overflow: {title}")
    p.box(54, 666, 1172, 1, LINE)
    p.text(54, 679, "Предзащита BioChamp", 14, ink=MUTED)
    if stage:
        p.text(492, 678, stage, 14, ink=TEAL, bold=True, width=540)
    if number != 1:
        p.text(1193, 678, f"{number:02}", 15, bold=True)
    return p


def panel(p, x, y, w, h, title, symbol=None):
    p.box(x, y, w, h, WHITE, LINE, radius=.045)
    p.box(x + 12, y + 11, w - 24, 46, PALE, radius=.14)
    if symbol:
        icon(p, symbol, x + 24, y + 20, 27)
    inset = 64 if symbol else 26
    p.text(x + inset, y + 19, title, 23, bold=True, width=w - inset - 16)


def point(p, x, y, w, title, body, *, size=20):
    y = p.wrap(x, y, title, size + 2, w, bold=True, ink=INK, leading=1.16)
    return p.wrap(x, y + 6, body, size, w, leading=1.24)


def highlight(p, title, body):
    p.box(54, 576, 1172, 69, PALE, radius=.09)
    icon(p, "check", 71, 594, 32)
    p.text(120, 586, title, 20, bold=True, ink=TEAL, width=1084)
    p.text(120, 614, body, 19, width=1084)


def figures(p, path, x, y, w, h, crop=None):
    if not path.is_file():
        raise FileNotFoundError(f"Missing presentation evidence: {path}")
    p.picture(x, y, w, h, image_crop(path, crop))


def claim_preview(path):
    with pdf.open(path) as source:
        for page in source:
            hits = page.search_for("1. A compound of Formula (I)")
            if hits:
                rectangle = pdf.Rect(65, max(0, hits[0].y0 - 20), page.rect.width - 55,
                                     min(page.rect.height, hits[0].y0 + 65))
                return page.get_pixmap(matrix=pdf.Matrix(2.4, 2.4), clip=rectangle, alpha=False).tobytes()
    raise ValueError(f"{path}: independent claim not found")


def make_deck(cases, imported, recommendations):
    first, second = cases.values()
    verified = (
        first["compounds"], second["compounds"],
        first["formulas"]["narrow"]["total"], second["formulas"]["narrow"]["total"],
        first["ocr_images"], second["ocr_images"],
    )
    if verified != (15, 32, 15, 32, 15, 0):
        raise ValueError(f"Figures and narration need review for changed runs: {verified}")
    deck = pdf.open()

    p = slide(deck, "PatentBridge AI",
              "От лабораторных данных к проекту патентной заявки на биологически активные соединения", 1)
    panel(p, 54, 195, 570, 252, "Задача", "folder")
    p.wrap(81, 268, "У одного соединения структура, методика синтеза и результаты экспериментов часто находятся в разных файлах.", 26, 511, ink=INK, leading=1.24)
    p.wrap(81, 383, "Чтобы подготовить заявку, эти записи нужно сопоставить и проверить.", 22, 495, leading=1.2)
    p.box(648, 195, 578, 252, WHITE, LINE, radius=.04)
    figures(p, OLD / "figures/structures/compound_10.png", 691, 219, 492, 171)
    p.text(675, 408, "Пример структуры из первого набора", 19, ink=MUTED)
    steps = [("Материалы", "folder"), ("Структуры", "structure"), ("Формулы Маркуша", "formula"),
             ("Проверка", "check"), ("Документы", "document")]
    for index, (caption, symbol) in enumerate(steps):
        x = 54 + index * 239
        p.box(x, 469, 216, 92, WHITE, LINE, radius=.09)
        icon(p, symbol, x + 91, 480, 31)
        p.text(x + 14, 526, caption, 19, bold=True, width=190)
        if index < len(steps) - 1:
            p.page.draw_polyline([(x + 221, 510), (x + 232, 510), (x + 228, 506),
                                  (x + 232, 510), (x + 228, 514)], color=color(TEAL), width=2)
    highlight(p, "Подход", "Проверяем связи между структурой, экспериментом и пунктом формулы до выпуска черновика.")

    p = slide(deck, "Входные данные",
              "У структуры, измерения и текста свой источник. Сервис связывает их по идентификатору соединения.", 2,
              stage="Материалы")
    cards = (
        ("Структуры", "structure", "SDF", "Файл задаёт атомы и связи. По нему сверяем результат распознавания."),
        ("Эксперименты", "folder", "XLSX", "Таблица содержит результаты измерений и может включать рисунки химических структур."),
        ("Лабораторные записки", "document", "DOCX", "Из записок извлекаются описания синтеза и испытаний, а также ссылки на номера соединений."),
    )
    for i, (heading, symbol, ext, detail) in enumerate(cards):
        x = 54 + 396 * i
        panel(p, x, 193, 380, 353, heading, symbol)
        p.box(x + 24, 266, 76, 33, PALE, radius=.16)
        p.text(x + 34, 272, ext, 17, bold=True, ink=TEAL)
        p.wrap(x + 24, 314, detail, 23, 332, leading=1.24)
    figures(p, OLD / "figures/structures/compound_1.png", 80, 421, 318, 98)
    image = next((OLD / "structure_images").glob("*/sheet_001/image_0001.png"))
    figures(p, image, 476, 421, 326, 98)
    p.text(874, 447, "Дополнительные материалы", 18, bold=True)
    p.wrap(874, 473, "Проверка hERG, фармакокинетика и аналитические методы.", 18, 322, leading=1.15)
    highlight(p, "Прослеживаемость", "У извлечённой записи сохраняется ссылка на её место в источнике.")

    p = slide(deck, "Загрузка в веб-интерфейсе",
              "Пользователь ведёт проект на пяти экранах, от загрузки файлов до скачивания документов.", 3,
              stage="Материалы")
    panel(p, 54, 193, 756, 363, "Экран «Материалы»", "upload")
    figures(p, VISUALS / "materials.png", 72, 262, 719, 248)
    p.text(77, 521, "Интерфейс с выбранными файлами первого набора", 16, ink=MUTED)
    panel(p, 829, 193, 397, 363, "Действия пользователя")
    point(p, 854, 268, 343, "Приложить файлы", "Структуры, таблица активности и две лабораторные записки.")
    point(p, 854, 363, 343, "Выбрать параметры", "Язык заявки, пороги активности и подключение DeepSeek.")
    p.wrap(854, 479, "Техническая задача и результат вводятся отдельными полями.", 19, 343, leading=1.2)
    highlight(p, "Настройки в форме", "Из формы можно загрузить данные и перейти к проверке результата.")

    p = slide(deck, "Химическая обработка",
              "Сервис нормализует структуры, сверяет рисунки и группирует родственные соединения.", 4,
              stage="Структуры")
    panel(p, 54, 193, 755, 361, "Экран «Структуры»", "structure")
    figures(p, VISUALS / "structures.png", 74, 257, 715, 78)
    p.text(80, 340, "Пример карточки с расхождением", 19, bold=True)
    figures(p, VISUALS / "image_review.png", 77, 371, 709, 160, (0, 0, 1170, 667))
    panel(p, 829, 193, 397, 361, "Что делает сервис")
    point(p, 854, 266, 339, "Сверяет два источника", "Модели MolScribe и DECIMER читают рисунок. Сервис сверяет ответ со структурой SDF.")
    point(p, 854, 401, 339, "Запрашивает сверку", "При наличии только рисунка пользователь проверяет или исправляет запись структуры.")
    highlight(p, "11 из 15 рисунков совпали с SDF в первом наборе",
              "Четыре рисунка потребовали сверки. Все исходные структуры SDF сохранились.")

    p = slide(deck, "Единая формула Маркуша",
              "Формула описывает общие фрагменты и указывает, какие варианты могут занимать переменные позиции.", 5,
              stage="Формулы Маркуша")
    for x, label, data, folder in zip(COLUMNS, ("Первый набор", "Второй набор"), (first, second), (OLD, NEW)):
        panel(p, x, 193, 578, 285, label, "formula")
        figures(p, folder / "unified_narrow.png", x + 31, 256, 514, 105, (20, 65, 750, 281))
        p.text(x + 33, 365, "Число структур по уровням охвата", 16, ink=MUTED)
        for index, (key, caption) in enumerate((("narrow", "Узкая"), ("medium", "Средняя"), ("broad", "Широкая"))):
            left = x + 29 + index * 177
            p.box(left, 386, 162, 73, PALE if index == 0 else BG, radius=.10)
            p.text(left + 12, 391, str(data["formulas"][key]["total"]), 30, ink=TEAL, bold=True)
            p.text(left + 12, 430, caption, 17)
    figures(p, VISUALS / "formulas.png", 72, 494, 1136, 59)
    highlight(p, "Узкие формулы восстановили 15 из 15 и 32 из 32 исходных структур",
              "Семейства доступны отдельно. Новые сочетания средней и широкой формул помечаются как гипотезы.")

    p = slide(deck, "Научно-патентная валидация",
              "Эксперт видит, какие данные подтверждают пример или пункт, и где нужна дополнительная проверка.", 6,
              stage="Проверка")
    panel(p, 54, 193, 578, 363, "Матрица свидетельств", "check")
    figures(p, VISUALS / "matrix.png", 78, 266, 528, 72, (0, 0, 895, 126))
    point(p, 79, 347, 518, "Связь с экспериментом", "Для каждого примера видно, есть ли структура, методика синтеза и данные об активности.")
    point(p, 79, 452, 518, "Проверка пунктов формулы", "Сервис сверяет охват со структурами и отмечает пробелы в данных.")
    panel(p, 648, 193, 578, 363, "Предшествующий уровень техники", "folder")
    point(p, 672, 266, 529, "Получение публикаций", "Поиск по заголовкам и рефератам через EPO OPS или импорт находок из других источников.")
    point(p, 672, 365, 529, "Предварительная оценка", "DeepSeek подсказывает, какой абзац публичного источника сверить с признаками пункта.")
    p.box(672, 467, 529, 62, PALE, radius=.12)
    public = imported["unique_publications"]
    advice = len(recommendations["recommendations"])
    p.text(691, 486, f"Тест импорта: {public} публикации, {advice} рекомендации", 19, bold=True, ink=TEAL, width=491)
    highlight(p, "Заключение о новизне даёт патентный специалист",
              "Проверен импорт публичных находок. Живой запрос к EPO требует учётных данных.")

    p = slide(deck, "Генерация документов",
              "Сервис собирает редактируемый проект заявки из структурированных данных и результатов проверки.", 7,
              stage="Документы")
    panel(p, 54, 193, 722, 364, "Экран «Документы»", "document")
    figures(p, VISUALS / "downloads.png", 79, 267, 667, 70, (0, 0, 1256, 129))
    point(p, 79, 350, 669, "Проект патентной заявки · DOCX",
          "Область техники, уровень техники, сущность изобретения, подробное описание, примеры и проекты пунктов.")
    point(p, 79, 456, 669, "Внутренний отчёт · DOCX",
          "Свидетельства, обнаруженные пробелы и замечания для научной редакции.")
    panel(p, 793, 193, 433, 364, "Язык и модель")
    point(p, 818, 267, 380, "Русский или английский", "Английский проект включает независимый пункт по узкой формуле.")
    point(p, 818, 397, 380, "DeepSeek по выбору", "Модель проверяет черновик и предлагает уточнения. Структурный охват вычисляется отдельно.")
    highlight(p, "Готово к экспертной редакции", "В обоих прогонах получены DOCX и замечания DeepSeek.")

    p = slide(deck, "Что получили на двух наборах",
              "Материалы обоих наборов обработали до DOCX и проверили обратной сборкой узкой формулы.", 8,
              stage="Результаты проверки")
    for x, title, data in zip(COLUMNS, ("Первый набор", "Второй набор"), (first, second)):
        panel(p, x, 193, 578, 181, title, "document")
        p.text(x + 24, 264, str(data["compounds"]), 43, bold=True, ink=TEAL)
        p.text(x + 105, 278, "структур в проекте заявки", 23, bold=True)
        p.text(x + 27, 332, f"Русский DOCX и {data['model_remarks']} замечаний DeepSeek", 19)
    panel(p, 54, 391, 578, 163, "Как проверили", "check")
    p.wrap(81, 458, "Собрали молекулы обратно из узкой формулы и сопоставили их с исходными структурами.", 22, 510, leading=1.18)
    panel(p, 648, 391, 578, 163, "Английский проект по второму набору", "document")
    p.picture(674, 456, 523, 78, claim_preview(EN / "application.pdf"))
    highlight(p, "Английские структурные пункты", "Независимый пункт охватывает 32 входные структуры. Зависимые уточняют отдельные соединения.")

    p = slide(deck, "Распределение ролей",
              "Команда объединила химический анализ, научную проверку и подготовку патентных документов.", 9)
    roles = [
        ("Интеграция", "Архитектура, единый формат данных, сборка модулей и проверка системы.", "structure"),
        ("Интерфейс", "Сценарий работы пользователя, экраны проекта, просмотр и экспорт.", "upload"),
        ("Химический анализ", "Обработка структур, распознавание рисунков и формулы Маркуша.", "formula"),
        ("Научная проверка", "Матрица свидетельств, правила согласованности и выявление пробелов.", "check"),
        ("Патентная часть", "Разделы заявки и правила проверки обоснованности пунктов.", "document"),
    ]
    for index, (heading, detail, symbol) in enumerate(roles):
        y = 193 + index * 87
        p.box(54, y, 1172, 74, WHITE if index % 2 else PALE, LINE, radius=.11)
        icon(p, symbol, 75, y + 20, 33)
        p.text(124, y + 15, f"Участник {index + 1}", 21, ink=TEAL, bold=True)
        p.text(280, y + 14, heading, 24, bold=True, width=283)
        p.wrap(577, y + 18, detail, 20, 614, leading=1.16)

    p = slide(deck, "Планы развития",
              "Следующий этап проверяет качество на новых материалах и сокращает объём ручной сверки.", 10)
    plans = [
        ("Поиск по структурам", "folder", "Дополнить текстовый поиск поиском сходных структур и отработать живой запрос к EPO OPS.", "Эксперт быстрее найдёт относящиеся к заявке публикации."),
        ("Сложные рисунки", "structure", "Отдельно оценить наборы без SDF и улучшить распознавание каркасных соединений.", "Сверка человеком остаётся доступной из карточки."),
        ("Патентная редакция", "document", "Проверить правовую форму пунктов о композиции и применении на пилоте с патентными специалистами.", "Пилот покажет, где требуется дополнительное раскрытие."),
    ]
    for index, (heading, symbol, plan, outcome) in enumerate(plans):
        x = 54 + 396 * index
        panel(p, x, 193, 380, 363, heading, symbol)
        p.wrap(x + 25, 276, plan, 24, 326, ink=INK, leading=1.2)
        p.box(x + 23, 447, 334, 85, PALE, radius=.10)
        p.wrap(x + 36, 461, outcome, 20, 303, leading=1.2)
    highlight(p, "Применение", "Химики и патентные специалисты могут использовать проект как основу совместной редакции.")

    deck.set_metadata({"title": "PatentBridge AI. Предзащита", "author": "PatentBridge AI",
                       "subject": "Сценарий работы и результаты проверки на двух наборах"})
    deck.subset_fonts()
    deck.save(OUT / DECK_FILE, garbage=4, deflate=True)
    deck.close()


def rebuild_application(folder, path, figures, reference, expected, pct=None):
    draft = read(folder / "draft.json")
    narrow = read(folder / "unified_narrow.json")
    if narrow["status"] != "EXACT_SHARED_TEMPLATE" or len(narrow["allowed"]) != expected:
        raise ValueError(f"{path.name}: expected a verified unified formula for {expected} compounds")
    write_docx(
        path, draft, read(folder / "bundle.json"), read(folder / "markush_slots.json"), figures,
        cspe_dir=folder / "cspe", unified=narrow, pct_claims=pct,
    )
    document = Document(path)
    paragraphs = document.paragraphs
    title = "Unified narrow Markush formula" if pct else "Единая узкая формула Маркуша"
    claim_title = "Claims" if pct else "Формула изобретения"
    headings = {paragraph.text: i for i, paragraph in enumerate(paragraphs)
                if paragraph.style.name.startswith("Heading")}
    required = (
        ("Abstract", "Technical field", "Background", "Summary", "Detailed description", "Examples")
        if pct else ("Реферат", "Область техники", "Уровень техники", "Сущность изобретения",
                     "Подробное описание", "Примеры осуществления")
    )
    if any(heading not in headings for heading in (*required, title, claim_title)):
        raise ValueError(f"{path.name}: required headings missing")
    reference_image = Image.open(io.BytesIO(image_crop(reference, (20, 65, 750, 281))))
    claims = [(i, paragraph.text) for i, paragraph in enumerate(paragraphs[headings[claim_title]+1:], headings[claim_title]+1)
              if re.match(r"^\d+\.\s", paragraph.text)]
    expected_claims = (pct["claims"] if pct else
                       [item for item in draft.get("claim_candidates", [])
                        if item.get("type") not in {"COMPOSITION", "THERAPEUTIC_USE"}
                        or (item.get("proposal_only") and item.get("validation_decision") != "BLOCK")])
    if not expected_claims or [text for _, text in claims] != [item["text"] for item in expected_claims]:
        raise ValueError(f"{path.name}: unexpected or missing claims")
    if pct and any(re.search(r"[\u0400-\u052f]", paragraph.text) for paragraph in paragraphs):
        raise ValueError(f"{path.name}: untranslated text remains")
    if pct and any(re.search(r"[\u0400-\u052f]", cell.text)
                   for table in document.tables for row in table.rows for cell in row.cells):
        raise ValueError(f"{path.name}: untranslated table remains")
    for index in (headings[title], *([claims[0][0]] if pct else [])):
        images = paragraphs[index + 1]._p.xpath(".//a:blip")
        if len(images) != 1:
            raise ValueError(f"{path.name}: unified scaffold is missing")
        blob = document.part.related_parts[images[0].get(qn("r:embed"))].blob
        diagram = Image.open(io.BytesIO(blob)).convert("RGB")
        if diagram.size != reference_image.size or ImageChops.difference(diagram, reference_image).getbbox():
            raise ValueError(f"{path.name}: unified scaffold differs from the presentation")
    description_headers = ("Compound", "Fragment combination") if pct else ("Соединение", "Сочетание фрагментов")
    expected_tables = {description_headers: [" / ".join(choice) for choice in narrow["allowed"].values()]}
    if pct:
        expected_tables[("Permitted ordered combinations for claim 1",)] = [
            " / ".join(entry["fragments"]) for entry in pct["structural_scope"]["allowed"]
        ]
    for table in document.tables:
        headers = tuple(cell.text for cell in table.rows[0].cells)
        if headers not in expected_tables:
            continue
        rows = list(table.rows)[1:]
        if [row.cells[-1].text for row in rows] != expected_tables[headers]:
            raise ValueError(f"{path.name}: unexpected structural combinations")
        if headers == description_headers and any(row.cells[0].text in {"", "—"} for row in rows):
            raise ValueError(f"{path.name}: missing compound reference for a structural combination")
        del expected_tables[headers]
    if expected_tables:
        raise ValueError(f"{path.name}: missing table of permitted combinations")


def main():
    OUT.mkdir(exist_ok=True)
    results = OUT / "Прогоны"
    results.mkdir(exist_ok=True)
    summaries = runs()
    pct = read(EN / "pct_claims.json")
    expected_types = {"COMPOUND_GENUS", "COMPOUND_SPECIFIC", "COMPOSITION", "THERAPEUTIC_USE"}
    if len(pct["structural_scope"]["allowed"]) != 32 or {row["type"] for row in pct["claims"]} != expected_types:
        raise ValueError("The English claims do not contain the expected scope and types.")
    audit = read(EN / "prior_art_audit.json")
    imported = audit["imported_results"]
    recommendations = audit["model_recommendations"]
    make_deck(summaries, imported, recommendations)
    packaged = []
    with TemporaryDirectory(dir=OUT) as directory:
        stage = Path(directory)
        for folder, name, reference, expected, claim in (
            (OLD, "Организаторы_15_RU.docx", OLD, 15, None),
            (NEW, "Химрар2_32_RU.docx", NEW, 32, None),
            (EN, "Химрар2_32_PCT_EN.docx", NEW, 32, pct),
        ):
            rebuild_application(folder, stage / name, stage / Path(name).stem,
                                reference / "unified_narrow.png", expected, claim)
            packaged.append(name)
        for name in packaged:
            copy2(stage / name, results / name)
    for folder, stem in ((OLD, "Организаторы_15"), (NEW, "Химрар2_32")):
        for mode, name in (("narrow", "узкая"), ("medium", "средняя"), ("broad", "широкая")):
            filename = f"{stem}_Маркуш_{name}.png"
            copy2(folder / f"unified_{mode}.png", results / filename)
            packaged.append(filename)
    summary_name = "Результаты_и_поиск.json"
    (results / summary_name).write_text(json.dumps({
        "organizer_runs": summaries,
        "pct": {"claims": len(pct["claims"]), "structures": 32, "status": pct["status"],
                "claim_types": [claim["type"] for claim in pct["claims"]],
                "translation": read(EN / "run_report.json")["english_translation"]},
        "publications": imported["hits"], "model_recommendations": recommendations,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    packaged.append(summary_name)
    with ZipFile(OUT / "04_Материалы_прогонов.zip", "w", compression=ZIP_DEFLATED) as archive:
        for filename in sorted(packaged):
            path = results / filename
            archive.write(path, path.relative_to(OUT))
    copy2(OUT / "04_Материалы_прогонов.zip", ROOT / "results" / "patentbridge-organizer-results.zip")
    (OUT / "Состав_пакета.txt").write_text(
        "01 — презентация для выступления на 3 минуты.\n"
        "04 — архив с приложениями для загрузки на платформу.\n"
        "В папке «Прогоны» лежит распакованная копия приложений: проекты DOCX, PNG и сводка JSON.\n"
        "Файл «Сценарий_для_команды.md» предназначен для репетиции.\n"
        "Проекты документов предназначены для экспертной проверки.\n", encoding="utf-8")
    demo = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")
    speech = demo.split("## Речь на 3 минуты", 1)[1].split("## Сверка ТЗ", 1)[0].strip()
    (OUT / "Сценарий_для_команды.md").write_text("# Речь на 3 минуты\n\n" + speech + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
