# -*- coding: utf-8 -*-
"""Generic batch runner: run a day folder, class by meta/direction, use truck archive."""
import argparse
import csv
import json
import os
import sys
import tempfile
import time

import numpy
import pandas as pd
from PIL import Image
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))
import volume_core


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
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--csv', required=True)
    ap.add_argument('--docx', required=True)
    ap.add_argument('--max-frames', type=int, default=3)
    ap.add_argument('--legacy', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--meta', default='',
                    help='CSV: session,plate,direction (in/out or 1/2)')
    ap.add_argument('--archive', default='',
                    help='JSON truck archive (plate -> width/height/length)')
    ap.add_argument('--vision-csv', default='',
                    help='vision_results.csv from run_vision_batch.py')
    args = ap.parse_args()

    meta = {}
    if args.meta and os.path.exists(args.meta):
        with open(args.meta, newline='', encoding='utf-8-sig') as fp:
            for row in csv.DictReader(fp):
                meta[row['session']] = (row.get('plate', ''),
                                        str(row.get('direction', '')).strip().lower())
    archive = {}
    if args.archive and os.path.exists(args.archive):
        with open(args.archive, encoding='utf-8') as fp:
            archive = json.load(fp)
    vision = {}
    if args.vision_csv and os.path.exists(args.vision_csv):
        with open(args.vision_csv, newline='', encoding='utf-8-sig') as fp:
            for row in csv.DictReader(fp):
                if row.get('session'):
                    vision[row['session']] = row

    cfg = {'box_height': 1.2, 'box_length': 5.6, 'w_min': 2.1, 'w_max': 2.3,
           'board_rise': 0.15, 'max_frames': args.max_frames,
           'legacy': args.legacy}
    thumb = os.path.join(
        tempfile.gettempdir(), 'lidar_thumbs_' + os.path.basename(args.root))
    os.makedirs(thumb, exist_ok=True)

    dirs = sorted(d for d in os.listdir(args.root)
                  if os.path.isdir(os.path.join(args.root, d))
                  and os.path.isfile(os.path.join(args.root, d, 'frames.tar')))
    if args.limit:
        dirs = dirs[:args.limit]
    rows = []
    for i, s in enumerate(dirs, 1):
        d = os.path.join(args.root, s)
        imgs = []
        idir = os.path.join(d, 'image')
        if os.path.isdir(idir):
            imgs = sorted(f for f in os.listdir(idir)
                          if f.lower().endswith(('.jpg', '.jpeg', '.png')))
        feat = img_features(os.path.join(idir, imgs[0])) if imgs else None
        cls = classify(feat) if feat else 'unknown'
        photo_class = cls
        plate = ''
        m = meta.get(s)
        if m:
            plate, direction = m
            if direction in ('1', 'in', '进'):
                cls = 'empty'
            elif direction in ('2', 'out', '出'):
                cls = 'loaded'
        vrow = vision.get(s)
        vision_cls = vrow.get('vision_class', '') if vrow else ''
        pre_vision_cls = cls
        vision_applied = False
        if vrow and not m and vision_cls in ('empty', 'loaded', 'board', 'no_vehicle'):
            cls = vision_cls
            vision_applied = True
        cfg_run = dict(cfg)
        len_from_archive = False
        if cls == 'loaded' and plate and plate in archive:
            info = archive[plate]
            if info.get('height'):
                cfg_run['box_height'] = float(info['height'])
            if info.get('length'):
                cfg_run['box_length'] = float(info['length'])
                len_from_archive = True
        t0 = time.time()
        # Unified core: same v2 + low-cargo logic used by the online Analyser.
        r = volume_core.analyse_raw_session(d, cfg_run)
        len_guard = False
        if len_from_archive and r and r.get('auto_length', 0) > 0:
            if abs(cfg_run['box_length'] - r['auto_length']) / r['auto_length'] > 0.15:
                len_guard = True
                cfg_run.pop('box_length', None)
                r = volume_core.analyse_raw_session(d, cfg_run)
        elapsed = time.time() - t0
        if r and cls == 'empty' and plate:
            info = archive.setdefault(plate, {})
            if r.get('length', 0) > 2.0:
                info['length'] = float(r['length'])
            if r.get('width', 0) > 1.0:
                info['width'] = float(r['width'])
            h_est = float(r.get('box_height_est', 0) or 0) or float(
                r.get('empty_depth', 0) or 0)
            if 0.6 <= h_est <= 1.6:
                info['height'] = h_est
            info['updated'] = s
        calc_ms = int(round(elapsed * 1000))
        row = {'idx': i, 'session': s, 'class': cls, 'plate': plate,
               'len_guard': len_guard,
               'photo_class': photo_class,
               'vision_class': vision_cls,
               'vision_conf': (float(vrow.get('vision_conf', 0) or 0)
                               if vrow else ''),
               'vision_prob_board': (float(vrow.get('vision_prob_board', 0) or 0)
                                     if vrow else ''),
               'vision_prob_empty': (float(vrow.get('vision_prob_empty', 0) or 0)
                                     if vrow else ''),
               'vision_prob_loaded': (float(vrow.get('vision_prob_loaded', 0) or 0)
                                      if vrow else ''),
               'vision_prob_no_vehicle': (float(vrow.get('vision_prob_no_vehicle', 0) or 0)
                                         if vrow else ''),
               'vision_applied': int(vision_applied),
               'vision_agree': (int(vision_cls == pre_vision_cls)
                                if vrow else ''),
               'vision_preprocess_ms': (vrow.get('preprocess_ms', '')
                                        if vrow else ''),
               'vision_inference_ms': (vrow.get('inference_ms', '')
                                       if vrow else ''),
               'calc_ms': calc_ms,
               'frames_used': r['frames'] if r else '',
               'fill_ms': calc_ms,
               'fill_frames': r['frames'] if r else '',
               'w_min': cfg_run.get('w_min'), 'w_max': cfg_run.get('w_max'),
               'img': imgs[0] if imgs else '',
               'volume_mode': 'unified'}
        if r and ('lowcargo_raw_max' in r or 'lowcargo_reason' in r):
            row.update({'lowcargo_raw_max': float(r.get('lowcargo_raw_max', 0.0) or 0.0),
                        'lowcargo_reason': r.get('lowcargo_reason', '')})
        if feat:
            row.update({('img_' + k): v for k, v in feat.items()})
        if r:
            zero_state = cls in ('empty', 'no_vehicle')
            if r.get('kind') == 'paperbox':
                # The low-cargo grid actually found cargo (paper boxes).
                # Keep it even when the 4-class vision model said no_vehicle.
                zero_state = float(r.get('loaded', 0) or 0) <= 0.0
            load = 0.0 if zero_state else r['loaded']
            fv = 0.0 if zero_state else r['fill_volume']
            fvis = 0.0 if zero_state else r['fill_visual']
            row.update({'ok': True, 'frames': r['frames'], 'length': r['length'],
                        'width': r['width'], 'z_top': r['z_top'],
                        'capacity': r['capacity'], 'loaded': load,
                        'fill_volume': fv, 'fill_visual': fvis,
                        'coverage': r['coverage'], 'kind': r['kind'],
                        'box_height': cfg_run['box_height'],
                        'box_height_est': r.get('box_height_est', 0.0)})
        else:
            row.update({'ok': False})
        rows.append(row)
        if i % 20 == 0 or i == len(dirs):
            print('%d/%d %s %s' % (i, len(dirs), s[:8],
                                   'FAIL' if not r else
                                   'cap %.2f load %.2f vol %.1f%%' % (
                                       row['capacity'], row['loaded'],
                                       100 * row['fill_volume'])), flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(args.csv, index=False, encoding='utf-8')
    print('csv ->', args.csv, flush=True)
    if args.archive and archive:
        with open(args.archive, 'w', encoding='utf-8') as fp:
            json.dump(archive, fp, ensure_ascii=False, indent=2)
        print('archive ->', args.archive, len(archive), flush=True)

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
    doc.add_heading('渣土车方量核对（%s）' % os.path.basename(args.root), level=0)
    n_ok = int(df.ok.sum())
    n_empty = int(((df['class'] == 'empty') & df.ok).sum())
    n_loaded = int(((df['class'] == 'loaded') & df.ok).sum())
    n_board = int(((df['class'] == 'board') & df.ok).sum())
    n_no = int(((df['class'] == 'no_vehicle') & df.ok).sum())
    doc.add_paragraph(
        '共 %d 个 session：成功 %d、失败 %d；分类空载 %d、载货 %d、挡板 %d、无车 %d。'
        '统一自适应体积：正常载货（v2 kind=loaded）沿用 v2 点云体积；'
        'v2 判为 empty 时自动尝试低矮货物网格（可见底板 + 0.1m 高度网格，'
        '多帧取最大值；原始网格低于 1.6m³ 记 0；网格体积包含纸箱及其周围的沙，'
        '不能只用纸箱本体 1.05m³ 对总体积做整体缩放）；低矮网格有货时以网格体积为准，'
        '空载/无车仍按视觉分类置 0。' % (
            len(df), n_ok, len(df) - n_ok, n_empty, n_loaded, n_board, n_no))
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
        left.add_paragraph('分类：%s' % {
            'empty': '空载', 'loaded': '载货',
            'board': '挡板', 'no_vehicle': '无车'}.get(r['class'], '未知'))
        vcls = r.get('vision_class')
        if isinstance(vcls, str) and vcls:
            vlabel = {'empty': '空载', 'loaded': '载货',
                      'board': '挡板', 'no_vehicle': '无车'}.get(vcls, vcls)
            try:
                vconf = float(r.get('vision_conf', 0) or 0)
            except (TypeError, ValueError):
                vconf = 0.0
            applied = '（已用于分类）' if int(r.get('vision_applied', 0) or 0) else ''
            left.add_paragraph('视觉识别：%s  置信度：%.3f%s' % (
                vlabel, vconf, applied))
        if bool(r['ok']):
            left.add_paragraph('容量：%.2f m³' % r['capacity'])
            left.add_paragraph('实载：%.2f m³' % r['loaded'])
            left.add_paragraph('装满率（体积）：%.1f%%（计算时间%dms|帧数%s）' % (
                100 * r['fill_volume'], int(r.get('fill_ms', 0) or 0),
                r.get('fill_frames', '')))
            left.add_paragraph('装满率（%s）：%.1f%%（计算时间%dms|帧数%s）' % (
                '网格体积' if str(r.get('kind', '')) == 'paperbox' else '视觉',
                100 * r['fill_visual'], int(r.get('fill_ms', 0) or 0),
                r.get('fill_frames', '')))
            left.add_paragraph('覆盖：%.2f   长度：%.2f m   宽度：%.2f m' % (
                r['coverage'], r['length'], r['width']))
            left.add_paragraph('箱体模型：长 %.2f m，宽 %.2f~%.2f m（窄-宽-窄），箱高 %.2f m' % (
                float(r.get('length', 0)), float(r.get('w_min', 2.1)),
                float(r.get('w_max', 2.3)), float(r.get('box_height', 1.2))))
            if r['class'] in ('empty', 'no_vehicle') and float(r.get('loaded', 0) or 0) <= 0:
                pn = left.add_paragraph(
                    '无车：实载按 0 计' if r['class'] == 'no_vehicle'
                    else '空车：实载按 0 计，只保留容量')
                for rr in pn.runs:
                    rr.font.color.rgb = RGBColor(0x00, 0x60, 0xC0)
        else:
            left.add_paragraph('结果：FAIL（未检测到货箱）')
        img = r['img']
        if isinstance(img, str) and img:
            src = os.path.join(args.root, str(r['session']), 'image', img)
            try:
                im = Image.open(src).convert('RGB')
                im.thumbnail((720, 720), Image.LANCZOS)
                th = os.path.join(thumb, str(r['session']) + '.jpg')
                im.save(th, 'JPEG', quality=80)
                right.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                right.paragraphs[0].add_run().add_picture(th, width=Inches(3.4))
            except Exception:
                right.paragraphs[0].add_run('（图片读取失败）')
        else:
            right.paragraphs[0].add_run('（无照片）')
        doc.add_paragraph('')
    doc.save(args.docx)
    print('saved', args.docx, os.path.getsize(args.docx), flush=True)


if __name__ == '__main__':
    main()
