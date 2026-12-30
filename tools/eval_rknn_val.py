# -*- coding: utf-8 -*-
"""Evaluate state4_v3.rknn on the 184-image validation manifest, RGB vs BGR.

The raw 0624 images are already on the board under /root/20260624.
Manifest: models/val_labels.csv (filename,class).

Usage:
  PYTHONPATH=/opt/lidar_app/rknnlibs:/opt/lidar_app/pylibs \
  python3 /root/lidar_app/tools/eval_rknn_val.py \
    --model /root/lidar_app/models/state4_v3.rknn \
    --manifest /root/lidar_app/models/val_labels.csv \
    --root /root/20260624
"""
import argparse
import collections
import csv
import os
import sys

import numpy as np
from rknnlite.api import RKNNLite

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vision_classify import CLASSES, preprocess  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', required=True)
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--root', default='/root/20260624')
    ap.add_argument('--limit', type=int, default=0)
    args = ap.parse_args()

    index = {}
    for base, _, files in os.walk(args.root):
        for f in files:
            if f.lower().endswith(('.jpg', '.jpeg', '.png')):
                index.setdefault(f, os.path.join(base, f))
    with open(args.manifest, encoding='utf-8') as fp:
        rows = list(csv.DictReader(fp))
    if args.limit:
        rows = rows[:args.limit]

    rknn = RKNNLite()
    print('load:', rknn.load_rknn(args.model))
    print('init:', rknn.init_runtime(core_mask=RKNNLite.NPU_CORE_0))

    stats = {v: {'ok': collections.Counter(), 'total': collections.Counter()}
             for v in ('rgb', 'bgr')}
    missing = 0
    for i, r in enumerate(rows, 1):
        f = r['filename']
        cl = r['class']
        p = index.get(f)
        if not p:
            missing += 1
            continue
        x = preprocess(p)                     # float32 NCHW RGB 0..1
        for variant in ('rgb', 'bgr'):
            xv = x if variant == 'rgb' else x[:, ::-1]
            arr = np.clip(xv * 255.0 + 0.5, 0, 255).astype(np.uint8)
            arr = arr.transpose(0, 2, 3, 1)   # NHWC
            out = rknn.inference(inputs=[arr], data_type='uint8',
                                 data_format='nhwc')[0][0]
            pred = CLASSES[int(np.argmax(out))]
            stats[variant]['total'][cl] += 1
            if pred == cl:
                stats[variant]['ok'][cl] += 1
        if i % 20 == 0:
            print('progress', i, flush=True)

    print('missing:', missing)
    for variant in ('rgb', 'bgr'):
        s = stats[variant]
        ok = sum(s['ok'].values())
        total = sum(s['total'].values())
        print('===', variant, 'accuracy %.4f (%d/%d)' % (ok / max(1, total), ok, total))
        for cl in CLASSES:
            print('   %-12s %d/%d' % (cl, s['ok'][cl], s['total'][cl]))


if __name__ == '__main__':
    main()
