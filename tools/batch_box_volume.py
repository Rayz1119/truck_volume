# -*- coding: utf-8 -*-
"""Batch cargo-box volume: auto-detect the box rectangle, then integrate.

Pipeline
--------
1. project points to x-y, 0.1 m density grid, connected components;
2. keep the compact component with truck-box dimensions (L 4-10 m, W 1.8-3 m);
3. read the dense cargo-surface z (histogram mode) and the box top (p95);
4. box bottom = box top - box_height (per truck type, default 1.2 m);
5. narrow-wide-narrow width profile 2.1-2.3 m; integrate capacity and load.

Usage:
    python tools/batch_box_volume.py "C:\\path\\file.pcd"
    python tools/batch_box_volume.py "D:\\坑卖\\20260624\\<session>" --box-height 1.2
    python tools/batch_box_volume.py "D:\\坑卖\\20260624" --limit 20
"""
import argparse
import csv
import os
import sys
import tarfile

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from realdata_probe import read_pcd  # noqa: E402

_trapz = getattr(numpy, 'trapezoid', None) or numpy.trapz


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
    dt = [(name, numpy.dtype(mp[(t, s)]))
          for name, s, t in zip(fields, sizes, types)]
    raw = fp.read(n * numpy.dtype(dt).itemsize)
    return numpy.frombuffer(raw, dtype=dt, count=n)


def iter_frames(path, max_frames=10):
    if os.path.isdir(path):
        tars = [n for n in os.listdir(path) if n.endswith('.tar')]
        if not tars:
            return
        path = os.path.join(path, tars[0])
    if not path.endswith('.tar'):
        arr, _, _ = read_pcd(path)
        yield os.path.basename(path), arr
        return
    with tarfile.open(path, 'r') as tf:
        members = [m for m in tf.getmembers() if m.name.endswith('.pcd')]
        idxs = numpy.linspace(0, len(members) - 1, min(max_frames, len(members)))
        for i in sorted(set(int(round(v)) for v in idxs)):
            arr = read_pcd_fp(tf.extractfile(members[i]))
            if arr is not None:
                yield members[i].name, arr


def _components(grid):
    """4-neighbour connected components on a 2D bool grid; returns labels."""
    ny, nx = grid.shape
    labels = numpy.zeros((ny, nx), dtype=numpy.int32)
    cur = 0
    for i in range(ny):
        for j in range(nx):
            if not grid[i, j] or labels[i, j]:
                continue
            cur += 1
            stack = [(i, j)]
            labels[i, j] = cur
            while stack:
                a, b = stack.pop()
                for da, db in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    u, v = a + da, b + db
                    if 0 <= u < ny and 0 <= v < nx and grid[u, v] \
                            and not labels[u, v]:
                        labels[u, v] = cur
                        stack.append((u, v))
    return labels, cur


def detect_box(xyz, res=0.10, min_count=3,
               l_range=(4.0, 10.0), w_range=(1.8, 3.0)):
    """Return (box_points, info) or (None, info)."""
    x, y = xyz[:, 0], xyz[:, 1]
    x0, x1 = numpy.percentile(x, [0.5, 99.5])
    y0, y1 = numpy.percentile(y, [0.5, 99.5])
    nx = max(3, int((x1 - x0) / res) + 1)
    ny = max(3, int((y1 - y0) / res) + 1)
    ix = numpy.clip(((x - x0) / res).astype(int), 0, nx - 1)
    iy = numpy.clip(((y - y0) / res).astype(int), 0, ny - 1)
    cnt = numpy.zeros((ny, nx), dtype=numpy.int32)
    numpy.add.at(cnt, (iy, ix), 1)
    grid = cnt >= min_count
    labels, nlab = _components(grid)
    best = None
    for k in range(1, nlab + 1):
        m = labels == k
        n = int(m.sum())
        if n < 20:
            continue
        cols = numpy.where(m.any(axis=0))[0]
        rows = numpy.where(m.any(axis=1))[0]
        L = (cols[-1] - cols[0] + 1) * res
        W = (rows[-1] - rows[0] + 1) * res
        if not (l_range[0] <= L <= l_range[1] and
                w_range[0] <= W <= w_range[1]):
            continue
        aspect = max(L, W) / max(1e-6, min(L, W))
        if aspect < 1.5 or aspect > 5.0:
            continue
        pts = int(cnt[m].sum())
        score = pts
        if best is None or score > best[0]:
            best = (score, k, L, W, n)
    if best is None:
        return None, {'ok': False, 'reason': 'no box component'}
    _, k, L, W, n = best
    m = labels == k
    cells = m[iy, ix]
    box = xyz[cells]
    return box, {'ok': True, 'length': float(L), 'width': float(W),
                 'cells': n, 'points': len(box)}


def width_profile(z, z_b, z_t, w_min, w_max):
    h = max(1e-6, z_t - z_b)
    mid = (z_b + z_t) / 2.0
    return w_min + (w_max - w_min) * (1.0 - ((z - mid) / (h / 2.0)) ** 2)


def integral_w(z, z_b, z_t, w_min, w_max, n=200):
    if z <= z_b:
        return 0.0
    zz = numpy.linspace(z_b, min(z, z_t), n)
    return float(_trapz(width_profile(zz, z_b, z_t, w_min, w_max), zz))


def frame_volume(arr, box_height=1.2, w_min=2.1, w_max=2.3):
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(float)
    xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
    box, info = detect_box(xyz)
    if box is None:
        return None, info
    z = box[:, 2]
    hist, edges = numpy.histogram(z, bins=60)
    mode = float((edges[numpy.argmax(hist)] + edges[numpy.argmax(hist) + 1]) / 2)
    slab = box[(z > mode - 0.35) & (z < mode + 0.35)]
    if len(slab) < 50:
        return None, {'ok': False, 'reason': 'no dense slab'}
    z_top = float(numpy.percentile(slab[:, 2], 97))
    z_bot = z_top - float(box_height)
    L = info['length']
    cap = L * integral_w(z_top, z_bot, z_top, w_min, w_max)
    # per-x cargo surface (95th pct), gap-filled
    x0 = float(numpy.percentile(box[:, 0], 1))
    res = 0.10
    xs = numpy.arange(x0, x0 + L, res)
    surf = numpy.full(len(xs), numpy.nan)
    for i, xa in enumerate(xs):
        m = (box[:, 0] >= xa) & (box[:, 0] < xa + res)
        if m.sum() < 3:
            continue
        zs = float(numpy.percentile(box[m, 2], 95))
        surf[i] = min(max(zs, z_bot), z_top)
    good = numpy.isfinite(surf)
    if good.sum() < 3:
        return None, {'ok': False, 'reason': 'no cargo slices'}
    surf = numpy.interp(numpy.arange(len(xs)), numpy.flatnonzero(good),
                        surf[good])
    load = 0.0
    for zs in surf:
        load += res * integral_w(zs, z_bot, z_top, w_min, w_max)
    return {
        'ok': True, 'length': L, 'width': info['width'],
        'z_top': z_top, 'z_bottom': z_bot, 'box_height': box_height,
        'capacity': cap, 'loaded': load,
        'fill': load / cap if cap > 0 else 0.0,
        'coverage': float(good.sum()) / len(xs),
        'points': len(box),
    }, info


def run_path(path, box_height=1.2, w_min=2.1, w_max=2.3, max_frames=10):
    rows = []
    for name, arr in iter_frames(path, max_frames):
        r, info = frame_volume(arr, box_height, w_min, w_max)
        if r:
            r['frame'] = name
            rows.append(r)
    if not rows:
        return None
    return {
        'frames': len(rows),
        'length': float(numpy.median([r['length'] for r in rows])),
        'width': float(numpy.median([r['width'] for r in rows])),
        'z_top': float(numpy.median([r['z_top'] for r in rows])),
        'capacity': float(numpy.median([r['capacity'] for r in rows])),
        'loaded': float(numpy.median([r['loaded'] for r in rows])),
        'fill': float(numpy.median([r['fill'] for r in rows])),
        'coverage': float(numpy.median([r['coverage'] for r in rows])),
        'details': rows,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='+')
    ap.add_argument('--box-height', type=float, default=1.2)
    ap.add_argument('--w-min', type=float, default=2.1)
    ap.add_argument('--w-max', type=float, default=2.3)
    ap.add_argument('--max-frames', type=int, default=10)
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--csv', type=str, default='')
    args = ap.parse_args()

    sessions = []
    for path in args.paths:
        if os.path.isdir(path) and not any(
                n.endswith('.tar') for n in os.listdir(path)):
            dirs = sorted(d for d in os.listdir(path)
                          if os.path.isdir(os.path.join(path, d)))
            if args.limit:
                dirs = dirs[:args.limit]
            sessions.extend(os.path.join(path, d) for d in dirs)
        else:
            sessions.append(path)

    out = []
    for s in sessions:
        name = os.path.basename(os.path.normpath(s))
        r = run_path(s, args.box_height, args.w_min, args.w_max,
                     args.max_frames)
        if not r:
            print('%-36s FAIL' % name)
            continue
        suspect = not (2.5 <= r['z_top'] <= 4.0 and
                       1.8 <= r['width'] <= 3.0 and r['coverage'] >= 0.7)
        print('%-36s cap %6.2f load %6.2f fill %5.1f%% cov %.2f%s' % (
            name, r['capacity'], r['loaded'], 100 * r['fill'],
            r['coverage'], '  ?' if suspect else ''))
        r['session'] = name
        r['suspect'] = suspect
        out.append(r)

    if args.csv and out:
        with open(args.csv, 'w', newline='', encoding='utf-8') as fp:
            wr = csv.writer(fp)
            wr.writerow(['session', 'frames', 'length', 'width', 'z_top',
                         'capacity', 'loaded', 'fill', 'coverage', 'suspect'])
            for r in out:
                wr.writerow([r['session'], r['frames'], '%.3f' % r['length'],
                             '%.3f' % r['width'], '%.3f' % r['z_top'],
                             '%.3f' % r['capacity'], '%.3f' % r['loaded'],
                             '%.4f' % r['fill'], '%.3f' % r['coverage'],
                             int(r['suspect'])])
        print('csv ->', args.csv)


if __name__ == '__main__':
    main()
