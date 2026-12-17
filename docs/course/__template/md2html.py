# -*- coding: utf-8 -*-
"""课程交付文档 md -> HTML 转换器（批 7 导出用）。

把 docs/course/0*.md 转为单文件 HTML，套用批 0 验证过的黑白学术样式，
图片引用从 imgs/xxx.svg 改写为 __template/png/xxx.png 的绝对路径，
供 html-to-doc 的 convert_doc.py 一键转 docx。

用法：python md2html.py
"""
import re, os, html, glob

ROOT = r'F:/校园巡检系统/CampusGuard/docs/course'
PNG_DIR = os.path.join(ROOT, '__template', 'png').replace('/', '/')

CSS = """  body { font-family: "SimSun", "宋体", serif; color: #000; line-height: 1.6; font-size: 12pt; }
  h1 { font-family: "SimHei", "黑体", sans-serif; font-size: 16pt; font-weight: normal; text-align: center; color: #000; margin: 12px 0; }
  h2 { font-family: "SimHei", "黑体", sans-serif; font-size: 14pt; font-weight: normal; color: #000; margin: 18px 0 8px; }
  h3 { font-family: "SimHei", "黑体", sans-serif; font-size: 12pt; font-weight: normal; color: #000; margin: 14px 0 6px; }
  table { border-collapse: collapse; width: 100%; margin: 12px 0; }
  th, td { border: 1px solid #000; padding: 6px 10px; font-size: 12pt; color: #000; vertical-align: top; }
  th { background: none; color: #000; font-weight: bold; }
  figure { text-align: center; margin: 16px 0; }
  figure img { max-width: 100%; }
  figcaption { font-size: 12pt; color: #000; margin-top: 6px; }
  pre { border: 1px solid #000; background: #fff; padding: 8px 12px; font-family: "Courier New", monospace; font-size: 10.5pt; margin: 10px 0; }
  code { font-family: "Courier New", monospace; }
  .cover { text-align: center; margin: 40px 0 30px; }
  .cover .docno { font-size: 12pt; margin-bottom: 18px; }
  .cover .title { font-family: "SimHei", "黑体", sans-serif; font-size: 22pt; margin: 12px 0; }
  .cover .rule { border-bottom: 1px solid #000; margin: 12px auto; width: 70%; }
  .cover .meta { font-size: 12pt; line-height: 1.9; margin-top: 18px; }
  blockquote { margin: 10px 0; padding-left: 12px; border-left: 2px solid #000; color: #000; }
"""


def inline(s):
    """行内格式：代码、粗体、链接文本转义。"""
    s = html.escape(s, quote=False)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'「([^」]+)」', r'「\1」', s)
    return s


def is_sep(line):
    return bool(re.match(r'^\|[\s\-:|]+\|$', line.strip()))


def parse_table(lines, i):
    """从 lines[i] 开始解析表格，返回 (html, next_i)。"""
    rows = []
    while i < len(lines) and lines[i].strip().startswith('|'):
        row = lines[i].strip()
        if not is_sep(row):
            cells = [c.strip() for c in row.strip('|').split('|')]
            rows.append(cells)
        i += 1
    if not rows:
        return '', i
    out = ['<table>']
    out.append('<tr>' + ''.join('<th>' + inline(c) + '</th>' for c in rows[0]) + '</tr>')
    for r in rows[1:]:
        out.append('<tr>' + ''.join('<td>' + inline(c) + '</td>' for c in r) + '</tr>')
    out.append('</table>')
    return '\n'.join(out), i


def convert(md_path):
    text = open(md_path, encoding='utf-8').read()
    lines = text.split('\n')

    # 封面：开头为 文档编号/标题/———分隔线/项目/课程/班级/指导/编写/日期
    cover_idx = 0
    docno, title = '', ''
    meta = []
    cover_keys = ('———', '校园安全事件', '课程：', '班级：', '指导教师：', '编 写 人',
                  '编写人', '日    期', '日期：')
    if lines and lines[0].startswith('文档编号'):
        docno = lines[0].split('：', 1)[-1].strip()
        title = lines[1].strip() if len(lines) > 1 else ''
        cover_idx = 2
        while cover_idx < len(lines) and lines[cover_idx].strip() \
              and any(k in lines[cover_idx] for k in cover_keys):
            s = lines[cover_idx].strip()
            if '———' in s:
                cover_idx += 1
                continue  # 横线由 .rule 表示，不进 meta
            meta.append(s)
            cover_idx += 1

    body = []
    if docno:
        body.append('<div class="cover">')
        body.append(f'<div class="docno">文档编号：{inline(docno)}</div>')
        body.append(f'<div class="title">{inline(title)}</div>')
        body.append('<div class="rule"></div>')
        body.append('<div class="meta">' + '<br>'.join(inline(m) for m in meta) + '</div>')
        body.append('</div>')

    i = cover_idx
    in_ul = False
    while i < len(lines):
        line = lines[i]
        raw = line.strip()

        if not raw:
            if in_ul:
                body.append('</ul>')
                in_ul = False
            i += 1
            continue

        # 图片 + 紧随的图注行（图注行是纯文本「图 XX-N ...」）
        m = re.match(r'^!\[([^\]]*)\]\(imgs/([^\)]+)\.svg\)$', raw)
        if m:
            alt, svg = m.group(1), m.group(2)
            png = os.path.join(PNG_DIR, svg + '.png').replace('\\', '/')
            cap = alt
            # 图注行与图片行之间通常隔一个空行，最多跳过 2 个空行再找图注
            j = i + 1
            skipped = 0
            while j < len(lines) and not lines[j].strip() and skipped < 2:
                j += 1
                skipped += 1
            if j < len(lines) and re.match(r'^图\s*0\d-\d+\s+\S', lines[j].strip()) \
               and not lines[j].strip().startswith('!['):
                cap = lines[j].strip()
                # 吞掉图片行到图注行之间的所有行（含空行），避免正文重复
                i = j
            body.append('<figure>')
            body.append(f'<img src="{png}" alt="{html.escape(alt, quote=True)}">')
            body.append(f'<figcaption>{inline(cap)}</figcaption>')
            body.append('</figure>')
            # figure 后若紧跟表格/标题，引擎校验会报 "cannot find p parent"；
            # 补一个空段落占位，保证 figure 后有 p 节点（无可见文字，不重复图注）
            body.append('<p>&#8203;</p>')
            i += 1
            continue

        # 代码块
        if raw.startswith('```'):
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith('```'):
                code.append(html.escape(lines[i]))
                i += 1
            i += 1
            body.append('<pre>' + '\n'.join(code) + '</pre>')
            continue

        # 表格
        if raw.startswith('|'):
            tbl, i = parse_table(lines, i)
            body.append(tbl)
            continue

        # 标题
        if raw.startswith('### '):
            if in_ul:
                body.append('</ul>'); in_ul = False
            body.append('<h3>' + inline(raw[4:]) + '</h3>'); i += 1; continue
        if raw.startswith('## '):
            if in_ul:
                body.append('</ul>'); in_ul = False
            body.append('<h2>' + inline(raw[3:]) + '</h2>'); i += 1; continue
        if raw.startswith('# '):
            if in_ul:
                body.append('</ul>'); in_ul = False
            body.append('<h1>' + inline(raw[2:]) + '</h1>'); i += 1; continue

        # 引用
        if raw.startswith('> '):
            if in_ul:
                body.append('</ul>'); in_ul = False
            body.append('<blockquote>' + inline(raw[2:]) + '</blockquote>'); i += 1; continue

        # 列表（含二级缩进）
        if re.match(r'^[-*]\s+', raw):
            if not in_ul:
                body.append('<ul>'); in_ul = True
            body.append('<li>' + inline(re.sub(r'^[-*]\s+', '', raw)) + '</li>')
            i += 1; continue

        # 分隔线
        if raw == '---':
            if in_ul:
                body.append('</ul>'); in_ul = False
            body.append('<hr>'); i += 1; continue

        # 普通段落
        if in_ul:
            body.append('</ul>'); in_ul = False
        body.append('<p>' + inline(raw) + '</p>')
        i += 1

    if in_ul:
        body.append('</ul>')

    title_html = os.path.splitext(os.path.basename(md_path))[0]
    return ('<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="UTF-8">\n'
            f'<title>{html.escape(title_html)}</title>\n<style>\n{CSS}</style>\n</head>\n<body>\n'
            + '\n'.join(body) + '\n</body>\n</html>')


if __name__ == '__main__':
    for md in sorted(glob.glob(os.path.join(ROOT, '0*.md'))):
        name = os.path.basename(md)
        if name.startswith('README'):
            continue
        out = os.path.join(ROOT, '__template', 'html', name.replace('.md', '.html'))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, 'w', encoding='utf-8').write(convert(md))
        print('生成', out)
