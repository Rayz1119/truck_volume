# -*- coding: utf-8 -*-
r"""Convert state4_v3.onnx to RKNN on the board (aarch64 Ubuntu 24.04).

Run in a SEPARATE Python environment (do not install into /opt/lidar_app/pylibs):

  PYTHONPATH=/opt/rknn_toolkit python3 tools/convert_rknn.py \
    --onnx models/state4_v3.onnx \
    --calib-dir models/calib_state4 \
    --out models/state4_v3.rknn

The ONNX input is float32 [0,1], so mean_values=0 and std_values=255 make
RKNN normalise raw 0..255 RGB input.  Calibration images are already
preprocessed to 384x384 (center-cropped, RGB).
"""
import argparse
import glob
import os
import tempfile


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--onnx', required=True)
    ap.add_argument('--calib-dir', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--target', default='rk3588')
    args = ap.parse_args()

    from rknn.api import RKNN

    calibs = sorted(glob.glob(os.path.join(args.calib_dir, '*.jpg')))
    if not calibs:
        raise SystemExit('no calibration JPGs in %s' % args.calib_dir)
    fd, list_path = tempfile.mkstemp(prefix='calib_', suffix='.txt')
    os.close(fd)
    with open(list_path, 'w') as fp:
        for p in calibs:
            fp.write(os.path.abspath(p) + '\n')

    rknn = RKNN(verbose=True)
    try:
        if rknn.config(mean_values=[[0, 0, 0]],
                       std_values=[[255, 255, 255]],
                       target_platform=args.target,
                       disable_rules=[
                           'fuse_exmatmul_add_mul_exsoftmax13_exmatmul_to_sdpa'
                       ]) != 0:
            raise RuntimeError('rknn.config failed')
        if rknn.load_onnx(model=args.onnx) != 0:
            raise RuntimeError('rknn.load_onnx failed')
        if rknn.build(do_quantization=True, dataset=list_path) != 0:
            raise RuntimeError('rknn.build failed')
        if rknn.export_rknn(args.out) != 0:
            raise RuntimeError('rknn.export_rknn failed')
        print('OK ->', args.out, os.path.getsize(args.out))
    finally:
        try:
            rknn.release()
        except Exception:
            pass
        try:
            os.remove(list_path)
        except OSError:
            pass


if __name__ == '__main__':
    main()
