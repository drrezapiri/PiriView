"""Add an offline file guide to the cumulative synthetic exercise archive."""
from html import escape
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def guide():
    out = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<title>PiriView | Tutorial files</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{margin:0 auto;padding:2rem;max-width:49rem;font:17px/1.53 system-ui,sans-serif;color:#142d40}
header{background:#0b2137;color:white;padding:2rem;border-bottom:5px solid #007375}
h1,h2{line-height:1.2}h1{margin:.5rem 0}h2{margin-top:2.4rem}a{color:#07558f}nav{display:flex;flex-wrap:wrap;gap:.7rem;margin:1.7rem 0}
nav a{background:#eaf5f6;padding:.5rem .85rem;font-weight:bold}
table{width:100%;border-collapse:collapse;font-size:1rem}td,th{padding:.75rem;text-align:left;vertical-align:top}
th{background:#007375;color:white}td:first-child{width:23%;font-weight:600}tr:nth-child(even){background:#f1f6fa}
@page{size:A4 portrait;margin:18mm}tr{break-inside:avoid}
</style><header><strong>PiriView</strong><h1>Tutorial files</h1>
All cases are synthetic. No patient data or trained models are required for the first session.</header>
<p>Copyright © 2026 Reza Piri. Owner materials are GPL-3.0-only. See <a href="./Tutorials.txt">credits</a> and <a href="./LICENSE">license</a>.</p>
<h2>Start with two files</h2><p>In PiriView choose File → Open. Select Thorax.nii.gz and Regions.nii.gz at the top level. Keep the matching JSON files in place. Follow Quick Start in the manual. The numbered chapters and tutorials are also available in Help.</p>
<nav>"""]
    for folder in ('Study','Lab','Stage','Vascular','Pulmonary','Batch','Blocks','AI'):
        out.append(f'<a href="./{folder}/">{folder}</a>')
    out.append('</nav><p>These links open local directories in supporting browsers. If a folder does not open, locate it beside this file in the extracted archive.</p>')
    for key in ('kit','kitmore','kitbuild'):
        s=(ROOT/'docs/reference'/f'{key}.md').read_text(encoding='utf-8')
        for block in s.strip().split('\n\n'):
            block=re.sub(r'\[([^]]+)\]\([^)]+\)',r'\1',escape(block))
            block=re.sub(r'\*\*(.+?)\*\*',r'<strong>\1</strong>',block)
            if block.startswith('# '):
                out.append('<h2>'+block[2:]+'</h2>')
            elif block.startswith('|'):
                out.append('<table>')
                for i,row in enumerate(block.splitlines()):
                    if i==1:
                        continue
                    tag='td' if i else 'th'
                    out.append('<tr>'+''.join(f'<{tag}>{v.strip()}</{tag}>' for v in row.strip('|').split('|'))+'</tr>')
                out.append('</table>')
            elif ' · ' not in block:
                out.append('<p>'+block+'</p>')
    return '\n'.join(out+['</html>']).encode()


def build(source, destination):
    with zipfile.ZipFile(source) as previous, zipfile.ZipFile(destination, 'x') as out:
        out.writestr(zipfile.ZipInfo('00-Start.html'), guide(), compress_type=zipfile.ZIP_DEFLATED)
        for path in (ROOT/'LICENSE', *(ROOT/'licenses'/name for name in
                                      ('Tutorials.txt', 'DejaVu.txt', 'XlsxWriter.txt'))):
            out.writestr(zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        for entry in previous.infolist():
            out.writestr(entry, previous.read(entry))


if __name__ == '__main__':
    build(*sys.argv[1:])

