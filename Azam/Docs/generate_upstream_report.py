import os
import sys
import re
import shutil
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

def set_cell_shading(cell, color_hex):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), color_hex)
    tcPr.append(shd)

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def set_cell_borders(cell, top=None, bottom=None, left=None, right=None):
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = OxmlElement('w:tcBorders')
    borders = {'top': top, 'bottom': bottom, 'left': left, 'right': right}
    for b_name, b_val in borders.items():
        if b_val:
            node = OxmlElement(f'w:{b_name}')
            node.set(qn('w:val'), b_val.get('val', 'single'))
            node.set(qn('w:sz'), str(b_val.get('sz', 4)))
            node.set(qn('w:space'), '0')
            node.set(qn('w:color'), b_val.get('color', 'auto'))
            tcBorders.append(node)
        else:
            node = OxmlElement(f'w:{b_name}')
            node.set(qn('w:val'), 'none')
            tcBorders.append(node)
    tcPr.append(tcBorders)

def add_heading_1(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(15)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    return p

def add_heading_2(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(12)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x46, 0x82, 0xB4)
    return p

def add_heading_3(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(10.5)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    return p

def _add_inline_md_runs(p, text, base_size=9.5, base_color=None, bold=False, italic=False):
    """Emit styled Word runs for **bold**, *italic*, `code`, and [label](url) links."""
    if base_color is None:
        base_color = RGBColor(0x33, 0x41, 0x55)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    tok_re = re.compile(r'(\*\*(?:(?!\*\*).)+\*\*|`[^`]+`|\*(?!\s)(?:`[^`]+`|[^*])+?(?<!\s)\*)')
    pos = 0
    for m in tok_re.finditer(text):
        if m.start() > pos:
            r = p.add_run(text[pos:m.start()].replace('`', ''))
            r.font.name = 'Segoe UI'
            r.font.size = Pt(base_size)
            r.font.bold = bold
            r.font.italic = italic
            r.font.color.rgb = base_color
        seg = m.group(0)
        if seg.startswith('`'):
            r = p.add_run(seg[1:-1])
            r.font.name = 'Consolas'
            r.font.size = Pt(max(8.0, base_size - 0.7))
            r.font.bold = bold
            r.font.italic = italic
            r.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
        elif seg.startswith('**'):
            _add_inline_md_runs(p, seg[2:-2], base_size=base_size, base_color=RGBColor(0x1E, 0x29, 0x3B), bold=True, italic=italic)
        else:
            _add_inline_md_runs(p, seg[1:-1], base_size=base_size, base_color=base_color, bold=bold, italic=True)
        pos = m.end()
    if pos < len(text):
        r = p.add_run(text[pos:].replace('`', ''))
        r.font.name = 'Segoe UI'
        r.font.size = Pt(base_size)
        r.font.bold = bold
        r.font.italic = italic
        r.font.color.rgb = base_color


def add_paragraph(doc, text, bold_prefix=None, space_after=4):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.15
    if bold_prefix:
        _add_inline_md_runs(p, f"**{bold_prefix.strip()}** ", base_size=9.5, base_color=RGBColor(0x1E, 0x29, 0x3B))
    _add_inline_md_runs(p, text, base_size=9.5)
    return p

def add_bullet(doc, text, bold_prefix=None, indent_level=0, numbered=None):
    p = doc.add_paragraph(style='List Bullet' if numbered is None else None)
    if numbered is not None:
        p.paragraph_format.left_indent = Inches(0.25 + indent_level * 0.22)
        r_num = p.add_run(f"{numbered} ")
        r_num.font.name = 'Segoe UI'
        r_num.font.size = Pt(9.5)
        r_num.font.bold = True
        r_num.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    elif indent_level > 0:
        p.paragraph_format.left_indent = Inches(0.5 + (indent_level - 1) * 0.22)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.15
    if bold_prefix:
        _add_inline_md_runs(p, f"**{bold_prefix}**", base_size=9.5, base_color=RGBColor(0x1E, 0x29, 0x3B))
    _add_inline_md_runs(p, text, base_size=9.5)
    return p

def add_code_block(doc, code_text):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    set_cell_shading(cell, 'F4F6F9')
    set_cell_margins(cell, top=100, bottom=100, left=150, right=150)
    set_cell_borders(cell, 
                     top={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                     bottom={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                     left={'val': 'single', 'sz': 16, 'color': '4682B4'},
                     right={'val': 'single', 'sz': 4, 'color': 'E2E8F0'})
    cell.width = Inches(7.0)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.15
    lines = code_text.strip("\r\n").splitlines()
    for idx_l, line in enumerate(lines):
        if idx_l > 0:
            p = cell.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
        r = p.add_run(line)
        r.font.name = 'Consolas'
        r.font.size = Pt(8.5)
        if line.strip().startswith(('#', '//', '--')):
            r.font.color.rgb = RGBColor(0x6A, 0x99, 0x55)
        elif line.strip().startswith(('+', 'OK', 'PASS')):
            r.font.color.rgb = RGBColor(0x15, 0x80, 0x3D)
        elif line.strip().startswith(('-', 'FAIL', 'ERROR', '[FAILED]')):
            r.font.color.rgb = RGBColor(0xDC, 0x26, 0x26)
        else:
            r.font.color.rgb = RGBColor(0x1E, 0x1E, 0x1E)
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(2)

def add_callout(doc, title, text, bg="EBF3FB", border_color="4682B4"):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    set_cell_shading(cell, bg)
    set_cell_margins(cell, top=100, bottom=100, left=150, right=150)
    set_cell_borders(cell,
                     top={'val': 'single', 'sz': 4, 'color': 'CBD5E1'},
                     bottom={'val': 'single', 'sz': 4, 'color': 'CBD5E1'},
                     left={'val': 'single', 'sz': 24, 'color': border_color},
                     right={'val': 'single', 'sz': 4, 'color': 'CBD5E1'})
    cell.width = Inches(7.0)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    r_title = p.add_run(title)
    r_title.font.name = 'Segoe UI'
    r_title.font.size = Pt(9.5)
    r_title.font.bold = True
    r_title.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    p2.paragraph_format.space_after = Pt(0)
    p2.paragraph_format.line_spacing = 1.15
    r_text = p2.add_run(text)
    r_text.font.name = 'Segoe UI'
    r_text.font.size = Pt(9.0)
    r_text.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(2)

def add_data_table(doc, headers, rows, col_widths=None):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    
    # Header Row
    for i, h_text in enumerate(headers):
        cell = tbl.cell(0, i)
        set_cell_shading(cell, '1B365D')
        set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
        set_cell_borders(cell, bottom={'val': 'single', 'sz': 8, 'color': '0F172A'})
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.1
        r = p.add_run(h_text)
        r.font.name = 'Segoe UI'
        r.font.size = Pt(8.5)
        r.font.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        
    # Data Rows
    for r_idx, row_data in enumerate(rows):
        bg_col = 'FFFFFF' if r_idx % 2 == 0 else 'F8FAFC'
        for c_idx, val in enumerate(row_data):
            cell = tbl.cell(r_idx + 1, c_idx)
            set_cell_shading(cell, bg_col)
            set_cell_margins(cell, top=60, bottom=60, left=100, right=100)
            set_cell_borders(cell, 
                             top={'val': 'single', 'sz': 2, 'color': 'E2E8F0'},
                             bottom={'val': 'single', 'sz': 2, 'color': 'E2E8F0'},
                             left={'val': 'single', 'sz': 2, 'color': 'E2E8F0'},
                             right={'val': 'single', 'sz': 2, 'color': 'E2E8F0'})
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.1
            r = p.add_run(str(val))
            r.font.name = 'Segoe UI'
            r.font.size = Pt(8.5)
            if str(val).strip().startswith(('PASSED', 'OK', 'COMPLETED', '100%')):
                r.font.bold = True
                r.font.color.rgb = RGBColor(0x16, 0x65, 0x34)
            elif str(val).strip().startswith(('CRITICAL', 'HIGH', 'FAILED')):
                r.font.bold = True
                r.font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)
            elif str(val).strip().startswith('MEDIUM'):
                r.font.bold = True
                r.font.color.rgb = RGBColor(0xD9, 0x77, 0x06)
            else:
                r.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
                
    if col_widths and len(col_widths) == len(headers):
        for row in tbl.rows:
            for idx, width in enumerate(col_widths):
                row.cells[idx].width = Inches(width)
                
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(4)

def _clean_md(text):
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    return text.replace('**', '').replace('`', '')


def _render_inline_md_blocks(doc, lines, table_col_widths=None):
    """Render arbitrary markdown subsection headings, tables, lists, paragraphs, and code fences."""
    in_code = False
    code_buf = []
    idx = 0
    while idx < len(lines):
        raw = lines[idx]
        s_line = raw.strip()

        if s_line.startswith('```'):
            if in_code:
                add_code_block(doc, "\n".join(code_buf))
                code_buf = []
                in_code = False
            else:
                in_code = True
            idx += 1
            continue

        if in_code:
            code_buf.append(raw)
            idx += 1
            continue

        if not s_line or s_line == '---':
            idx += 1
            continue

        if s_line.startswith('### '):
            add_heading_2(doc, _clean_md(s_line[4:]))
        elif s_line.startswith('#### '):
            add_heading_3(doc, _clean_md(s_line[5:]))
        elif s_line.startswith('|') and '|' in s_line[1:]:
            tbl_rows = []
            while idx < len(lines) and lines[idx].strip().startswith('|'):
                t_line = lines[idx].strip()
                if not re.match(r'^\|[\s:-]+\|$', t_line) and not re.match(r'^\|(?:\s*:?-+:?\s*\|)+$', t_line):
                    cols = [_clean_md(c.strip()) for c in t_line.strip('|').split('|')]
                    tbl_rows.append(cols)
                idx += 1
            if len(tbl_rows) >= 2:
                widths = table_col_widths if (table_col_widths and len(table_col_widths) == len(tbl_rows[0])) else None
                add_data_table(doc, tbl_rows[0], tbl_rows[1:], col_widths=widths)
            continue
        elif re.match(r'^[-*]\s+', s_line):
            indent_lvl = max(0, (len(raw) - len(raw.lstrip(' '))) // 2)
            body = s_line[2:].strip()
            mb = re.match(r'^\*\*([^*]+?)\*\*(.*)$', body)
            if mb:
                lbl = mb.group(1)
                rest = mb.group(2)
                if rest.startswith(':'):
                    add_bullet(doc, rest[1:].lstrip(), bold_prefix=f"{lbl.rstrip(':')}: ", indent_level=indent_lvl)
                else:
                    add_bullet(doc, rest.lstrip(), bold_prefix=f"{lbl} ", indent_level=indent_lvl)
            else:
                add_bullet(doc, body, indent_level=indent_lvl)
        elif re.match(r'^(\d+\.)\s+', s_line):
            indent_lvl = max(0, (len(raw) - len(raw.lstrip(' '))) // 2)
            mn = re.match(r'^(\d+\.)\s+(.*)$', s_line)
            num_tok, body = mn.group(1), mn.group(2).strip()
            mb = re.match(r'^\*\*([^*]+?)\*\*(.*)$', body)
            if mb:
                lbl = mb.group(1)
                rest = mb.group(2)
                if rest.startswith(':'):
                    add_bullet(doc, rest[1:].lstrip(), bold_prefix=f"{lbl.rstrip(':')}: ", indent_level=indent_lvl, numbered=num_tok)
                else:
                    add_bullet(doc, rest.lstrip(), bold_prefix=f"{lbl} ", indent_level=indent_lvl, numbered=num_tok)
            else:
                add_bullet(doc, body, indent_level=indent_lvl, numbered=num_tok)
        else:
            add_paragraph(doc, s_line)
        idx += 1

    if code_buf:
        add_code_block(doc, "\n".join(code_buf))


def parse_markdown_to_docx(md_path, docx_path):
    with open(md_path, 'r', encoding='utf-8') as f:
        md_text = f.read()

    doc = docx.Document()

    # Standard Letter page with 0.65 inch margins
    for sec in doc.sections:
        sec.top_margin = Inches(0.65)
        sec.bottom_margin = Inches(0.65)
        sec.left_margin = Inches(0.65)
        sec.right_margin = Inches(0.65)
        sec.page_width = Inches(8.5)
        sec.page_height = Inches(11.0)

    p_top = doc.add_paragraph()
    p_top.paragraph_format.space_after = Pt(2)
    r_top = p_top.add_run("UPSTREAM VENDOR ENGINEERING REPORT & PULL REQUEST DOSSIER")
    r_top.font.name = 'Segoe UI'
    r_top.font.size = Pt(9.0)
    r_top.font.bold = True
    r_top.font.color.rgb = RGBColor(0x46, 0x82, 0xB4)

    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_before = Pt(0)
    p_title.paragraph_format.space_after = Pt(4)
    r_title = p_title.add_run("PNETLab Resolute (8.4.6resolute1) Active Bugs, Optimizations & Upstream Patch Dossier")
    r_title.font.name = 'Segoe UI'
    r_title.font.size = Pt(17)
    r_title.font.bold = True
    r_title.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)

    add_callout(doc, "[EXECUTIVE DOSSIER METADATA]",
        "Target Platform: PNetLab v8.4.6resolute1 (Ubuntu 26.04 LTS 'Resolute')\n"
        "Multi-Node Cluster Topology: Master Controller + Satellite Compute Nodes (1..5)\n"
        "Audited Scope: Active 8.4.6resolute1 Stock Bugs (1-44) + Solution 1 Self-Healing + 36-Point Suite\n"
        "Author: Azam Basha (AzamLabs) | Prepared For: Upstream Core Development Team | Date: December 2026",
        bg="F1F5F9", border_color="1B365D")

    sections = re.split(r'(?m)^## ', md_text)

    if sections:
        intro_lines = [ln for ln in sections[0].splitlines() if not ln.strip().startswith('#')]
        _render_inline_md_blocks(doc, intro_lines)

    for sec_content in sections[1:]:
        lines = sec_content.splitlines()
        if not lines:
            continue
        sec_title = lines[0].strip()
        add_heading_1(doc, _clean_md(sec_title))
        col_w = [1.8, 1.2, 0.9, 1.1, 2.0] if 'Verification Matrix' in sec_title else None
        _render_inline_md_blocks(doc, lines[1:], table_col_widths=col_w)

    doc.save(docx_path)
    print(f"Successfully generated clean Word Report at: {docx_path}")


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Generate Upstream Vendor Word report from single master Markdown.')
    parser.add_argument(
        '--desktop',
        action='store_true',
        help='Also copy generated Word report to Desktop (disabled by default to keep Desktop untouched).'
    )
    args = parser.parse_args()

    docs_dir = os.path.dirname(os.path.abspath(__file__))
    md_source = os.path.join(docs_dir, 'PNETLab-Resolute-Master-Bugs-and-Fixes.md')
    local_docx = os.path.join(docs_dir, 'PNETLab-Resolute-Upstream-Vendor-Report-and-PR.docx')

    with open(md_source, 'r', encoding='utf-8') as f:
        content = f.read()
    if '\r\n' in content:
        tmp_md = f"{md_source}.tmp.{os.getpid()}"
        with open(tmp_md, 'w', encoding='utf-8', newline='\n') as f:
            f.write(content.replace('\r\n', '\n'))
        os.replace(tmp_md, md_source)

    parse_markdown_to_docx(md_source, local_docx)

    if args.desktop:
        desktop_dir = os.path.join(os.path.expanduser('~'), 'Desktop')
        desktop_docx = os.path.join(desktop_dir, 'PNETLab-Resolute-Upstream-Vendor-Report-and-PR.docx')
        shutil.copy2(local_docx, desktop_docx)
        print(f"Copied report to Desktop: {desktop_docx}")
