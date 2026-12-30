# -*- coding: utf-8 -*-
"""Suggest [volume] calibration values from real session recordings.

Usage:
    python calibrate_site.py <empty_truck_session_dir> [--box-height 1.40]
    python calibrate_site.py <loaded_session_dir> --loaded

The tool only reads frames.tar, converts height with the same formula as
the application (h = ref - z), filters the production height band and prints
a ready-to-paste config snippet.  It deliberately does not need Open3D.
"""
import argparse
import os
import sys
import tarfile

import numpy


def read_pcd_fp(fp):
    header = {}
    while True:
        line = fp.readline()
        if not line:
            return None
        text = line.decode('utf-8', 'ignore').strip()
        if not text:
            continue
        if text.startswith('DATA'):
            break
        parts = text.split()
        header[parts[0]] = parts[1:]
    fields = header['FIELDS']
    sizes = [int(v) for v in header['SIZE']]
    types = header['TYPE']
    n = int(header['POINTS'][0])
    mp = {('F', 4): 'f4', ('F', 8): 'f8', ('U', 1): 'u1', ('U', 2): 'u2',
          ('U', 4): 'u4', ('I', 1): 'i1', ('I', 2): 'i2', ('I', 4): 'i4'}
    dt = [(name, numpy.dtype(mp[(t, s)])) for name, s, t in zip(fields, sizes, types)]
    raw = fp.read(n * numpy.dtype(dt).itemsize)
    return numpy.frombuffer(raw, dtype=dt, count=n)


def iter_frames(session_dir, max_frames=20):
    tars = [n for n in os.listdir(session_dir) if n.endswith('.tar')]
    if not tars:
        return
    with tarfile.open(os.path.join(session_dir, tars[0]), 'r') as tf:
        members = [m for m in tf.getmembers() if m.name.endswith('.pcd')]
        idxs = numpy.linspace(0, len(members) - 1, min(max_frames, len(members)))
        for i in sorted(set(int(round(v)) for v in idxs)):
            fp = tf.extractfile(members[i])
            arr = read_pcd_fp(fp)
            if arr is None:
                continue
            xyz = numpy.column_stack((arr['x'], arr['y'], arr['z']))
            xyz = xyz[numpy.isfinite(xyz).all(axis=1)].astype(numpy.float64)
            if len(xyz) > 1000:
                yield xyz


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('session')
    ap.add_argument('--box-height', type=float, default=1.40)
    ap.add_argument('--loaded', action='store_true',
                    help='use the upper percentile of the cargo surface as rim')
    ap.add_argument('--ref', type=float, default=0.0,
                    help='fixed ref_distance; 0 = median of frame means')
    args = ap.parse_args()

    frames = list(iter_frames(args.session))
    if not frames:
        print('no frames found')
        return 1
    refs = [float(numpy.mean(f[:, 2])) for f in frames]
    ref = args.ref if args.ref > 0 else float(numpy.median(refs))
    print('session: %s' % os.path.basename(args.session))
    print('frames: %d, ref_distance = %.3f m' % (len(frames), ref))

    floors, widths, lengths, rois = [], [], [], []
    for xyz in frames:
        h = ref - xyz[:, 2]
        keep = (h > 0.5) & (h < 3.2)
        if keep.sum() < 1000:
            continue
        p = xyz[keep]
        hp = h[keep]
        # dominant low surface = box floor (empty truck)
        hist, edges = numpy.histogram(hp, bins=40, range=(0.5, 1.8))
        floor = float((edges[numpy.argmax(hist)] + edges[numpy.argmax(hist) + 1]) / 2)
        floors.append(floor)
        widths.append(float(numpy.percentile(p[:, 1], 95) -
                            numpy.percentile(p[:, 1], 5)))
        lengths.append(float(numpy.percentile(p[:, 0], 98) -
                             numpy.percentile(p[:, 0], 2)))
        rois.append((numpy.percentile(p[:, 0], [2, 98]),
                     numpy.percentile(p[:, 1], [5, 95]), hp))

    if not floors:
        print('not enough points')
        return 1
    floor = float(numpy.median(floors))
    width = float(numpy.median(widths))
    length = float(numpy.median(lengths))

    # robust ROI: intersection-ish (median bounds)
    x_lo = float(numpy.median([r[0][0] for r in rois]))
    x_hi = float(numpy.median([r[0][1] for r in rois]))
    y_lo = float(numpy.median([r[1][0] for r in rois]))
    y_hi = float(numpy.median([r[1][1] for r in rois]))

    rim = floor + args.box_height
    if args.loaded:
        # cargo near the rim in a full truck
        tops = [float(numpy.percentile(r[2], 99.5)) for r in rois]
        rim = float(numpy.median(tops))

    print('\n--- paste into config ---')
    print('[volume]')
    print('floor_height = %.2f' % floor)
    print('rim_height = %.2f' % rim)
    print('box_height = %.2f' % max(0.5, rim - floor))
    print('roi_x = (%.2f, %.2f)' % (x_lo, x_hi))
    print('roi_y = (%.2f, %.2f)' % (y_lo, y_hi))
    print('default_width = %.2f' % width)
    print('# detected outer length %.2f m, width %.2f m' % (length, width))
    print('# NOTE: narrow roi_x / roi_y manually if background (walls,')
    print('#       adjacent lane) is still inside the ROI.')
    print('# NOTE: --loaded only checks rim height; calibrate with an empty truck.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
