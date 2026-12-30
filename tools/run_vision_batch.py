# -*- coding: utf-8 -*-
"""Run the 4-class vision model on every session's first image (batch, one model load).

On the board:
  PYTHONPATH=/opt/lidar_app/rknnlibs:/opt/lidar_app/pylibs \
  python3 /root/lidar_app/tools/run_vision_batch.py \
    --root /root/20260624 \
    --model /root/lidar_app/models/state4_v3_fp16.rknn \
    --out /root/lidar_app/vision_results.csv

Output CSV columns:
  session,image,vision_class,vision_conf,vision_prob_board,vision_prob_empty,
  vision_prob_loaded,vision_prob_no_vehicle,preprocess_ms,inference_ms
"""
import argparse
import csv
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vision_classify import CLASSES, load_classifier  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--model', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--backend', choices=['auto', 'onnx', 'rknn'], default='auto')
    args = ap.parse_args()

    clf = load_classifier(args.model, args.backend)
    dirs = []
    for d in sorted(os.listdir(args.root)):
        p = os.path.join(args.root, d)
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, 'frames.tar')):
            dirs.append(d)
    if args.limit:
        dirs = dirs[:args.limit]

    out_rows = []
    t_all = time.time()
    for i, s in enumerate(dirs, 1):
        idir = os.path.join(args.root, s, 'image')
        imgs = sorted(f for f in os.listdir(idir)
                      if f.lower().endswith(('.jpg', '.jpeg', '.png'))) \
            if os.path.isdir(idir) else []
        if not imgs:
            print('no image:', s, flush=True)
            continue
        image = imgs[0]
        try:
            r = clf.predict(os.path.join(idir, image))
        except Exception as e:
            print('vision failed:', s, repr(e), flush=True)
            continue
        probs = r.get('probs', {})
        out_rows.append({
            'session': s, 'image': image,
            'vision_class': r['class'],
            'vision_conf': round(float(r['confidence']), 6),
            'vision_prob_board': round(float(probs.get('board', 0)), 6),
            'vision_prob_empty': round(float(probs.get('empty', 0)), 6),
            'vision_prob_loaded': round(float(probs.get('loaded', 0)), 6),
            'vision_prob_no_vehicle': round(float(probs.get('no_vehicle', 0)), 6),
            'preprocess_ms': r.get('preprocess_ms', ''),
            'inference_ms': r.get('inference_ms', ''),
        })
        if i % 20 == 0 or i == len(dirs):
            print('%d/%d %s %s %.3f (%.0fs)' % (
                i, len(dirs), s[:8], r['class'], r['confidence'],
                time.time() - t_all), flush=True)

    with open(args.out, 'w', newline='', encoding='utf-8') as fp:
        fieldnames = ['session', 'image', 'vision_class', 'vision_conf',
                      'vision_prob_board', 'vision_prob_empty',
                      'vision_prob_loaded', 'vision_prob_no_vehicle',
                      'preprocess_ms', 'inference_ms']
        w = csv.DictWriter(fp, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(out_rows)
    print('wrote', args.out, len(out_rows), 'sessions', flush=True)


if __name__ == '__main__':
    main()
