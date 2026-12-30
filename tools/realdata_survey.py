# -*- coding: utf-8 -*-
"""Survey real sessions: per-frame point/height statistics from frames.tar."""
import os
import sys
import tarfile
import io

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def read_pcd_from_fp(f):
    header = {}
    while True:
        line = f.readline()
        if not line:
            return None
        text = line.decode('utf-8', 'ignore').strip()
        if not text:
            continue
        if text.startswith('DATA'):
            header['DATA'] = text.split()[1]
            break
        parts = text.split()
        header[parts[0]] = parts[1:]
    fields = header['FIELDS']
    sizes = [int(v) for v in header['SIZE']]
    types = header['TYPE']
    n = int(header['POINTS'][0])
    dtype_map = {('F', 4): 'f4', ('F', 8): 'f8', ('U', 1): 'u1', ('U', 2): 'u2',
                 ('U', 4): 'u4', ('I', 1): 'i1', ('I', 2): 'i2', ('I', 4): 'i4'}
    dt = []
    for name, size, typ in zip(fields, sizes, types):
        dt.append((name, numpy.dtype(dtype_map[(typ, size)])))
    raw = f.read(n * numpy.dtype(dt).itemsize)
    arr = numpy.frombuffer(raw, dtype=dt, count=n)
    return arr


def frame_feat(arr):
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(numpy.float64)
    xyz = xyz[numpy.isfinite(xyz).all(axis=1)]
    if len(xyz) < 1000:
        return None
    ref = float(numpy.mean(xyz[:, 2]))
    h = ref - xyz[:, 2]
    sel = (h > 0.7) & (h < 3.0)
    if sel.sum() < 1000:
        return None
    z = h[sel]
    p = numpy.percentile(z, [50, 90, 98, 99.5])
    return {
        'ref': ref, 'n': int(sel.sum()),
        'h50': p[0], 'h90': p[1], 'h98': p[2], 'h995': p[3],
        'n15': int((z > 1.5).sum()), 'n20': int((z > 2.0).sum()),
        'n23': int((z > 2.3).sum()),
    }


def survey(sess_dir, seed=0):
    tar_path = None
    for name in os.listdir(sess_dir):
        if name.endswith('.tar'):
            tar_path = os.path.join(sess_dir, name)
            break
    if not tar_path:
        return []
    feats = []
    try:
        with tarfile.open(tar_path, 'r') as tf:
            members = [m for m in tf.getmembers() if m.name.endswith('.pcd')]
            if not members:
                return []
            idxs = [0, len(members) // 2, len(members) - 1]
            for i in sorted(set(idxs)):
                fp = tf.extractfile(members[i])
                if not fp:
                    continue
                arr = read_pcd_from_fp(fp)
                if arr is None:
                    continue
                ft = frame_feat(arr)
                if ft:
                    ft['frame'] = members[i].name
                    feats.append(ft)
    except Exception as exc:
        print('ERR', sess_dir, exc, file=sys.stderr)
    return feats


def main(root, out_csv, limit=0):
    dirs = sorted(os.path.join(root, d) for d in os.listdir(root)
                  if os.path.isdir(os.path.join(root, d)))
    if limit:
        dirs = dirs[:limit]
    rows = []
    for i, d in enumerate(dirs):
        feats = survey(d)
        for f in feats:
            f['session'] = os.path.basename(d)
            rows.append(f)
        if (i + 1) % 20 == 0:
            print('done', i + 1, '/', len(dirs), flush=True)
    keys = ['session', 'frame', 'ref', 'n', 'h50', 'h90', 'h98', 'h995',
            'n15', 'n20', 'n23']
    with open(out_csv, 'w', encoding='utf-8') as fp:
        fp.write(','.join(keys) + '\n')
        for r in rows:
            fp.write(','.join(str(r.get(k, '')) for k in keys) + '\n')
    print('rows', len(rows), '->', out_csv)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0)
