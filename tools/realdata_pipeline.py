# -*- coding: utf-8 -*-
"""Offline comparison on a few real sessions: legacy vs new engine."""
import os
import sys
import tarfile

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, '..', 'src')
sys.path.insert(0, HERE)
sys.path.insert(0, APP)

from realdata_probe import read_pcd
import volume_engine
import legacy_volume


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


def read_session(path, max_frames=6):
    tars = [n for n in os.listdir(path) if n.endswith('.tar')]
    if not tars:
        return []
    frames = []
    with tarfile.open(os.path.join(path, tars[0]), 'r') as tf:
        members = [m for m in tf.getmembers() if m.name.endswith('.pcd')]
        idxs = numpy.linspace(0, len(members) - 1, min(max_frames, len(members)))
        for i in sorted(set(int(round(v)) for v in idxs)):
            fp = tf.extractfile(members[i])
            arr = read_pcd_fp(fp)
            if arr is None:
                continue
            xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(numpy.float64)
            xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
            frames.append((members[i].name, xyz))
    return frames


def largest_component(xyz, vox=0.12):
    if len(xyz) == 0:
        return xyz
    keys = numpy.floor(xyz / vox).astype(numpy.int32)
    uniq, inv = numpy.unique(keys, axis=0, return_inverse=True)
    key_to_idx = {tuple(int(v) for v in k): i for i, k in enumerate(uniq)}
    n = len(uniq)
    seen = numpy.zeros(n, dtype=bool)
    best_labels = numpy.zeros(n, dtype=bool)
    best_count = -1
    offsets = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
               for dz in (-1, 0, 1) if not (dx == dy == dz == 0)]
    for start in range(n):
        if seen[start]:
            continue
        stack = [start]
        seen[start] = True
        comp = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            kx, ky, kz = uniq[cur]
            for dx, dy, dz in offsets:
                j = key_to_idx.get((int(kx + dx), int(ky + dy), int(kz + dz)))
                if j is not None and not seen[j]:
                    seen[j] = True
                    stack.append(j)
        if len(comp) > best_count:
            best_count = len(comp)
            best_labels[:] = False
            best_labels[comp] = True
    keep = best_labels[inv]
    return xyz[keep]


def preprocess(xyz, ref, hmin=0.7, hmax=3.0, box_length=0.0,
               no_cluster=False, roi_x=None, roi_y=None):
    h = ref - xyz[:, 2]
    sel = (h > hmin) & (h < hmax)
    xyz = xyz[sel].copy()
    xyz[:, 2] = h[sel]
    if roi_x is not None:
        xyz = xyz[(xyz[:, 0] >= roi_x[0]) & (xyz[:, 0] <= roi_x[1])]
    if roi_y is not None:
        xyz = xyz[(xyz[:, 1] >= roi_y[0]) & (xyz[:, 1] <= roi_y[1])]
    if not no_cluster:
        xyz = largest_component(xyz)
    R, c, ang = volume_engine.estimate_yaw_correction(xyz)
    if R is not None:
        xyz = (xyz - c).dot(R.T) + c
    return xyz, (numpy.degrees(ang) if R is not None else 0.0)


def run_session(path, ref=0.0, rim=2.30, floor=0.85, box_length=0.0,
                max_frames=6, plate_end='auto', no_cluster=False,
                roi_x=None, roi_y=None, box_width=0.0):
    frames = read_session(path, max_frames)
    if not frames:
        return
    name = os.path.basename(path)[:8]
    # fixed reference: use the median of the session if no global value
    refs = [float(numpy.mean(z[:, 2])) for _, z in frames]
    ref_s = float(numpy.median(refs))
    if ref is None or ref <= 0:
        ref = ref_s
    print('\n=== %s  ref=%.2f (session %.2f) frames=%d' % (
        name, ref, ref_s, len(frames)))
    if abs(ref - ref_s) > 0.5:
        print('  WARNING: ref differs from the session mean by %.2f m; '
              'use the site-calibrated ref_distance.' % (ref - ref_s))
    rows = []
    infos = []
    for fname, xyz in frames:
        p, yaw = preprocess(xyz, ref, box_length=box_length,
                            no_cluster=no_cluster, roi_x=roi_x, roi_y=roi_y)
        if len(p) < 300:
            print('  %s few points %d' % (fname, len(p)))
            continue
        x_span = float(p[:, 0].max() - p[:, 0].min())
        y_span = float(p[:, 1].max() - p[:, 1].min())
        if x_span < 2.0 or y_span < 1.0:
            print('  %-30s SKIP: extent %.1f x %.1f m, not a truck '
                  '(empty lane/background?)' % (fname, x_span, y_span))
            continue
        L = box_length
        if not L:
            L = float(numpy.percentile(p[:, 0], 99.7) - numpy.percentile(p[:, 0], 0.3))
            L = float(numpy.clip(L, 3.0, 10.0))
        cfg = {'rim_height': rim, 'floor_height': floor,
               'plate_end': plate_end, 'output_mode': 'deficit'}
        if roi_x is not None:
            cfg['roi_x'] = tuple(roi_x)
        if roi_y is not None:
            cfg['roi_y'] = tuple(roi_y)
        res = volume_engine.analyse_frame(p, box_length=L, box_width=box_width,
                                          cfg=cfg)
        leg = legacy_volume.legacy_volume(p, box_length=L)
        ok = bool(res.get('ok'))
        new_vol = float(res.get('volume', 0.0)) if ok else float('nan')
        rows.append((fname, len(p), leg['volume'], new_vol,
                     res.get('volume_load'), res.get('capacity'),
                     res.get('plate_detected'), res.get('plate_height', 0.0),
                     res.get('coverage', 0.0), res.get('quality', 0.0), yaw))
        new_txt = ('%7.2f' % new_vol) if ok else '   FAIL'
        print('  %-30s n=%5d L=%.2f yaw=%4.1f | old %7.2f | new %s | '
              'load %7.2f cap %6.2f | plate %s %.2f | cov %.2f q %.2f%s' % (
                  fname, len(p), L, yaw, leg['volume'], new_txt,
                  res.get('volume_load') or 0.0, res.get('capacity') or 0.0,
                  'Y' if res.get('plate_detected') else 'N',
                  res.get('plate_height', 0.0), res.get('coverage', 0.0),
                  res.get('quality', 0.0),
                  '' if ok else '  [' + str(res.get('reason', '')) + ']'))
        if ok:
            infos.append(res)
    if rows:
        old = numpy.array([r[2] for r in rows])
        new = numpy.array([r[3] for r in rows])
        new = new[numpy.isfinite(new)]
        if len(new):
            print('  summary old mean %.2f std %.2f range %.2f | new mean %.2f '
                  'std %.2f range %.2f' % (
                      old.mean(), old.std(), old.max() - old.min(),
                      new.mean(), new.std(), new.max() - new.min()))
        else:
            print('  summary old mean %.2f std %.2f | new: no valid frame' % (
                old.mean(), old.std()))
    if infos:
        agg = volume_engine.aggregate(
            infos, {'rim_height': rim, 'floor_height': floor})
        print('  FINAL volume %.2f m3 | load %s m3 | capacity %s m3 | '
              'quality %.2f | used %d/%d' % (
                  agg['volume'],
                  ('%.2f' % agg['volume_load']) if agg['volume_load'] is not None else 'NA',
                  ('%.2f' % agg['capacity']) if agg['capacity'] is not None else 'NA',
                  agg['quality'], agg['n_used'], agg['n_frames']))
    else:
        print('  FINAL: no valid frame (not a truck / no point cloud)')


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser('realdata_pipeline')
    ap.add_argument('sessions', nargs='+')
    ap.add_argument('--ref', type=float, default=3.70,
                    help='site ref_distance; 0 = per-session median')
    ap.add_argument('--rim', type=float, default=2.30)
    ap.add_argument('--floor', type=float, default=0.85)
    ap.add_argument('--box-length', type=float, default=0.0)
    ap.add_argument('--box-width', type=float, default=0.0)
    ap.add_argument('--max-frames', type=int, default=6)
    ap.add_argument('--plate-end', type=str, default='auto')
    ap.add_argument('--no-cluster', action='store_true',
                    help='skip 3D connected-component clustering')
    ap.add_argument('--roi-x', type=float, nargs=2, default=None)
    ap.add_argument('--roi-y', type=float, nargs=2, default=None)
    args = ap.parse_args()
    for s in args.sessions:
        run_session(s, ref=args.ref, rim=args.rim, floor=args.floor,
                    box_length=args.box_length, max_frames=args.max_frames,
                    plate_end=args.plate_end, no_cluster=args.no_cluster,
                    roi_x=args.roi_x, roi_y=args.roi_y,
                    box_width=args.box_width)
