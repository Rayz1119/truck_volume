# -*- coding: utf-8 -*-
"""Batch cargo-box volume v2.

Fixes over v1:
  * gravity alignment: the vertical axis is derived from the road plane, so
    a 180-degree flipped PCD is handled the same way;
  * front-board (閹糕剝婢? exclusion: a full-width slab standing >0.15 m above
    the cargo surface at an end is removed before measuring length/top;
  * box top from the side-wall rim (not the highest cargo/board point);
  * reports both volume fill and visual/peak fill.

Usage:
    python tools/batch_box_volume_v2.py <pcd|session|root> ... --csv out.csv
"""
import argparse
import csv
import os
import sys
import tarfile
import time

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


def gravity_align(xyz, q=55):
    """Return points with z = height above the fitted road plane."""
    rng = numpy.random.RandomState(0)
    z = xyz[:, 2]
    # road/ground is the far (large-z) part of the scene
    thr = numpy.percentile(z, q)
    far = xyz[z > thr]
    pts = far if len(far) > 1500 else xyz
    if len(pts) > 20000:
        pts = pts[rng.choice(len(pts), 20000, replace=False)]
    best, bestc = None, -1
    for _ in range(500):
        p1, p2, p3 = pts[rng.choice(len(pts), 3, replace=False)]
        n = numpy.cross(p2 - p1, p3 - p1)
        ln = numpy.linalg.norm(n)
        if ln < 1e-9:
            continue
        n /= ln
        d = -n.dot(p1)
        if abs(n[2]) < 0.9:
            continue
        c = int(numpy.sum(numpy.abs(pts.dot(n) + d) < 0.06))
        if c > bestc:
            bestc, best = c, (n, d)
    if best is None or bestc < 200:
        out = xyz.copy()
        return out, None
    n, d = best
    m = numpy.abs(pts.dot(n) + d) < 0.06
    c = pts[m].mean(axis=0)
    _, _, vt = numpy.linalg.svd(pts[m] - c, full_matrices=False)
    n = vt[-1] / numpy.linalg.norm(vt[-1])
    d = -n.dot(c)
    if n[2] < 0:
        n, d = -n, -d
    h = -(xyz.dot(n) + d) / numpy.linalg.norm(n)
    out = xyz.copy()
    out[:, 2] = h
    return out, (n, d, bestc)


def _components(grid):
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
               l_range=(4.0, 10.0), w_range=(1.5, 5.5)):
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
        if aspect < 1.3 or aspect > 6.0:
            continue
        yc = y0 + (rows[0] + rows[-1]) / 2.0 * res
        pts = int(cnt[m].sum())
        # lane prior: the truck box is near the lane centre (y ~ 0);
        # side walls / ramps at |y| > 1.5 must not win.
        score = pts if abs(yc) < 1.5 else pts * 0.02
        if best is None or score > best[0]:
            best = (score, k, L, W, n)
    if best is None:
        return None, {'ok': False, 'reason': 'no box component'}
    _, k, L, W, n = best
    m = labels == k
    box = xyz[m[iy, ix]]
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


def _trim_board(box, cfg):
    """Remove a full-width slab standing above the cargo at an end."""
    x, y, z = box[:, 0], box[:, 1], box[:, 2]
    x_lo, x_hi = numpy.percentile(x, [1, 99])
    y_lo, y_hi = numpy.percentile(y, [2, 98])
    W = max(0.5, y_hi - y_lo)
    hist, edges = numpy.histogram(z, bins=60)
    mode = (edges[numpy.argmax(hist)] + edges[numpy.argmax(hist) + 1]) / 2
    m = float(cfg['board_rise'])
    slices = numpy.arange(x_lo, x_hi, 0.10)
    top = numpy.full(len(slices), numpy.nan)
    span = numpy.full(len(slices), numpy.nan)
    for i, xa in enumerate(slices):
        mm = (x >= xa) & (x < xa + 0.10)
        if mm.sum() < 3:
            continue
        top[i] = numpy.percentile(z[mm], 95)
        span[i] = numpy.percentile(y[mm], 95) - numpy.percentile(y[mm], 5)
    good = numpy.isfinite(top)
    if good.sum() < 5:
        return box, None
    slab = good & (top > mode + m) & (span > 0.55 * W)
    if slab.sum() < 2:
        return box, None
    # only trim contiguous runs at either end
    idx = numpy.flatnonzero(slab)
    keep = numpy.ones(len(box), dtype=bool)
    trim_ranges = []
    # left end: from x_lo while slab
    j = 0
    while j < len(slices) and not good[j]:
        j += 1
    k = j
    while k < len(slices) and slab[k]:
        k += 1
    if k - j >= 2:
        trim_ranges.append((slices[j], slices[min(k, len(slices) - 1)] + 0.1))
    # right end
    j2 = len(slices) - 1
    while j2 >= 0 and not good[j2]:
        j2 -= 1
    k2 = j2
    while k2 >= 0 and slab[k2]:
        k2 -= 1
    if j2 - k2 >= 2:
        trim_ranges.append((max(0, slices[k2]) - 0.1, slices[j2] + 0.1))
    for a, b in trim_ranges:
        keep &= ~((x >= a) & (x <= b))
    if keep.sum() < 0.5 * len(box):
        return box, None
    return box[keep], {'trim': trim_ranges, 'mode': mode}


def rim_height(box, cfg):
    """Top of the side walls, away from the board strip."""
    x, y, z = box[:, 0], box[:, 1], box[:, 2]
    y_lo, y_hi = numpy.percentile(y, [2, 98])
    band = min(0.15, 0.08 * max(0.5, y_hi - y_lo))
    side = (y < y_lo + band) | (y > y_hi - band)
    if side.sum() < 30:
        return None
    x_lo, x_hi = numpy.percentile(x, [1, 99])
    tops = []
    for xa in numpy.arange(x_lo, x_hi, 0.10):
        mm = side & (x >= xa) & (x < xa + 0.10)
        if mm.sum() < 3:
            continue
        tops.append(numpy.percentile(z[mm], 95))
    if len(tops) < 5:
        return None
    tops = numpy.array(tops)
    return float(numpy.median(tops))


def frame_volume(arr, cfg):
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(float)
    xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
    legacy = bool(cfg.get('legacy', False))
    invalid = 0.0 if legacy else (float(numpy.mean(xyz[:, 2] < 0.5)) if len(xyz) else 0.0)
    if not legacy:
        xyz = xyz[xyz[:, 2] > 0.5]
    q = 55 if legacy else (85 if invalid > 0.05 else 55)
    xyz, plane = gravity_align(xyz, q=q)
    box, info = detect_box(xyz, w_range=((1.5, 5.5) if invalid > 0.05 else (1.7, 3.5)))
    if box is None:
        return None, info
    box, trim = _trim_board(box, cfg)
    info.update(trim or {})
    z = box[:, 2]
    hist, edges = numpy.histogram(z, bins=60)
    mode = float((edges[numpy.argmax(hist)] + edges[numpy.argmax(hist) + 1]) / 2)
    h_top = rim_height(box, cfg)
    if h_top is None:
        h_top = mode + 0.10
    if h_top < mode + 0.02:
        h_top = mode + 0.02
    H = float(cfg['box_height'])
    h_bot = h_top - H
    x_lo, x_hi = numpy.percentile(box[:, 0], [1, 99])
    res = 0.10
    xs = numpy.arange(x_lo, x_hi, res)
    surf = numpy.full(len(xs), numpy.nan)
    yc = (numpy.percentile(box[:, 1], 2) + numpy.percentile(box[:, 1], 98)) / 2
    half = max(0.5, (numpy.percentile(box[:, 1], 98) -
                     numpy.percentile(box[:, 1], 2)) / 2)
    center = numpy.abs(box[:, 1] - yc) < 0.7 * half
    if center.sum() < 50:
        center = numpy.ones(len(box), dtype=bool)
    for i, xa in enumerate(xs):
        mm = center & (box[:, 0] >= xa) & (box[:, 0] < xa + res)
        if mm.sum() < 3:
            continue
        surf[i] = min(max(numpy.percentile(box[mm, 2], 95), h_bot), h_top)
    good = numpy.isfinite(surf)
    if good.sum() < 3:
        return None, {'ok': False, 'reason': 'no cargo slices'}
    if invalid > 0.05:
        # 0618-style frames: trim to the longest contiguous cargo run
        start = None
        run = (0, -1)
        for i, g in enumerate(good):
            if g and start is None:
                start = i
            if start is not None and (not g or i == len(good) - 1):
                end = i - 1 if not g else i
                if end - start > run[1] - run[0]:
                    run = (start, end)
                start = None
        start, end = run
        if end - start < 10:
            return None, {'ok': False, 'reason': 'cargo run too short'}
    else:
        start, end = 0, len(xs) - 1
    xs = xs[start:end + 1]
    surf = surf[start:end + 1]
    good = good[start:end + 1]
    surf = numpy.interp(numpy.arange(len(xs)), numpy.flatnonzero(good), surf[good])
    L_auto = float(len(xs) * res)
    L = L_auto
    if cfg.get('box_length') and float(cfg['box_length']) > 2.0:
        L = float(cfg['box_length'])
    x_lo = float(xs[0])
    x_hi = float(xs[-1]) + res
    # Fixed-length model (default 5.6 m): keep capacity and load on the same
    # length by scaling the slice spacing to L / number_of_slices.
    dx = L / max(1, len(xs))
    cap = L * integral_w(h_top, h_bot, h_top, cfg['w_min'], cfg['w_max'])
    load = sum(dx * integral_w(s, h_bot, h_top, cfg['w_min'], cfg['w_max'])
               for s in surf)
    fill_vol = load / cap if cap > 0 else 0.0
    fill_vis = (float(numpy.median(surf)) - h_bot) / H if H > 0 else 0.0
    # surface roughness (stones vs smooth floor/road) in the centre band
    zc = box[center, 2]
    xc = box[center, 0]
    rough = 0.0
    if len(zc) > 100:
        nb = max(1, int((x_hi - x_lo) / 0.2))
        bidx = numpy.clip(((xc - x_lo) / 0.2).astype(int), 0, nb - 1)
        med = numpy.zeros(nb)
        for b in range(nb):
            vals = zc[bidx == b]
            med[b] = numpy.median(vals) if len(vals) else numpy.nan
        good_b = numpy.isfinite(med)
        if good_b.sum() >= 2:
            med_full = numpy.interp(numpy.arange(nb), numpy.flatnonzero(good_b),
                                    med[good_b])
            rough = float(numpy.std(zc - med_full[bidx]))
    rim_gap = h_top - float(numpy.median(surf))
    if rim_gap > 0.30:
        kind = 'empty'
    elif rim_gap < 0.10 and rough < 0.02:
        kind = 'road'
    else:
        kind = 'loaded'
    return {
        'ok': True, 'length': L, 'auto_length': L_auto,
        'width': float(numpy.percentile(box[:, 1], 98) -
                       numpy.percentile(box[:, 1], 2)),
        'z_top': h_top, 'z_bottom': h_bot, 'box_height': H,
        'capacity': cap, 'loaded': load if kind != 'empty' else 0.0,
        'fill_volume': fill_vol if kind != 'empty' else 0.0,
        'fill_visual': min(1.0, max(0.0, fill_vis)) if kind != 'empty' else 0.0,
        'coverage': float(good.sum()) / len(xs),
        'points': len(box), 'trim': trim is not None,
        'kind': kind, 'rim_gap': rim_gap, 'rough': rough,
        'empty_depth': max(0.0, h_top - float(numpy.median(surf))),
        'box_height_est': max(0.0, float(numpy.percentile(box[:, 2], 95)) - float(numpy.percentile(box[center, 2], 5))),
    }, info


def run_path(path, cfg):
    rows = []
    for name, arr in iter_frames(path, cfg['max_frames']):
        r, info = frame_volume(arr, cfg)
        if r:
            r['frame'] = name
            rows.append(r)
    if not rows:
        return None
    med = lambda k: float(numpy.median([r[k] for r in rows]))
    kinds = [r.get('kind', '?') for r in rows]
    kind = max(set(kinds), key=kinds.count)
    return {
        'frames': len(rows), 'length': med('length'), 'width': med('width'),
        'auto_length': med('auto_length'),
        'z_top': med('z_top'), 'capacity': med('capacity'),
        'loaded': med('loaded'), 'fill_volume': med('fill_volume'),
        'fill_visual': med('fill_visual'), 'coverage': med('coverage'),
        'empty_depth': med('empty_depth'),
        'box_height_est': med('box_height_est'),
        'kind': kind, 'details': rows,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='+')
    ap.add_argument('--box-height', type=float, default=1.2)
    ap.add_argument('--box-length', type=float, default=5.6)
    ap.add_argument('--w-min', type=float, default=2.1)
    ap.add_argument('--w-max', type=float, default=2.3)
    ap.add_argument('--board-rise', type=float, default=0.15)
    ap.add_argument('--max-frames', type=int, default=10)
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--csv', type=str, default='')
    ap.add_argument('--legacy', action='store_true')
    args = ap.parse_args()
    cfg = {'box_height': args.box_height, 'box_length': args.box_length,
           'w_min': args.w_min,
           'w_max': args.w_max, 'board_rise': args.board_rise,
           'max_frames': args.max_frames, 'legacy': args.legacy}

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
        t0 = time.time()
        r = run_path(s, cfg)
        elapsed = time.time() - t0
        if not r:
            print('%-36s FAIL' % name)
            continue
        suspect = (r['kind'] == 'road' or
                   not (2.0 <= r['z_top'] <= 4.0 and
                        1.8 <= r['width'] <= 3.0 and r['coverage'] >= 0.7))
        print('%-36s cap %6.2f load %6.2f vol %5.1f%% vis %5.1f%% cov %.2f %-6s%s' % (
            name, r['capacity'], r['loaded'],
            100 * r['fill_volume'], 100 * r['fill_visual'],
            r['coverage'], r['kind'], '  ?' if suspect else ''))
        r['session'] = name
        r['suspect'] = suspect
        r['calc_ms'] = int(round(elapsed * 1000))
        r['fill_ms'] = r['calc_ms']
        r['fill_frames'] = r['frames']
        out.append(r)

    if args.csv and out:
        with open(args.csv, 'w', newline='', encoding='utf-8') as fp:
            wr = csv.writer(fp)
            wr.writerow(['session', 'calc_ms', 'frames', 'fill_ms',
                         'fill_frames', 'length', 'width', 'w_min', 'w_max',
                         'z_top', 'capacity', 'loaded', 'fill_volume',
                         'fill_visual', 'coverage', 'kind', 'suspect'])
            for r in out:
                wr.writerow([r['session'], r['calc_ms'], r['frames'],
                             r['fill_ms'], r['fill_frames'],
                             '%.3f' % r['length'],
                             '%.3f' % r['width'],
                             '%.2f' % cfg['w_min'], '%.2f' % cfg['w_max'],
                             '%.3f' % r['z_top'],
                             '%.3f' % r['capacity'], '%.3f' % r['loaded'],
                             '%.4f' % r['fill_volume'],
                             '%.4f' % r['fill_visual'],
                             '%.3f' % r['coverage'], r['kind'],
                             int(r['suspect'])])
        print('csv ->', args.csv)


if __name__ == '__main__':
    main()










