"""Build the three submission PDFs and copy the verified demonstration artifacts."""

import io
import json
import os
from pathlib import Path
from shutil import copy2
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf as pdf
from PIL import Image, ImageChops


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
OUT = ROOT / "predefense"
OLD, NEW = WORK / "demo_old15", WORK / "demo_new32_final"
EN = WORK / "pct_demo" / "chimrar2_en_verified_2026-12-04"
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
    for label, folder in (("Исходный набор", OLD), ("Химрар2", NEW)):
        r = read(folder / "run_report.json")
        u = r["unified_markush"]
        if r["status"] != "ok" or u["observed"] != r["compounds"]:
            raise ValueError(f"Unverified run: {label}")
        cases[label] = {"compounds": r["compounds"], "formulas": u["variants"],
                        "ocr_images": r["images"], "assays": r["assay_counts"],
                        "pk_compounds": r["pk_compounds"], "model_remarks": r["model_review_items"],
                        "claims_status": r["claims_status"]}
    return cases


def slide(deck, title, subtitle, number):
    view = Layout(deck.new_page(width=1280, height=720))
    view.box(0, 0, 1280, 720, BG)
    view.ellipse((1000, -250, 1460, 101), PALE)
    if number != 1:
        view.text(68, 34, "PatentBridge AI", 23, bold=True, ink=TEAL)
    view.text(68, 88, title, 47, bold=True, width=1140)
    view.wrap(68, 152, subtitle, 24, 1140)
    view.box(68, 662, 1144, 1, LINE)
    view.text(68, 675, "BioChamp   Предзащита", 16, ink=MUTED)
    view.text(1184, 675, str(number), 16, ink=MUTED)
    return view


def make_deck(cases, scheme, ligand):
    deck = pdf.open()
    p = slide(deck, "PatentBridge AI", "Черновик патентной заявки из лабораторных данных", 1)
    p.box(68, 232, 9, 302, TEAL)
    p.wrap(102, 241, "Связываем структуры, записки и измерения в одном проекте", 43, 560, bold=True, ink=INK)
    p.wrap(102, 439, "Эксперт может проследить, на каком источнике основана формула или запись в документе.", 25, 532)
    p.box(704, 235, 505, 321, "#ffffff", LINE, radius=.07)
    p.picture(758, 274, 399, 206, ligand)
    p.text(736, 513, "Структура из набора организаторов", 19, ink=MUTED)

    p = slide(deck, "Пять экранов от загрузки до DOCX", "Источники и решения пользователя сохраняются вместе с результатом", 2)
    steps = [
        ("Материалы", "SDF, Excel и записки. Дополнительные hERG, PK и LC-MS."),
        ("Структуры", "MolScribe и DECIMER. Проверка спорного рисунка и ручной ввод SMILES."),
        ("Маркуш", "Одна общая схема, три уровня охвата и промежуточные семейства."),
        ("Проверка", "Матрица источников, пробелы, патентные находки и рекомендации."),
        ("Документы", "Редактируемый DOCX, проверяемые пункты и отчёты."),
    ]
    for i, (head, detail) in enumerate(steps):
        y = 224 + i * 75
        p.box(69, y, 1141, 60, "#ffffff" if i % 2 else PALE)
        p.text(90, y + 12, f"{i + 1:02}", 23, ink=TEAL, bold=True)
        p.text(159, y + 11, head, 26, bold=True, width=181)
        p.text(359, y + 15, detail, 23, width=815)

    p = slide(deck, "Узкая формула восстановила все 47 графов", "Проверка гипотезы: обратная сборка узкой формулы для каждого набора", 3)
    for i, (label, data) in enumerate(cases.items()):
        x = 68 + i * 580
        p.box(x, 227, 563, 228, "#ffffff", LINE, radius=.06)
        p.text(x + 24, 249, label, 30, bold=True)
        for j, (key, caption) in enumerate((("narrow", "Узкая"), ("medium", "Средняя"), ("broad", "Широкая"))):
            tx = x + 24 + j * 175
            p.text(tx, 309, str(data["formulas"][key]["total"]), 55, bold=True, ink=TEAL)
            p.text(tx, 378, caption, 22)
    p.wrap(69, 487, "На исходном наборе распознавание совпало с SDF для 11 из 15 рисунков. Четыре рисунка отмечены для проверки.", 25, 1140)
    p.wrap(69, 560, "Добавленные структуры помечаются как гипотезы без экспериментальных данных.", 22, 1130)

    p = slide(deck, "Передача черновика патентному эксперту", "Следующий этап соединяет проверенный структурный охват с проверкой опубликованных документов", 4)
    p.box(69, 228, 635, 335, "#ffffff", LINE, radius=.06)
    p.picture(102, 269, 565, 170, scheme)
    p.wrap(94, 458, "В английском DOCX один независимый пункт с 32 разрешёнными структурами.", 26, 575, bold=True, ink=INK)
    p.wrap(752, 234, "Сейчас", 28, 430, bold=True, ink=INK)
    p.wrap(752, 288, "Импорт двух публичных публикаций. DeepSeek предложил три действия по проверке выдержек.", 24, 440)
    p.wrap(752, 411, "Дальше", 28, 430, bold=True, ink=INK)
    p.wrap(752, 466, "Живой поиск EPO OPS, поиск по структурам и проверка найденного раскрытия специалистом.", 24, 440)

    p = slide(deck, "Команда проекта", "Распределение задач по ролям кейса", 5)
    for i, (role, outcome) in enumerate([
        ("Участник 1", "Архитектура, интеграция модулей и прогоны"),
        ("Участник 2", "Пользовательский сценарий и интерфейс"),
        ("Участник 3", "Химический движок, графы и Маркуш"),
        ("Участник 4", "Научные правила и полнота данных"),
        ("Участник 5", "Структура заявки и проверка притязаний"),
    ]):
        y = 226 + i * 64
        p.box(68, y + 47, 1144, 1, LINE)
        p.text(72, y + 4, role, 26, ink=TEAL, bold=True)
        p.text(315, y + 7, outcome, 24)
    p.text(72, 577, "К показу: два прогона организаторов и английский проект пункта.", 23, width=1110)
    deck.set_metadata({"title": "PatentBridge AI — предзащита", "author": "PatentBridge AI"})
    deck.subset_fonts()
    deck.save(OUT / "01_Презентация_PatentBridge.pdf", garbage=4, deflate=True)


def make_poster(cases, scheme):
    document = pdf.open()
    width, height = (mm * 72 / 25.4 for mm in (594, 842))
    p = Layout(document.new_page(width=width, height=height), width / 900)
    p.box(0, 0, 900, 1275, BG)
    p.ellipse((610, -220, 1106, 125), PALE)
    p.ellipse((-343, 1239, 585, 1480), PALE)
    p.text(53, 39, "BioChamp", 23, bold=True)
    p.text(681, 39, "PatentBridge AI", 23, ink=TEAL, bold=True)
    p.text(53, 102, "От лабораторных данных", 53, bold=True, width=789)
    p.text(53, 162, "к черновику заявки", 53, bold=True, width=789)
    p.wrap(54, 233, "Подготовка проекта заявки на биологически активные соединения", 25, 790)
    p.box(54, 300, 792, 2, TEAL)

    panels = [
        ("Материалы", "SDF, Excel с рисунками и лабораторные записки"),
        ("Структуры", "Сопоставление графов и проверка спорных изображений"),
        ("Маркуш", "Единая формула, три уровня охвата и разрешённые сочетания"),
        ("Проверка", "Матрица свидетельств, пробелы и патентные находки"),
        ("Документы", "Черновик DOCX и отдельный научный отчёт"),
    ]
    for i, (head, body) in enumerate(panels):
        y = 320 + i * 76
        p.box(54, y, 792, 63, "#ffffff", LINE, radius=.08)
        p.box(62, y + 8, 48, 47, PALE, radius=.10)
        p.text(73, y + 14, f"{i+1:02}", 21, ink=TEAL, bold=True)
        p.text(128, y + 15, head, 23, bold=True, width=165)
        p.wrap(315, y + 11, body, 19, 501)

    p.box(54, 724, 792, 228, "#ffffff", LINE, radius=.06)
    p.text(76, 745, "Единая формула для набора «Химрар2»", 29, bold=True, width=748)
    p.picture(79, 791, 460, 124, scheme)
    p.wrap(550, 801, "Концевое кольцо видно явно. Позиции раскрыты таблицей вариантов.", 20, 256)
    p.box(54, 975, 792, 227, PALE, radius=.06)
    p.text(78, 993, "Результаты обратной сборки", 27, bold=True)
    for i, (_, data) in enumerate(cases.items()):
        x = 78 + i * 393
        count = data["compounds"]
        p.text(x, 1040, f"{count}/{count}", 48, bold=True, ink=TEAL)
        p.text(x, 1104, ("Исходный набор", "Химрар2")[i], 22)
        range_text = " / ".join(str(data["formulas"][key]["total"]) for key in ("narrow", "medium", "broad"))
        p.text(x, 1138, range_text + " по уровням охвата", 20, ink=MUTED, width=360)
    p.text(54, 1232, "Узкая формула охватывает исходные графы. Расширения отмечены как гипотезы.", 17, ink=MUTED, width=794)
    document.set_metadata({"title": "PatentBridge AI — постер A1", "author": "PatentBridge AI"})
    document.subset_fonts()
    document.save(OUT / "02_Постер_PatentBridge_A1.pdf", garbage=4, deflate=True)



def main():
    OUT.mkdir(exist_ok=True)
    results = OUT / "Прогоны"
    results.mkdir(exist_ok=True)
    summaries = runs()
    scheme = image_crop(NEW / "unified_narrow.png", (25, 62, 780, 282))
    ligand = image_crop(OLD / "figures" / "structures" / "compound_10.png")
    pct = read(EN / "pct_claims.json")
    assert len(pct["claims"]) == 1 and len(pct["structural_scope"]["allowed"]) == 32
    imported = read(WORK / "pct_demo" / "predefense_import.json")
    recommendations = read(WORK / "pct_demo" / "predefense_recommendations.json")
    assert imported["unique_publications"] == 2 and len(recommendations["recommendations"]) == 3
    make_deck(summaries, scheme, ligand)
    make_poster(summaries, scheme)
    for folder, stem in ((OLD, "Организаторы_15"), (NEW, "Химрар2_32")):
        copy2(folder / "application.docx", results / f"{stem}_RU.docx")
        for mode, name in (("narrow", "узкая"), ("medium", "средняя"), ("broad", "широкая")):
            copy2(folder / f"unified_{mode}.png", results / f"{stem}_Маркуш_{name}.png")
    copy2(EN / "application.docx", results / "Химрар2_32_PCT_EN.docx")
    (results / "Результаты_и_поиск.json").write_text(json.dumps({
        "organizer_runs": summaries, "pct": {"claims": 1, "structures": 32, "status": pct["status"]},
        "publications": imported["hits"], "model_recommendations": recommendations,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    with ZipFile(OUT / "04_Материалы_прогонов.zip", "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(results.iterdir()):
            if path.is_file():
                archive.write(path, path.relative_to(OUT))
    (OUT / "Состав_пакета.txt").write_text(
        "01 — презентация для выступления на 3 минуты.\n"
        "02 — постер PDF, вертикальный A1, 594 × 842 мм.\n"
        "04 — архив с приложениями для загрузки на платформу.\n"
        "В папке «Прогоны» лежит распакованная копия приложений: проекты DOCX, PNG и сводка JSON.\n"
        "Файл «Сценарий_для_команды.md» предназначен для репетиции.\n"
        "Проекты документов предназначены для экспертной проверки.\n", encoding="utf-8")
    demo = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")
    speech = demo.split("## Речь на 3 минуты", 1)[1].split("## Сверка ТЗ", 1)[0].strip()
    (OUT / "Сценарий_для_команды.md").write_text("# Речь на 3 минуты\n\n" + speech + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
