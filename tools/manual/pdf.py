"""Build the A4 manual from the same constrained Markdown used in Qt."""
from html import escape
from itertools import groupby
import json
import os
from pathlib import Path
import re
import sys
import tomllib

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

ROOT = Path(__file__).resolve().parents[2]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
CAT = json.loads((ROOT / "docs/catalogue.json").read_text(encoding="utf-8"))
FONTS = Path(os.environ.get("MANUAL_FONTS", "/usr/share/fonts/truetype/dejavu"))
for face, suffix in (("Body", ""), ("Bold", "-Bold")):
    pdfmetrics.registerFont(TTFont(face, str(FONTS / ("DejaVuSans" + suffix + ".ttf"))))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Bold", italic="Body", boldItalic="Bold")
W, H = A4
M, WIDTH = 46, W - 92
NAVY, TEXT, MUTED = "#0B2137", "#203548", "#455E72"
BLUE, GREEN, PALE = "#095F9A", "#007375", "#EAF5F6"

topics = CAT["topics"]
pages = {}
for key, item in topics.items():
    text = (ROOT / item["path"]).read_text(encoding="utf-8")
    pages[key] = (item["group"], item["title"], text.partition("\n")[2].strip())
source = (ROOT / "docs/INSTALLATION.md").read_text(encoding="utf-8").split("## Offline use")[0]
pages["source"] = ("Reference", "Advanced  ·  Run from source", source.partition("\n")[2].strip())
faq = (ROOT / "FAQ.md").read_text(encoding="utf-8")
faq_keys = []
section = "Questions"
for i, category in enumerate(re.split(r"^## ", faq, flags=re.M)[1:]):
    title, _, body = category.partition("\n")
    section = CAT["faqSections"].get(title, section)
    faq_keys.append("faq"+str(i))
    pages[faq_keys[-1]] = (section, title, body.strip())
targets = {item["path"]: key for key, item in topics.items()}
targets.update({"docs/INSTALLATION.md": "source", "FAQ.md": "part-XII", "docs/USER_GUIDE.md": "contents"})


def spreads(keys):
    """Keep local chapter directories together, repeating headings on continuation."""
    rows, limit = [], 22
    for name, members in groupby(keys, key=lambda k: pages[k][0]):
        group = list(members)
        continued = False
        while group:
            available = limit - len(rows)
            if available < 3 or (len(group)+1 > available and len(group) < 27 and rows):
                yield rows
                rows, limit = [], 29
            rows.append((True, group[0], name + ("  ·  continued" if continued else "")))
            n = limit - len(rows)
            if len(group) == n + 1 and n > 2:
                n -= 1
            rows += [(False, k, pages[k][1]) for k in group[:n]]
            group = group[n:]
            continued = True
    if rows:
        yield rows


# Resolve the whole reading order before typesetting any printed page reference.
parts = CAT["parts"]
plan = ["cover", "info", "contents"]
directories, return_to, starts = {}, {}, {}
for part in parts:
    anchor = "part-" + part["part"]
    part["anchor"] = anchor
    members = list(part["keys"]) or faq_keys
    if "case" in members:
        members.insert(members.index("lexicon1"), "source")
    chunks = list(spreads(members))
    for j, chunk in enumerate(chunks):
        route = anchor if not j else anchor + "-" + str(j+1)
        plan.append(route)
        directories[route] = (part, j, len(chunks), chunk)
        for heading, key, _ in chunk:
            if not heading:
                return_to[key] = route
    for group, items in groupby(members, key=lambda k: pages[k][0]):
        starts[next(items)] = group
    plan.extend(members)
numbers = {key: i for i, key in enumerate(plan, 1)}


def txt(x, y, value, size=10, face="Body", color=TEXT, align="left"):
    pdf.setFillColor(HexColor(color))
    pdf.setFont(face, size)
    draw = {"left":pdf.drawString, "right":pdf.drawRightString, "center":pdf.drawCentredString}[align]
    draw(x, y, value)


def box(x, y, width, height, color):
    pdf.setFillColor(HexColor(color))
    pdf.rect(x, y, width, height, stroke=0, fill=1)


def para(text, x, y, width=WIDTH, size=10.6, color=TEXT, face="Body", paint=True, leading=1.44):
    style = ParagraphStyle("reader", fontName=face, fontSize=size, leading=size*leading,
                           textColor=HexColor(color), splitLongWords=True)
    p = Paragraph(text, style)
    _, h = p.wrap(width, 1200)
    if paint:
        p.drawOn(pdf, x, y-h)
    return y-h


def fit(text, width, size, face="Bold"):
    return min(size, width / pdfmetrics.stringWidth(text, face, 1))


def jump(key, x, y, w, height=15):
    pdf.linkRect("", key, (x, y-4, x+w, y+height-4), relative=0, thickness=0)


def frame(key, group, title):
    pdf.bookmarkPage(key)
    txt(M, H-36, "PiriView", 11, "Bold", NAVY)
    txt(M+60, H-36, " /   USER MANUAL", 8.5, "Bold", BLUE)
    txt(W-M, H-36, group.upper(), fit(group.upper(), WIDTH-160, 8.7), "Bold", MUTED, "right")
    box(M, H-49, WIDTH, 1, "#CCDDE7")
    box(M, 44, WIDTH, .85, "#CCDDE7")
    x = M
    buttons = [("Contents", "contents"), ("This part", return_to.get(key, "contents")),
               ("Tasks", "tasks"), ("Tutorials", "lessons"), ("Help", "problems"),
               ("FAQ", "part-XII"), ("Index", "index1")]
    for label, dest in buttons:
        if label == "This part" and key not in return_to:
            continue
        txt(x, 26, label, 8.7, "Bold", BLUE)
        width = pdfmetrics.stringWidth(label, "Bold", 8.7)
        jump(dest, x, 26, width, 16)
        x += width+18
    txt(W-M, 26, f"{numbers[key]}   /   {len(plan)}", 9, "Bold", NAVY, "right")
    txt(M, H-91, title, fit(title, WIDTH, 21), "Bold", NAVY)
    box(M, H-108, 38, 3, GREEN)


def overview():
    frame("contents", "Navigation", "Contents")
    pdf.addOutlineEntry("Contents", "contents")
    para("Select a part to open its detailed contents. Use <b>This part</b> at the foot of a section to return to its chapter list.", M, H-126, size=11)
    y = H-195
    for i, part in enumerate(parts):
        if i % 2 == 0:
            box(M, y-9, WIDTH, 29, "#EFF5F8")
        txt(M+11, y, part["part"], 10.1, "Bold", GREEN)
        txt(M+71, y, part["title"], 11.4, "Bold", NAVY)
        txt(W-M-12, y, str(numbers[part["anchor"]]), 10.6, "Bold", BLUE, "right")
        jump(part["anchor"], M, y-4, WIDTH, 28)
        y -= 32
    txt(M, y-11, "Go directly to", 12, "Bold", GREEN)
    for i, (k, label) in enumerate([("start", "Quick Start"), ("tasks", "What would you like to do?"),
                                     ("kit", "Practice files"), ("keyroute", "Keyboard and mouse"),
                                     ("methods", "Quantitative methods"), ("problems", "Troubleshooting")]):
        x, yy = M + (i % 2)*254, y-36-22*(i//2)
        txt(x, yy, f"{label}   ·   {numbers[k]}", 10.5, "Bold", BLUE)
        jump(k, x, yy, 245)
    pdf.showPage()


def directory(key):
    part, j, count, rows = directories[key]
    tag = "Reader guide" if part["part"] == "Guide" else "Part " + part["part"]
    frame(key, f"{tag}    /    {j+1} of {count}", part["title"])
    if not j:
        pdf.addOutlineEntry(tag + "   ·   " + part["title"], key, level=0, closed=True)
        box(M, H-233, WIDTH, 108, PALE)
        box(M, H-233, 3, 108, GREEN)
        para(escape(part["lead"]), M+14, H-138, WIDTH-30, size=10.6, leading=1.38)
        k = part["link"]
        label = f"{pages[k][1]}   →   {numbers[k]}"
        txt(M+14, H-218, label, fit(label, WIDTH-35, 10.2), "Bold", BLUE)
        jump(k, M, H-218, WIDTH)
        y = H-259
    else:
        y = H-140
    for heading, target, label in rows:
        inset = 7 if heading else 21
        face, ink = ("Bold", GREEN) if heading else ("Body", TEXT)
        size = fit(label, WIDTH-inset-44, 10.7 if heading else 10.2, face)
        if heading:
            box(M, y-5, WIDTH, 18, "#EEF4F8")
        txt(M+inset, y, label, size, face, ink)
        txt(W-M-8, y, str(numbers[target]), 9.6, "Bold", BLUE, "right")
        jump(target, M, y-1, WIDTH, 18)
        y -= 21
    if j:
        prev = part["anchor"] + ("-"+str(j) if j>1 else "")
        txt(M, 64, "←   Previous contents", 10, "Bold", BLUE)
        jump(prev, M, 64, 170)
    if j+1 < count:
        txt(W-M, 64, "More in this part   →", 10, "Bold", BLUE, "right")
        jump(part["anchor"]+"-"+str(j+2), W-M-170, 64, 170)
    pdf.showPage()



def cover():
    pdf.bookmarkPage("cover")
    pdf.addOutlineEntry("PiriView  /  User Manual", "cover")
    box(0, 0, W, H, "#091421")
    art = ROOT / "src/piriview/assets/piriview_splash_original.png"
    pdf.drawImage(str(art), 0, H-W*.75, W, W*.75, mask="auto")
    txt(M, 353, "Medical Imaging Research Platform", 11, "Bold", "#76DDE2")
    txt(M-2, 285, "User Manual", 45, "Bold", "#FFFFFF")
    txt(M, 249, "Illustrated workflows and reference", 17, color="#C9DDED")
    box(M, 213, WIDTH, .8, "#39607B")
    txt(M, 172, "Developed by Reza Piri", 15, "Bold", "#FFFFFF")
    txt(M, 144, "Copyright © 2026 Reza Piri", 11, color="#C9DDED")
    txt(M, 64, "VERSION " + VERSION, 9, "Bold", "#76DDE2")
    txt(W-M, 64, "Contents  →", 11, "Bold", "#FFFFFF", "right")
    pdf.linkRect("", "contents", (W-M-98, 56, W-M, 85), thickness=0)
    pdf.showPage()


def imprint():
    frame("info", "PiriView", "Document information")
    pdf.addOutlineEntry("Document information", "info")
    y = H-135
    for label, value in (("Application", "PiriView  " + VERSION),
                         ("Document", CAT["edition"]),
                         ("Author and developer", "Reza Piri"),
                         ("Owner materials", "GNU GPL version 3 only (GPL-3.0-only)"),
                         ("Practice files", "PiriView_Tutorial_Dataset.zip")):
        txt(M, y, label, 10.1, "Bold", MUTED)
        txt(M+163, y, value, 10.1, color=NAVY)
        box(M, y-10, WIDTH, .6, "#DCE7EC")
        y -= 31
    for title, text in (
        ("Start with two images",
         'Extract the tutorial archive and open <b>00-Start.html</b> for the folder guide. '
         'Follow <link href="#start" color="#095F9A"><b>Quick Start</b></link> with Thorax and Regions. '
         'Select blue links or expand the PDF bookmarks. The desktop User Guide works offline.'),
        ("Read an illustration",
         "Examples use synthetic data. Desktop captures and rendered views can differ from your system in theme, "
         "fonts and native dialogs. Select an illustration to enlarge it in a compatible PDF reader. "
         "Return with Fit page. Explanatory diagrams and simulated predictions are identified separately."),
        ("Record the version you use",
         "Open Help → About PiriView on the computer used for your study. Citation is voluntary. "
         "See the attached LICENSE and credits for the manual, images, fonts and exercises. "
         "The software is provided without warranty to the extent permitted by law.")):
        txt(M,y-11,title,13,"Bold",BLUE)
        y = para(text,M,y-23,size=10.8)-20
    disclaimer = ("PiriView is developed for medical imaging research and educational purposes. "
                  "It has not been validated for clinical diagnostic use. Users are responsible for independently "
                  "verifying results and determining suitability for their intended application.")
    box(M, y-111, WIDTH, 111, PALE)
    box(M, y-111, 3, 111, GREEN)
    txt(M+14,y-25,"Research and educational use",12,"Bold",GREEN)
    para(disclaimer, M+14, y-36, WIDTH-30, 10.4)
    pdf.showPage()


def inline(text, base, *, numbered=False):
    def link(m):
        label, path = m.groups()
        path = (base/path).resolve().relative_to(ROOT).as_posix()
        if path not in targets:
            return label + " (in Help)"
        if numbered:
            label += f"  ·  p. {numbers[targets[path]]}"
        return f'<link href="#{targets[path]}" color="{BLUE}"><b>{label}</b></link>'

    text = escape(text)
    text = re.sub(r"\[([^]]+)\]\(([^)]+)\)", link, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\x60(.+?)\x60", r'<font color="#235475">\1</font>', text)


def render(key, body, size, scale, paint=False):
    base = ROOT / CAT["topics"][key]["path"] if key in CAT["topics"] else ROOT/"FAQ.md"
    y = H-123
    gap = size * (1.22 if key.startswith("faq") else .85)
    for block in body.split("\n\n"):
        if block.startswith("```"):
            for command in block.splitlines()[1:-1]:
                indented = escape(command).replace(' ', '&nbsp;')
                y = para(indented, M+12, y, WIDTH-20, size, BLUE, "Bold", paint)-3
            y -= gap
        elif block.startswith("!["):
            caption, path = re.fullmatch(r"!\[(.*)\]\((.*)\)", block).groups()
            file = (base.parent / path).resolve()
            iw, ih = ImageReader(str(file)).getSize()
            ratio = min(1.05 if key.startswith("pref") else .86, WIDTH/iw, 345/ih)*scale
            width, height = iw*ratio, ih*ratio
            if paint:
                left = (W-width)/2
                pdf.drawImage(str(file), left, y-height, width, height)
                target = "figure-" + file.stem
                bounds = (left, y-height, left+width, y)
                pdf.bookmarkPage(target, fit="FitR", left=left-6, bottom=y-height-6,
                                 right=left+width+6, top=y+6)
                pdf.linkRect("", target, bounds, thickness=0)
            y = para(escape(caption), M, y-height-6, WIDTH, 9.1, MUTED, paint=paint, leading=1.32)-gap-4
        elif block.startswith("##"):
            y = para(escape(block.lstrip("# ")), M, y-2, WIDTH, size*1.17,
                     BLUE, "Bold", paint, 1.27)-gap*.6
        elif block.startswith("|"):
            for i, line in enumerate(block.splitlines()):
                if i == 1:
                    continue
                cells = [inline(s.strip(), base.parent, numbered=key.startswith("index")) for s in line.strip("|").split("|")]
                widths = {2: [.32,.68], 3: [.29,.33,.38], 4: [.28,.24,.24,.24],
                          5: [.26,.19,.19,.19,.17], 6: [.21,.15,.16,.16,.16,.16]}[len(cells)]
                if key.startswith("course") and len(cells) == 3:
                    widths = [.17, .54, .29]
                if key.startswith("index"):
                    widths = [.39, .61]
                if key == "blocklimits":
                    widths = [.44, .56]
                color = "#FFFFFF" if not i else TEXT
                face = "Bold" if not i else "Body"
                def row(draw):
                    x = M
                    bottom = y
                    for cell, frac in zip(cells,widths,strict=True):
                        bottom = min(bottom,para(cell,x+7,y-5,WIDTH*frac-14,
                                                 size*.94,color,face,draw,1.35)-5)
                        x += WIDTH*frac
                    return bottom
                bottom = row(False)
                if paint:
                    box(M, bottom, WIDTH, y-bottom, NAVY if not i else ("#EAF1F6" if i%2==0 else "#F5F8FA"))
                    row(True)
                y = bottom
            y -= gap
        elif block.startswith("> "):
            note = inline(block[2:], base.parent)
            bottom = para(note,M+13,y-9,WIDTH-25,size,paint=False)-10
            if paint:
                warning = any(token in note for token in ("Stop","Privacy"))
                box(M,bottom,WIDTH,y-bottom,"#FFF4E4" if warning else PALE)
                box(M,bottom,3,y-bottom,"#AD5508" if warning else GREEN)
                para(note,M+13,y-9,WIDTH-25,size)
            y = bottom-gap
        else:
            for line in block.splitlines():
                match = re.match(r"^(\d+\.|-) (.+)", line)
                offset = 23 if match else 0
                if match and paint:
                    txt(M+1,y-size*1.08,match[1].replace("-","•"),size,"Bold",GREEN)
                y = para(inline(match[2] if match else line, base.parent),
                         M+offset,y,WIDTH-offset,size,paint=paint)-gap
    return y


def build(path):
    global pdf
    pdf = Canvas(str(path), pagesize=A4, invariant=1, pageCompression=1)
    pdf.setTitle("PiriView " + VERSION + " User Manual")
    pdf.setAuthor("Reza Piri")
    cover()
    imprint()
    overview()
    for key in plan[3:]:
        if key in directories:
            directory(key)
            continue
        group, title, body = pages[key]
        frame(key, group, title)
        if key in starts:
            pdf.bookmarkPage("chapter-" + key)
            pdf.addOutlineEntry(group, "chapter-" + key, level=1, closed=True)
        pdf.addOutlineEntry(title, key, level=2)
        for size, scale in ([(12.1,1)] if key.startswith("faq") else []) + [(11.1,1),(10.8,1),(10.5,1),(10.4,.94),(10.2,.89),
                            (10.1,.83),(10,.75),(9.8,.69),(9.6,.64)]:
            if render(key,body,size,scale) >= 54:
                break
        bottom = render(key,body,size,scale,True)
        if bottom < 54:
            raise ValueError(f"Split long section {key}. Remaining height {bottom}")
        pdf.showPage()
    # Preserve the grants with standalone copies, without changing page destinations.
    from reportlab.pdfbase.pdfdoc import PDFArray, PDFDictionary, PDFName, PDFStream, PDFString
    names = []
    for resource in (ROOT/'licenses/DejaVu.txt', ROOT/'LICENSE', ROOT/'licenses/Tutorials.txt',
                 ROOT/'licenses/XlsxWriter.txt'):
        data = PDFStream(PDFDictionary({'Type': PDFName('EmbeddedFile')}), resource.read_bytes())
        spec = PDFDictionary({'Type': PDFName('Filespec'), 'F': PDFString(resource.name),
                              'EF': PDFDictionary({'F': pdf._doc.Reference(data)})})
        names.extend((PDFString(resource.name), pdf._doc.Reference(spec)))
    pdf._doc.Catalog.Names = PDFDictionary({'EmbeddedFiles': PDFDictionary({'Names': PDFArray(names)})})
    pdf.save()
    print(f"{path}  ·  {len(plan)} pages")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
