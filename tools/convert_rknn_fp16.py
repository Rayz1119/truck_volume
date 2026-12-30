# -*- coding: utf-8 -*-
r"""Build an FP16 (non-quantized) RKNN model to check whether INT8 caused the accuracy drop.

Run on the board:
  PYTHONPATH=/opt/rknn_toolkit python3 /root/lidar_app/tools/convert_rknn_fp16.py \
    --onnx /root/lidar_app/models/state4_v3.onnx \
    --out /root/lidar_app/models/state4_v3_fp16.rknn
"""
import argparse
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--onnx', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    from rknn.api import RKNN

    rknn = RKNN(verbose=True)
    try:
        if rknn.config(mean_values=[[0, 0, 0]],
                       std_values=[[255, 255, 255]],
                       target_platform='rk3588',
                       float_dtype='float16',
                       disable_rules=[
                           'fuse_exmatmul_add_mul_exsoftmax13_exmatmul_to_sdpa'
                       ]) != 0:
            raise RuntimeError('rknn.config failed')
        if rknn.load_onnx(model=args.onnx) != 0:
            raise RuntimeError('rknn.load_onnx failed')
        if rknn.build(do_quantization=False) != 0:
            raise RuntimeError('rknn.build failed')
        if rknn.export_rknn(args.out) != 0:
            raise RuntimeError('rknn.export_rknn failed')
        print('OK ->', args.out, os.path.getsize(args.out))
    finally:
        try:
            rknn.release()
        except Exception:
            pass


if __name__ == '__main__':
    main()
