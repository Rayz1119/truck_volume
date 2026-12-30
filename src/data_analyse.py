import argparse
import pathlib
import logging
import os
import sys
import pandas
import numpy

from analyser import Analyser
from apputils import StopWatch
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
    df = pandas.read_excel(file, sheet_name = 'distance')
    df_h = pandas.read_excel(file_h, sheet_name = 'distance')
    dtype = numpy.dtype({'names':['angle','x', 'y'], 'formats':[float, float, float]})

    arr_angle = numpy.array(df.columns[1:], dtype=float)
    frames_v = []
    frames_h = []
    for i in range(int(df.shape[0]/2)):
        frame = numpy.zeros(len(arr_angle), dtype=dtype)
        frame['angle'] = arr_angle
        frame['x'] = numpy.array(df.loc[i * 2].values[1:], dtype=float)
        frame['y'] = numpy.array(df.loc[i * 2 + 1].values[1:], dtype=float)
        frames_v.append(frame)
    arr_angle = numpy.array(df_h.columns[1:], dtype=float)
    for i in range(int(df_h.shape[0]/2)):
        frame = numpy.zeros(len(arr_angle), dtype=dtype)
        frame['angle'] = arr_angle
        frame['x'] = numpy.array(df_h.loc[i * 2].values[1:], dtype=float)
        frame['y'] = numpy.array(df_h.loc[i * 2 + 1].values[1:], dtype=float)
        frames_h.append(frame)
    logger.debug('analyse ...')
    analyser = Analyser(logger=logger, min_height=1.0, min_length=2.0)
    sess = {
        'name': os.path.split(os.path.normpath(args.path))[1],
        'frames_h':frames_h,
        'frames_v':frames_v,
    }
    watch = StopWatch()
    watch.start()
    result = analyser.analyse(sess)
    watch.stop()
    if result:
        logger.info('sess:%s, timecost:%f, width:%f, height:%f, length:%f, volume:%f'%(
                sess['name'],
                watch.time_cost, result.box_width,
                result.box_height, result.box_length, result.volume))
    