import argparse
import logging
import numpy
import pandas
import pathlib
import os
import sys
from datetime import datetime

from data_collector import FrameTarStorage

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

def read_frames(file):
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
    frames_v = read_frames(file)
    frames_h = read_frames(file_h)
    logger.debug('storage data ...')
    storage_h = FrameTarStorage(logger=logger, filename=os.path.join(args.path, 'h'))
    storage_h.feed_frames(frames_h)
    storage_v = FrameTarStorage(logger=logger, filename=os.path.join(args.path, 'v'))
    storage_v.feed_frames(frames_v)

    storage_v.save()
    storage_h.save()
    logger.debug('finish')

        