"""Render the landscape demonstration poster using the supplied visual references."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "poster" / "PatentBridge-demo.png"
INK, MUTED, ACCENT = "#102442", "#466077", "#0c858b"


def font(size, bold=False):
    return ImageFont.truetype("arialbd.ttf" if bold else "arial.ttf", size)


def text(draw, xy, words, size, fill=INK, bold=False, anchor=None):
    draw.text(xy, words, font=font(size, bold), fill=fill, anchor=anchor)


def lines(draw, xy, words, size, max_width, fill=MUTED):
    x, y = xy
    phrase = ""
    for word in words.split():
        candidate = " ".join((phrase, word)).strip()
        if draw.textlength(candidate, font=font(size)) > max_width:
            text(draw, (x, y), phrase, size, fill)
            y += size + 8
            phrase = word
        else:
            phrase = candidate
    text(draw, (x, y), phrase, size, fill)


def icon(draw, x, y, kind):
    if kind == "files":
        draw.rounded_rectangle((x-26, y-15, x+24, y+20), 5, outline=ACCENT, width=4)
        draw.line((x-25, y-15, x-18, y-24, x-1, y-24, x+4, y-15), fill=ACCENT, width=4)
    if kind == "graph":
        pts = [(x-22,y+12),(x-10,y-17),(x+18,y-16),(x+26,y+12),(x+3,y+22)]
        draw.line(pts+[pts[0]], fill=ACCENT, width=4)
        for a,b in pts:
            draw.ellipse((a-5,b-5,a+5,b+5), fill="white", outline=ACCENT, width=3)
    if kind == "markush":
        draw.polygon([(x-20,y-12),(x,y-24),(x+21,y-12),(x+21,y+12),(x,y+24),(x-20,y+12)], outline=ACCENT, width=4)
        text(draw,(x+25,y+5),"R",22,ACCENT,True)
    if kind == "check":
        draw.polygon([(x-23,y-13),(x,y-24),(x+23,y-13),(x+20,y+11),(x,y+26),(x-20,y+11)], outline=ACCENT,width=4)
        draw.line((x-9,y,x-2,y+7,x+11,y-8),fill=ACCENT,width=4)
    if kind == "doc":
        draw.rounded_rectangle((x-19,y-23,x+20,y+24),5,outline=ACCENT,width=4)
        for yy in (-10,0,10):
            draw.line((x-9,y+yy,x+10,y+yy),fill=ACCENT,width=3)


def build():
    image = Image.new("RGB", (1920,1080), "#fbfdfe")
    d = ImageDraw.Draw(image)
    d.ellipse((1380,-270,2230,155), fill="#ddf1f3")
    d.ellipse((-540,1015,1180,1450), fill="#e1f3f4")
    text(d,(64,52),"BioChamp",30,INK,True)
    text(d,(1858,52),"PatentBridge AI",30,ACCENT,True,"ra")
    text(d,(960,133),"От лабораторных данных к черновику заявки",56,INK,True,"ma")
    text(d,(960,216),"Один рабочий экран для структуры, доказательств, Маркуша и DOCX",29,MUTED,False,"ma")
    cards = [
        ("files","Материалы","SDF, Excel, рисунки и записки. Дополнительно hERG, PK и LC-MS."),
        ("graph","Структуры","Сопоставление структур. Исправление графа по рисунку."),
        ("markush","Маркуш","Три уровня широты. Проверка сочетаний обратной сборкой."),
        ("check","Проверка","Матрица источников, пробелы и замечания DeepSeek."),
        ("doc","Документы","DOCX, научный отчёт и рисунки для эксперта."),
    ]
    for i,(kind,head,body) in enumerate(cards):
        x=60+i*366
        d.rounded_rectangle((x,275,x+336,567),24,fill="#ffffff",outline="#d7e5ed",width=2)
        icon(d,x+168,330,kind)
        d.rounded_rectangle((x+15,378,x+321,430),12,fill="#eaf4f8")
        text(d,(x+168,404),head,30,INK,True,"mm")
        lines(d,(x+23,448),body,23,290)
        if i < 4:
            text(d,(x+351,407),"→",29,ACCENT,True,"mm")

    d.rounded_rectangle((60,608,1207,1009),24,fill="white",outline="#d7e5ed",width=2)
    text(d,(88,635),"Одна формула сохраняет общие фрагменты",33,INK,True)
    figure=ROOT/"work"/"unified_markush"/"new32_unified_narrow.png"
    if figure.is_file():
        excerpt=Image.open(figure).convert("RGB").crop((25,62,780,282))
        excerpt.thumbnail((730,230))
        image.paste(excerpt,(91,695))
    lines(d,(91,926),"Положения переменных раскрыты в таблице вариантов, а допустимые сочетания проверены обратной сборкой.",23,1060)
    d.rounded_rectangle((1235,608,1860,1009),24,fill="#eaf6f6")
    text(d,(1263,637),"Что проверено",33,INK,True)
    for i,(value,label) in enumerate((("15/15","графов исходной серии"),("32/32","графа нового набора"),("3","уровня широты для каждой серии"))):
        y=701+i*82
        text(d,(1264,y),value,44,ACCENT,True)
        text(d,(1450,y+13),label,24,INK)
    text(d,(1264,960),"Новые варианты помечены как гипотезы.",21,MUTED)
    text(d,(62,1040),"Путь пользователя  /  PatentBridge AI",20,MUTED)
    image.save(DEST, dpi=(150,150))


if __name__ == "__main__":
    build()
