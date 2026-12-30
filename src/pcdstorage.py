import os
from datetime import datetime
from io import BytesIO
import numpy

import pypcd4
import storage
class PCDStorage():
    def __init__(self, logger=None, path='') -> None:
        self._filename = datetime.now().strftime('%Y%m%d_%H%M%S')
        self._logger = logger
        self._path = path
        self._frame_cache = []
        self._count = 0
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
        if not self._count:
            return False
        for frame in self._frame_cache:
            if type(frame) == dict:
                timestamp = frame['timestamp']
                data = frame['data']
            else:
                timestamp = frame.timestamp
                data = frame.get_data()
            fields = ['x', 'y', 'z']
            types = [numpy.float32, numpy.float32, numpy.float32]
            points = numpy.column_stack((data['x'], data['y'], data['z']))
            if 'intensity' in data.dtype.names:
                fields.append('intensity')
                types.append(numpy.uint16)
                points = numpy.column_stack((points, data['intensity']))
            pcd = pypcd4.PointCloud.from_points(points=points, fields=fields, types=types)
            pcd.metadata.width = frame.width
            pcd.metadata.height = frame.height
            filename = datetime.fromtimestamp(timestamp).strftime('%Y%m%d_%H%M%S_%f')
            pcd.save(os.path.join(self._path, '%s.pcd'%filename))
        self._frame_cache = []
        self._count = 0
        return True    
    def __del__(self):
        self.save()

class PCDTarStorage():
    def __init__(self, logger=None, filename=''):
        self._count = 0
        self._filename = datetime.now().strftime('%Y%m%d_%H%M%S')
        if filename:
            self._filename = filename
        self._frame_cache = []
        path, name = os.path.split(self._filename)
        self._storage = storage.TarFileStorage(name=name, path=path, logger=logger)
    def _prepare_data(self):
        for idx, frame in enumerate(self._frame_cache):
            if type(frame) == dict:
                timestamp = frame['timestamp']
                data = frame['data']
            else:
                timestamp = frame.timestamp
                data = frame.get_data()
            
            time_str = datetime.fromtimestamp(timestamp).strftime('%Y%m%d_%H%M%S_%f')
            buffer = BytesIO()
            
            fields = ['x', 'y', 'z']
            types = [numpy.float32, numpy.float32, numpy.float32]
            points = numpy.column_stack((data['x'], data['y'], data['z']))
            if 'intensity' in data.dtype.names:
                fields.append('intensity')
                types.append(numpy.uint16)
                points = numpy.column_stack((points, data['intensity']))
            pcd = pypcd4.PointCloud.from_points(points=points, fields=fields, types=types)
            pcd.metadata.width = frame.width
            pcd.metadata.height = frame.height

            pcd.save(buffer)
            buffer.seek(0)
            self._storage.add_file('%s.pcd'%time_str, buffer)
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