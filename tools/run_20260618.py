# -*- coding: utf-8 -*-
"""Batch-run all sessions under D:\\坑卖\\20260618 with v2 and build a report."""
import os
import sys

import numpy
import pandas as pd
from PIL import Image
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import batch_box_volume_v2 as v2

ROOT = r'D:\坑卖\20260618'
CSV = r'D:\lidar_app\out_20260618.csv'
DOCX = r'D:\lidar_app\报告_20260618_方量核对.docx'
THUMB = r'C:\Users\Lenovo\Documents\deepseek-harness\default-workspace\.tmp\thumbs_618'
os.makedirs(THUMB, exist_ok=True)

CFG = {'box_height': 1.2, 'w_min': 2.1, 'w_max': 2.3,
       'board_rise': 0.15, 'max_frames': 3}


def img_features(path):
    im = Image.open(path).convert('RGB')
    w, h = im.size
    im = im.crop((int(w * 0.2), int(h * 0.15),
                  int(w * 0.8), int(h * 0.8))).resize((480, 270))
    a = numpy.asarray(im).astype(float)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / numpy.maximum(mx, 1)
    gray = a.mean(2)
    gx = numpy.abs(numpy.diff(gray, axis=1)).mean()
    gy = numpy.abs(numpy.diff(gray, axis=0)).mean()
    return {'sat': float(sat.mean()), 'std': float(gray.std()),
            'edge': float((gx + gy) / 2),
            'greenish': float(((g > r + 8) & (g > b + 8)).mean())}


def classify(feat):
    if feat['greenish'] > 0.45 and feat['edge'] < 14:
        return 'empty'
    if feat['edge'] > 13 and feat['greenish'] < 0.40:
        return 'loaded'
    return 'empty' if feat['edge'] < 10 else 'loaded'


def main():
    dirs = sorted(d for d in os.listdir(ROOT)
                  if os.path.isdir(os.path.join(ROOT, d)))
    rows = []
    for i, s in enumerate(dirs, 1):
        d = os.path.join(ROOT, s)
        imgs = []
        idir = os.path.join(d, 'image')
        if os.path.isdir(idir):
            imgs = sorted(f for f in os.listdir(idir)
                          if f.lower().endswith(('.jpg', '.jpeg', '.png')))
        feat = img_features(os.path.join(idir, imgs[0])) if imgs else None
        cls = classify(feat) if feat else 'unknown'
        r = v2.run_path(d, CFG)
        row = {'idx': i, 'session': s, 'class': cls,
               'img': imgs[0] if imgs else ''}
        if feat:
            row.update({('img_' + k): v for k, v in feat.items()})
        if r:
            load = 0.0 if cls == 'empty' else r['loaded']
            fv = 0.0 if cls == 'empty' else r['fill_volume']
            fvis = 0.0 if cls == 'empty' else r['fill_visual']
            row.update({'ok': True, 'frames': r['frames'], 'length': r['length'],
                        'width': r['width'], 'z_top': r['z_top'],
                        'capacity': r['capacity'], 'loaded': load,
                        'fill_volume': fv, 'fill_visual': fvis,
                        'coverage': r['coverage'], 'kind': r['kind']})
        else:
            row.update({'ok': False})
        rows.append(row)
        if i % 10 == 0 or i == len(dirs):
            print('%d/%d %s %s' % (i, len(dirs), s[:8],
                                   'FAIL' if not r else
                                   'cap %.2f load %.2f vol %.1f%%' % (
                                       row['capacity'], row['loaded'],
                                       100 * row['fill_volume'])), flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(CSV, index=False, encoding='utf-8')
    print('csv ->', CSV, flush=True)

    doc = Document()
    st = doc.styles['Normal']
    st.font.name = 'Microsoft YaHei'
    st.font.size = Pt(10)
    st._element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    for sec in doc.sections:
        sec.top_margin = Inches(0.5)
        sec.bottom_margin = Inches(0.5)
        sec.left_margin = Inches(0.55)
        sec.right_margin = Inches(0.55)
    doc.add_heading('渣土车方量核对（20260618）', level=0)
    n_ok = int(df.ok.sum())
    n_empty = int(((df['class'] == 'empty') & df.ok).sum())
    n_loaded = int(((df['class'] == 'loaded') & df.ok).sum())
    doc.add_paragraph(
        '共 %d 个 session：成功 %d、失败 %d；自动分类空车 %d、重车 %d。'
        '空车只报容量（实载=0），重车报实载与双装满率。' % (
            len(df), n_ok, len(df) - n_ok, n_empty, n_loaded))
    doc.add_paragraph('')

    for _, r in df.iterrows():
        tbl = doc.add_table(rows=1, cols=2)
        tbl.style = 'Table Grid'
        left, right = tbl.rows[0].cells
        left.width = Inches(3.0)
        right.width = Inches(3.6)
        p = left.paragraphs[0]
        run = p.add_run('%d. %s' % (int(r['idx']), str(r['session'])[:8]))
        run.bold = True
        run.font.size = Pt(11)
        cls_txt = {'empty': '空车', 'loaded': '重车'}.get(r['class'], '未知')
        left.add_paragraph('分类：%s' % cls_txt)
        if bool(r['ok']):
            left.add_paragraph('容量：%.2f m³' % r['capacity'])
            left.add_paragraph('实载：%.2f m³' % r['loaded'])
            left.add_paragraph('装满率（体积）：%.1f%%' % (100 * r['fill_volume']))
            left.add_paragraph('装满率（视觉）：%.1f%%' % (100 * r['fill_visual']))
            left.add_paragraph('覆盖：%.2f   长度：%.2f m   宽度：%.2f m' % (
                r['coverage'], r['length'], r['width']))
            if r['class'] == 'empty':
                pn = left.add_paragraph('空车：实载按 0 计，只保留容量')
                for rr in pn.runs:
                    rr.font.color.rgb = RGBColor(0x00, 0x60, 0xC0)
        else:
            left.add_paragraph('结果：FAIL（未检测到货箱）')
        img = r['img']
        if isinstance(img, str) and img:
            src = os.path.join(ROOT, str(r['session']), 'image', img)
            try:
                im = Image.open(src).convert('RGB')
                im.thumbnail((720, 720), Image.LANCZOS)
                th = os.path.join(THUMB, str(r['session']) + '.jpg')
                im.save(th, 'JPEG', quality=80)
                right.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                right.paragraphs[0].add_run().add_picture(th, width=Inches(3.4))
            except Exception:
                right.paragraphs[0].add_run('（图片读取失败）')
        else:
            right.paragraphs[0].add_run('（无照片）')
        doc.add_paragraph('')
    doc.save(DOCX)
    print('saved', DOCX, os.path.getsize(DOCX), flush=True)


if __name__ == '__main__':
    main()
