import logging
import os
import queue
import sys
import threading
import traceback
import math
import time
from datetime import datetime
from PIL import Image
from io import BytesIO

import cv2
import numpy
import pubsub
from openpyxl import Workbook
import openpyxl.chart
from openpyxl.chart import ScatterChart, Reference, Series

import appevents
import storage
from apputils import StopWatch
class FrameStorage():
    def __init__(self, logger=None, ref_distance=None, filename='', 
            angle_range=(-45,45), render_chart=False, y_axis_range=None, x_axis_range=None) -> None:
        self._wb = Workbook()
        self._count = 0
        self._filename = datetime.now().strftime('%Y%m%d_%H%M%S')
        self._angle_range = angle_range
        if filename:
            self._filename = filename
        self._ref_distance = ref_distance
        self._ws_raw = self._wb.active
        self._ws_distance = self._wb.create_sheet(title='distance')
        self._ws_chart = self._wb.create_sheet(title='chart') if render_chart else None
        self._y_axis_range = y_axis_range
        self._x_axis_range = x_axis_range
        self._frame_cache = []
    def _prepare_data(self):
        self._ws_raw.append(['ref_distance', self._ref_distance])
        for idx, frame in enumerate(self._frame_cache):
            if type(frame) == dict:
                timestamp = frame['timestamp']
                data = frame['data']
            else:
                timestamp = frame.timestamp
                data = frame.cal_distance(angle_range=self._angle_range)

            time_str = datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d_%H:%M:%S.%f')
            arr_angle = data['angle']
            if not idx:
                self._ws_raw.append(['ref_distance', self._ref_distance])
                self._ws_raw.append(['radians'] + arr_angle.tolist())
                self._ws_distance.append(['time', 'radians'] + arr_angle.tolist())
                arr = arr_angle * 180 / 3.141593
                self._ws_raw.append(['degrees'] + arr.tolist())
            arr_x = data['x']
            if self._ref_distance is not None:
                if self._ref_distance:
                    data['y'] = self._ref_distance - data['y']
                else:
                    data['y'] = -data['y']
            arr_y = data['y']
            #self._ws_raw.append([str(datetime.fromtimestamp(frame.timestamp).strftime('%Y-%m-%d_%H:%M:%S.%f'))] + arr_disance.tolist())
            self._ws_distance.append([time_str,'angle'] + arr_angle.tolist())
            self._ws_distance.append(['','x'] + arr_x.tolist())
            self._ws_distance.append(['','y'] + arr_y.tolist())
            if self._ws_chart:
                chart = ScatterChart(scatterStyle='marker')
                chart.title = str(idx + 1)
                chart.x_axis.title = 'x'
                chart.y_axis.title = 'y'
                if self._y_axis_range:
                    chart.y_axis.scaling.max = self._y_axis_range[1]
                    chart.y_axis.scaling.min = self._y_axis_range[0]
                row = 1 + idx * 3 + 1
                xvalues = Reference(self._ws_distance, min_row=row + 1, max_row=row + 1, min_col=3, max_col=len(arr_x) + 2)
                values = Reference(self._ws_distance, min_row=row + 2, max_row=row + 2, min_col=3, max_col=len(arr_y) + 2)
                series = Series(values, xvalues)
                series.graphicalProperties.line.noFill=True
                series.marker=openpyxl.chart.marker.Marker(symbol='dot', size=2)
                chart.series.append(series)
                row = 1 + idx * 16
                col = 1
                coordinate = self._ws_chart.cell(row, col).coordinate
                self._ws_chart.add_chart(chart, coordinate)
        return True

    def feed(self, frame):
        if not self._wb:
            return None
        self._frame_cache.append(frame)
        self._count += 1
        return frame
    def feed_frames(self, frames):
        res_list = []
        for frame in frames:
            res = self.feed(frame)
            if res is None:
                return False
            res_list.append(res)
        return res_list
    def save(self):
        if not self._wb:
            return False
        self._prepare_data()
        if self._count and self._wb:
            self._wb.save('%s.xlsx'%self._filename)
            self._wb = None
    def __del__(self):
        self.save()
class FrameTarStorage():
    def __init__(self, logger=None, ref_distance=None, filename='', 
            angle_range=(-45,45)):
        self._count = 0
        self._filename = datetime.now().strftime('%Y%m%d_%H%M%S')
        self._angle_range = angle_range
        if filename:
            self._filename = filename
        self._ref_distance = ref_distance
        self._frame_cache = []
        path, name = os.path.split(self._filename)
        self._storage = storage.TarFileStorage(name=name, path=path, logger=logger)
        return None
    def _prepare_data(self):
        for idx, frame in enumerate(self._frame_cache):
            if type(frame) == dict:
                timestamp = frame['timestamp']
                data = frame['data']
            else:
                timestamp = frame.timestamp
                data = frame.cal_distance(angle_range=self._angle_range)
            
            time_str = datetime.fromtimestamp(timestamp).strftime('%Y%m%d_%H%M%S_%f')
            buffer = BytesIO()
            if self._ref_distance is not None:
                if self._ref_distance:
                    data['y'] = self._ref_distance - data['y']
                else:
                    data['y'] = -data['y']
            numpy.save(buffer, data, allow_pickle=False, fix_imports=False)
            buffer.seek(0)
            self._storage.add_file('%s.npy'%time_str, buffer)
        return True

    def feed(self, frame):
        self._frame_cache.append(frame)
        self._count += 1
        return frame
    def feed_frames(self, frames):
        res_list = []
        for frame in frames:
            res = self.feed(frame)
            if res is None:
                return False
            res_list.append(res)
        return res_list
    def save(self):
        if not self._storage:
            return False
        self._prepare_data()
        if self._count and self._storage:
            self._storage.close()
            self._storage = None
    def __del__(self):
        self.save()
    
class TinyFrameTarStorage(FrameTarStorage):
    def _prepare_data(self):
        for idx, frame in enumerate(self._frame_cache):
            if type(frame) == dict:
                timestamp = frame['timestamp']
                data = frame['data']
            else:
                timestamp = frame.timestamp
                data = frame.cal_distance(angle_range=self._angle_range)
            
            time_str = datetime.fromtimestamp(timestamp).strftime('%Y%m%d_%H%M%S_%f')
            buffer = BytesIO()
            if self._ref_distance is not None:
                if self._ref_distance:
                    data['y'] = self._ref_distance - data['y']
                else:
                    data['y'] = -data['y']
            dtype = numpy.dtype({'names':['angle', 'distance', 'x', 'y'], 'formats':[numpy.int32, numpy.int32, numpy.int32, numpy.int32]})
            arr = numpy.empty(len(data), dtype=dtype)
            arr['angle'] = data['angle'] * 1000000
            arr['distance'] = data['distance'] * 1000
            arr['x'] = data['x'] * 1000
            arr['y'] = data['y'] * 1000

            numpy.save(buffer, arr, allow_pickle=False, fix_imports=False)
            buffer.seek(0)
            self._storage.add_file('%s.npy'%time_str, buffer)
        return True