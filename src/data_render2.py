import argparse
import logging
import math
import os
import pathlib
import sys
import tarfile

from datetime import datetime
from io import BytesIO

import numpy
import pandas
import pyecharts.charts as charts
import pyecharts.options as opts
import pyecharts.globals

from analyser2 import Analyser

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

def read_tarfile(file):
    frames = []
    fp = tarfile.open(file)
    for info in fp:
        if not info.name.endswith('npy'):
            continue
        timestamp = datetime.strptime(os.path.splitext(info.name)[0], '%Y%m%d_%H%M%S_%f').timestamp()
        file = fp.extractfile(info)
        data = numpy.load(BytesIO(file.read()))
        frames.append({'timestamp':timestamp, 'data':data})
    return frames

def read_excel(file):
    dtype = numpy.dtype({'names':['angle','x', 'y'], 'formats':[float, float, float]})
    df = pandas.read_excel(file, sheet_name = 'distance')
    frames = []
    for i in range(int(df.shape[0]/3)):
        frame = {
                'timestamp': datetime.strptime(df.loc[i*3][0], '%Y-%m-%d_%H:%M:%S.%f').timestamp(),
                'data': numpy.zeros(df.shape[1] - 2, dtype=dtype),
            }
        frame['data']['angle'] = numpy.array(df.loc[i * 3].values[2:], dtype=float)
        frame['data']['x'] = numpy.array(df.loc[i * 3 + 1].values[2:], dtype=float)
        frame['data']['y'] = numpy.array(df.loc[i * 3 + 2].values[2:], dtype=float)
        frames.append(frame)
    return frames

def read_frames(file):
    if not os.path.exists(file):
        return None
    ext = os.path.splitext(file)[1]
    if ext == '.xlsx':
        return read_excel(file)
    elif ext == '.tar':
        return read_tarfile(file)
    return None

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
def frame_grouping(frames_v, frames_h):
    frames_h_grouped = []
    idx_h_start = 0
    for f_v in frames_v:
        frame_group = []
        for idx_h in range(idx_h_start, len(frames_h)):
            if frames_h[idx_h]['timestamp'] <= f_v['timestamp']:
                frame_group.append(frames_h[idx_h])
            else:
                break
        frames_h_grouped.append(frame_group)
        idx_h_start = idx_h
        if idx_h_start >= len(frames_h):
            break
    return frames_h_grouped
if __name__ == '__main__':
    parser = argparse.ArgumentParser('data_ananlyse')
    parser.add_argument('path', type=pathlib.Path)
    parser.add_argument('--filter', action='store_true')
    parser.add_argument('--filter-outlier', dest='filter_outlier', action='store_true')
    parser.add_argument('--name', type=str, default='chart')
    args = parser.parse_args()
    logger = get_logger()
    logger.debug('start ...')
    if not os.path.exists(args.path):
        sys.exit(0)
    file = os.path.join(args.path, 'v.tar')
    if not os.path.exists(file):
        logger.error('file not exist')
        sys.exit(0)
    file_h = os.path.join(args.path, 'h.tar')
    if not os.path.exists(file_h):
        logger.error('file not exist')
        sys.exit(0)
    logger.debug('read data ...')
    frames_h = read_frames(file_h)
    frames_v = read_frames(file)
    logger.debug('render chart ...')
    sess_name = os.path.basename(os.path.normpath(args.path))
    arr_data = []
    if args.filter:
        frames_h_grouped = frame_grouping(frames_h=frames_h, frames_v=frames_v)
        analyser = Analyser(logger=logger, min_height=1, min_length=2)
        data_list = analyser._prepare(frames_h=frames_h_grouped, frames_v=frames_v, min_width=2)
        if args.filter_outlier:
            analyser._filter_outlier(data_list)
        for  d in data_list:
            f_h = d['h']
            f_h = f_h[~numpy.isnan(f_h['x'])]
            for f in f_h:
                arr_data.append([f['x'], d['v_range'][1], f['y']])
    else:
        for i in range(len(frames_h) - 1, -1, -1):
            f_h = frames_h[i]['data']
            f_h = f_h[~numpy.isnan(f_h['x'])]
            for f in f_h:
                arr_data.append([f['x'], i, f['y']])
    chart = create_3d_scatter_chart(arr_data, title=sess_name, symbol_size=2)
    chart.render(os.path.join(args.path, '%s.html'%args.name))
    logger.debug('finish ...')