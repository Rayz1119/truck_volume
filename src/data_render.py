import argparse
import logging
import math
import os
import pathlib
import sys

import numpy
import pandas
import pyecharts.charts as charts
import pyecharts.options as opts
import pyecharts.globals

def create_3d_scatter_chart(data, title='', symbol_size=5, x_range=None, y_range=None, z_range=None):
    chart = charts.Scatter3D(
        init_opts = opts.InitOpts(page_title=title)
    )
    chart.add(
        series_name=title,
        data=data,
        xaxis3d_opts=opts.Axis3DOpts(
            name='x',
            type_="value",
            # textstyle_opts=opts.TextStyleOpts(color="#fff"),
            min_ = x_range[0] if x_range else None,
            max_ = x_range[1] if x_range else None,
        ),
        yaxis3d_opts=opts.Axis3DOpts(
            name='y',
            type_="value",
            # textstyle_opts=opts.TextStyleOpts(color="#fff"),
            min_ = y_range[0] if y_range else None,
            max_ = y_range[1] if y_range else None,
        ),
        zaxis3d_opts=opts.Axis3DOpts(
            name='z',
            type_="value",
            # textstyle_opts=opts.TextStyleOpts(color="#fff"),
            min_ = z_range[0] if z_range else None,
            max_ = z_range[1] if z_range else None,
        ),
        grid3d_opts=opts.Grid3DOpts(width=100, height=100, depth=100),
    )
    chart.options.get('series')[0]['symbolSize'] = symbol_size
    return chart

def read_frames(file):
    dtype = numpy.dtype({'names':['angle','x', 'y'], 'formats':[float, float, float]})
    df = pandas.read_excel(file, sheet_name = 'distance')
    arr_angle = numpy.array(df.columns[1:], dtype=float)
    frames = []
    for i in range(int(df.shape[0]/2)):
        frame = numpy.zeros(len(arr_angle), dtype=dtype)
        frame['angle'] = arr_angle
        frame['x'] = numpy.array(df.loc[i * 2].values[1:], dtype=float)
        frame['y'] = numpy.array(df.loc[i * 2 + 1].values[1:], dtype=float)
        frames.append(frame)
    return frames

def rend_chart(sess_path):
    if not os.path.exists(sess_path):
        return False
    file = os.path.join(sess_path, 'v.xlsx')
    if not os.path.exists(file):
        logger.error('file not exist')
        sys.exit(0)
    file_h = os.path.join(sess_path, 'h.xlsx')
    if not os.path.exists(file_h):
        logger.error('file not exist')
        sys.exit(0)

def get_logger(format='%(asctime)s: %(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG):
    formatter = logging.Formatter(format)
    formatter.default_msec_format = '%s,%07.3f'
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(formatter)
    logger = logging.getLogger('main')
    logger.addHandler(handler)
    logger.setLevel(level)
    return logger

if __name__ == '__main__':
    parser = argparse.ArgumentParser('data_ananlyse')
    parser.add_argument('path', type=pathlib.Path)
    args = parser.parse_args()
    logger = get_logger()
    logger.debug('start ...')
    if not os.path.exists(args.path):
        sys.exit(0)
    file = os.path.join(args.path, 'v.xlsx')
    if not os.path.exists(file):
        logger.error('file not exist')
        sys.exit(0)
    file_h = os.path.join(args.path, 'h.xlsx')
    if not os.path.exists(file_h):
        logger.error('file not exist')
        sys.exit(0)
    logger.debug('read data ...')
    frames_h = read_frames(file_h)
    frames_v = read_frames(file)
    logger.debug('render chart ...')
    sess_name = os.path.basename(os.path.normpath(args.path))
    arr_data = []
    for i in range(len(frames_v) - 1, -1, -1):
        f_h = frames_h[i]
        f_h = f_h[~numpy.isnan(f_h['x'])]
        for f in f_h:
            arr_data.append([f['x'], i, f['y']])
    chart = create_3d_scatter_chart(arr_data, title=sess_name, symbol_size=2)
    chart.render(os.path.join(args.path, 'chart.html'))
    logger.debug('finish ...')