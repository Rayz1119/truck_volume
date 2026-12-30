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

import numpy

import appevents
import pcd_process
import storage
from apputils import StopWatch
from camctrl import CamCtrlThread
from pcdstorage import PCDStorage, PCDTarStorage
from rtsp_cam import HIKRtspProcess

class StaticCollector():
    def __init__(self, logger=None, data_path='', th=1.0, ref_distance=0, 
            min_length=1.0, th_enter=-1, th_leave=1):
        self._count = 0
        self.data_cache = []
        self._data_path = data_path
        self.ref_distance = ref_distance
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._flag_start = False
        self._flag_finish = False
    def _cal_ref_distance(self, frame):
        arr_distance = frame.get_data()
        if arr_distance is None:
            return None
        arr = arr_distance['z']
        arr = arr[~numpy.isnan(arr)]
        if len(arr) <= 0:
            self._logger.error('data empty')
            return None
        return numpy.average(arr)
    def _update_ref_distance(self, frame):
        ref = self._cal_ref_distance(frame)
        if ref:
            self.ref_distance = ref
            self._logger.debug('ref_distance:%f', self.ref_distance)
        return True
    def feed(self, frame):
        if self._flag_finish:
            return False
        if not self.ref_distance:
            self._update_ref_distance(frame)
            return False
        if not self._count:
            self._flag_start = True
            self._storage = PCDTarStorage(logger=self._logger, 
                    filename=os.path.join(self._data_path, 'frames'))
        res = self._storage.feed(frame)
        if res is not None:
            self.data_cache.append(res)
        self._count += 1
        if self._count >= 5:
            self._flag_finish = True
        return True
    def is_start(self):
        return self._flag_start
    def is_finish(self):
        return self._flag_finish
    def get_frames(self):
        return self.data_cache
    def save(self):
        if not self._count:
            return True
        if not os.path.exists(self._data_path):
            os.makedirs(self._data_path, exist_ok=True)
        return self._storage.save()
class DataColletor():
    def __init__(self, logger=None, data_path='', angle_range_h=(-45,45), 
            angle_range_v=(-45,45), th=1.0, ref_distance=0, min_length=1.0, 
            th_enter=-1, th_leave=1) -> None:
        self._count = 0
        self._data_path = data_path
        self.ref_distance = ref_distance
        self._ref_range = (math.radians(-5), math.radians(5))
        self._angle_range_h = angle_range_h
        self._angle_range_v = angle_range_v
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._storage = None
        self.data_cache = []
        self._flag_start = False
        self._flag_finish = False
        self._invalid_cnt = 0
        self._height_th = th
        self._th_enter = th_enter
        self._th_leave = th_leave
        self._min_length = min_length
        self._last_pos = []
        self._lasttime_data_invalid = 0

    def _cal_ref_distance(self, frame):
        arr_distance = frame.get_data()
        if arr_distance is None:
            return None
        arr = arr_distance['z']
        arr = arr[~numpy.isnan(arr)]
        if len(arr) <= 0:
            self._logger.error('data empty')
            return None
        return numpy.average(arr)
    def _update_ref_distance(self, frame):
        ref = self._cal_ref_distance(frame)
        if ref:
            self.ref_distance = ref
            self._logger.debug('ref_distance:%f', self.ref_distance)
        return True
    def _find_continue_segments(self, arr):
        arr_segments = []
        if len(arr) <= 0:
            return arr_segments
        idx_start = arr[0]
        for i in range(1, len(arr)):
            if arr[i] == arr[i - 1] + 1:
                if i == len(arr) - 1:
                    arr_segments.append([idx_start, arr[i]])
                continue
            arr_segments.append([idx_start, arr[i - 1]])
            idx_start = arr[i]
        return arr_segments
    
    
    def _get_valid_area(self, arr_xyz):
        arr_z = self.ref_distance - arr_xyz[:, 2]
        arr_xyz = arr_xyz[(~numpy.isnan(arr_z)) & (arr_z >= 0.8) & (arr_z < 3)]
        pcd = pcd_process.create_pcd_from_xyz(arr_xyz)
        cluster_list = pcd_process.cluster(pcd, eps=0.1, min_points=10, min_points_component=1000)
        points_num = 0
        area_size = 0
        area_valid = None
        if not cluster_list:
            self._logger.error('no cluster found')
            return area_valid
        for cluster in cluster_list:
            box = cluster.get_oriented_bounding_box()
            #min width
            #min length
            if box.extent[0] < 4:
                continue
            if box.extent[1] < 2:
                continue
            arr_points = box.get_box_points().numpy()
            x_min = arr_points[:, 0].min()
            x_max = arr_points[:, 0].max()
            y_min = arr_points[:, 1].min()
            y_max = arr_points[:, 1].max()
            area = (x_min, x_max, y_min, y_max)
            size = (x_max - x_min) * (y_max - y_min)
            if cluster.point.positions.shape[0] > points_num:
                area_valid = area
                area_size = size
                points_num = cluster.point.positions.shape[0]
                continue
            if size > area_size:
                area_valid = area
                area_size = size
                points_num = cluster.point.positions.shape[0]
        return area_valid
        

    def feed(self, frame):
        if self._flag_finish:
            return False
        if not self.ref_distance:
            self._update_ref_distance(frame)
            return False
        
        arr_xyz = frame.get_xyz()
        
        area = self._get_valid_area(arr_xyz)
        if not area:
            if self._flag_start:
                self._logger.error('seg_valid not found')
                self._invalid_cnt += 1
                if self._invalid_cnt == 1:
                    self._lasttime_data_invalid = time.time()
                else:
                    if time.time() - self._lasttime_data_invalid >= 30:
                        self._logger.error('no seg_valid found for 30 seconds')
                        self._flag_finish = True
            return False
        self._invalid_cnt = 0
        x_min, x_max = area[:2]
        # self._logger.debug('{:s}-{:d}, x_range[{:f}, {:f}]'.format(
        #         frame.frame_id, frame.seq, x_min, x_max))
        if not self._flag_start:
            if x_min > self._th_enter:
                return False
        else:
            #
            if not (x_max <= self._last_pos[1] - 0.02 or x_min <= self._last_pos[0] - 0.02):
                return False
            if x_max < self._th_leave:
                if self._flag_start and not self._flag_finish:
                    self._flag_finish = True
                    #save last frame in case some h_frame is valid
                else:
                    return False
        self._last_pos = (x_min, x_max)
        self._logger.debug('{:s}-{:d}, x_range[{:f}, {:f}]'.format(
                frame.frame_id, frame.seq, x_min, x_max))
        if not self._count:
            self._flag_start = True
            self._invalid_cnt = 0
            self._count = 0
            self._storage = PCDTarStorage(logger=self._logger, 
                    filename=os.path.join(self._data_path, 'frames'))
        
        res = self._storage.feed(frame)
        if res is not None:
            self.data_cache.append(res)
        self._count += 1
        if x_min < 0 and x_max > 0 and (-x_min > x_max):
            self._flag_finish = True
        return True
    def is_start(self):
        return self._flag_start
    def is_finish(self):
        return self._flag_finish
    def get_frames(self):
        return self.data_cache
    def save(self):
        if not self._count:
            return True
        if not os.path.exists(self._data_path):
            os.makedirs(self._data_path, exist_ok=True)
        return self._storage.save()




class DataCollectThread(threading.Thread):
    def __init__(self, q_in, q_out, logger=None, data_path='') -> None:
        super().__init__()
        self._queue = q_in
        self._q_out = q_out
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._sess = None
        self._sess_lasttime = time.time()
        self._sess_queue = queue.Queue()
        self._collector = None
        self._data_path = data_path
        self._frames_h = []
        self._frames_v = []
        self._frame_cache = []
        self._image_cache = []
        self._flag_save_start = False
        self._flag_save_finish = False
        self._config_obj = storage.Config(os.path.join(data_path, 'config'))
        self._th = self._config_obj.get('detect', 'threshold')
        self._detect_timeout = self._config_obj.get('detect', 'timeout')
        self._angle_range_h = self._config_obj.get('detect', 'angle_range_h')
        self._angle_range_v = self._config_obj.get('detect', 'angle_range_v')
        self._init_angle_h = self._config_obj.get('init', 'angle_h')
        self._init_angle_v = self._config_obj.get('init', 'angle_v')
        self._rotate_x = self._config_obj.get('init', 'rotate_x')
        self._rotate_y = self._config_obj.get('init', 'rotate_y')
        self._rotate_z = self._config_obj.get('init', 'rotate_z')

        self._ref_distance = self._config_obj.get('init', 'ref_distance')
        self._min_length = self._config_obj.get('init', 'min_length')
        self._th_enter = self._config_obj.get('init', 'th_enter')
        self._th_leave = self._config_obj.get('init', 'th_leave')
        self._reverse_in = self._config_obj.get('init', 'reverse_in')
        self._auto_detect = self._config_obj.get('init', 'auto_detect')
        self._static_mode = self._config_obj.get('detect', 'static_mode')

        self._cam_thread = None
        self._cam_process = None
        self._lasttime_snap = 0
        self._snap_intv = 1
    def _cam_init(self):
        enable = self._config_obj.get('camera', 'enable')
        if not enable:
            return False
        username = self._config_obj.get('camera', 'username')
        password = self._config_obj.get('camera', 'password')
        address = self._config_obj.get('camera', 'address')
        port = self._config_obj.get('camera', 'port')
        
        # self._cam_thread = CamCtrlThread(addr=address, port=port, 
        #         username=username, password=password)
        # self._cam_thread = HWTCamCtrlThread(addr=address, username=username, 
        #         password=password, logger=self._logger)
        # self._cam_thread.start()
        self._cam_process = HIKRtspProcess(username=username, password=password,
                address=address, port=port)
        self._cam_process.start()
    def _cam_snap_start(self):
        self._logger.debug('snap start ...')
        if self._cam_thread:
            self._cam_thread.clear_cache()
            self._cam_thread.snap_periodic(1)
        if self._cam_process:
            self._cam_process.snap_start(fps=1)
    def _cam_snap_stop(self):
        self._logger.debug('snap stop ...')
        if self._cam_thread:
            self._cam_thread.snap_stop()
        if self._cam_process:
            self._cam_process.snap_stop()
    def _cam_deinit(self):
        if self._cam_thread:
            self._cam_thread.stop()
            self._cam_thread = None
            return True
        if self._cam_process:
            self._cam_process.stop()
            self._cam_process = None
    def _handle_start_msg(self, params):
        self._sess_queue.put(params)
        return True
    def _sess_timeout_handle(self):
        sess = {
                'name':self._sess['name'],
                'plate':self._sess['plate'],
                'dir_num':self._sess['dir_num'],
                'direction':self._sess['direction'],
                'data_path':self._sess['data_path'],
                'collector':self._collector,
                'images':self._image_cache,
                'box_length':self._sess['box_length'],
            }
        self._logger.info('[%s]collect finish'%(self._sess['name']))
        appevents.publish_event(appevents.APP_EV_COLLECT_FINISH, data={'name':self._sess['name']})
        # self._collector.save()
        # if self._flag_save_start:
        #     if self._cam and self._cam.is_open():
        #         self._cam.stop_capture()
        sess['images'] = self._prepare_image()
        if not self._q_out.full():
            self._q_out.put(sess)
        self._sess = None
        self._frame_cache = []
        self._image_cache = []
        self._frames_h = self._frames_v = []
        self._flag_save_start = self._flag_save_finish = False
        if self._sess_queue.empty():
            appevents.publish_event(appevents.APP_EV_COLLECT_IDLE)
    def _sess_check(self):
        if self._sess:
            if not self._auto_detect and time.time() - self._sess_lasttime > self._detect_timeout:
                self._logger.error('[%s] timeout'%self._sess['name'])
                self._sess_timeout_handle()
            return True
        if self._sess_queue.empty():
            return True
        sess = self._sess_queue.get()
        self._sess = sess
        self._sess_lasttime = time.time()
        self._logger.info('[%s]collect start, direction:%s'%(self._sess['name'], self._sess['direction']))
        appevents.publish_event(appevents.APP_EV_COLLECT_START, data={'name':self._sess['name']})
        self._frames_h = self._frames_v = []
        self._image_cache = []
        sess_path = os.path.join(sess['data_path'], self._sess['name'])
        # if not os.path.exists(sess_path):
        #     os.makedirs(sess_path, exist_ok=True)
        if self._static_mode:
            self._collector = StaticCollector(data_path=sess_path, 
                    ref_distance=self._ref_distance, min_length=self._min_length, 
                    th_enter=self._th_enter, th_leave=self._th_leave)
        else:
            self._collector = DataColletor(data_path=sess_path,
                    angle_range_h=self._angle_range_h, 
                    angle_range_v=self._angle_range_v, th=self._th, 
                    ref_distance=self._ref_distance, min_length=self._min_length,
                    th_enter=self._th_enter, th_leave=self._th_leave)
        self._flag_save_start = self._flag_save_finish = False
        return True

    def _handle_frame_msg(self, params):
        if not self._sess:
            return False
        frame = params.get('frame')
        if not frame:
            return False
        # self._logger.debug('v:%s, h:%d', frame_v.frame_id, len(frame_h))
        if self._sess['direction'] == 'in':
            if self._reverse_in:
                frame.reverse()
        else:
            if not self._reverse_in:
                frame.reverse()
        
        watch = StopWatch()
        # if self._init_angle_h:
        #     watch.start()
        #     frame.correct_angle(self._init_angle_h)
        #     watch.stop()
        #     # self._logger.debug('correct angle_h, timecost:%f'%watch.time_cost)
        # if self._init_angle_v:
        #     watch.start()
        #     frame.correct_angle(self._init_angle_v)
        #     watch.stop()
        #     # self._logger.debug('correct angle_v, timecost:%f'%watch.time_cost)
        # self._logger.debug('recv frame, {}'.format(type(frame)))
        watch.start()
        flag_save = self._collector.feed(frame=frame)
        watch.stop()
        #self._logger.debug('handle %s-%d, timecost:%f'%(frame_v.frame_id, frame_v.seq, watch.time_cost))
        if flag_save:
            self._sess_lasttime = time.time()
            #self._frames_h.append(frame_h)
            #self._frames_v.append(frame_v)
        if flag_save:
            if not self._flag_save_start and self._collector.is_start():
                self._flag_save_start = True
                self._logger.debug('task snap ...')
                self._cam_snap_start()
                appevents.publish_event(appevents.APP_EV_TRUCK_ENTER, data={'sess':self._sess})
        else:
            if self._flag_save_start and self._collector.is_finish():
                self._flag_save_finish = True
                appevents.publish_event(appevents.APP_EV_TRUCK_LEAVE, data={'sess':self._sess})
                
        # appevents.publish_event(appevents.APP_EV_PC, {
        #         'session':self._sess['name'], 'frames_v':[frame_v], 
        #         'frames_h':frame_h,
        #         'save_start':self._flag_save_start,
        #         'save_finish':self._flag_save_finish,
        #         })
        
        # if self._flag_save_start and flag_save:
        #     if self._cam_thread:
        #         if time.time() - self._lasttime_snap >= self._snap_intv:
        #             self._logger.debug('task snap ...')
        #             self._cam_thread.snap_oneshot()
        #             self._lasttime_snap = time.time()

        if self._flag_save_finish:
            
            sess = {
                    'name':self._sess['name'],
                    'plate':self._sess['plate'],
                    'dir_num':self._sess['dir_num'],
                    'direction':self._sess['direction'],
                    'data_path':self._sess['data_path'],
                    'collector':self._collector,
                    'ref_distance':self._collector.ref_distance,
                    'box_length':self._sess['box_length'],
                    'static_mode':self._static_mode,
                }
            self._logger.info('[%s]collect finish'%(self._sess['name']))
            appevents.publish_event(appevents.APP_EV_COLLECT_FINISH, data={'name':self._sess['name']})
            self._cam_snap_stop()
            sess['images'] = self._prepare_image()
            if not self._q_out.full():
                self._q_out.put(sess)
            self._sess = None
            self._frame_cache = []
            self._image_cache = []
            self._frames_h = self._frames_v = []
            self._flag_save_start = self._flag_save_finish = False
            if self._sess_queue.empty():
                appevents.publish_event(appevents.APP_EV_COLLECT_IDLE)

    # def _image_valid(self, image_frame):
    #     for frame in self._frames_v:
    #         if abs(frame.timestamp - image_frame.timestamp) <= 0.3:
    #             return True
    #     return False
    # def _prepare_image(self):
    #     image_list = []
    #     for frame in self._image_cache:
    #         h, w = frame.content.shape[0], frame.content.shape[1]
    #         if w > 640:
    #             factor = 640 / w
    #             h = int(h * factor)
    #             w = int(w * factor)
    #             img = cv2.resize(frame.content, (w, h))
    #         else:
    #             img = frame.content
    #         img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    #         img = Image.fromarray(img, mode='RGB')
    #         buf = BytesIO()
    #         img.save(buf, format='jpeg')
    #         img = {
    #             'name':'%s.jpg'%datetime.fromtimestamp(frame.timestamp).strftime('%Y%m%d%H%M%S_%f'),
    #             'content':buf,
    #         }
    #         image_list.append(img)
    #     return image_list
    def _prepare_image(self):
        image_list = []
        if self._cam_thread:
            while True:
                frame = self._cam_thread.get_frame()
                if not frame:
                    break
                if not frame.is_jpeg():
                    self._logger.error('image format is not jpeg, ignore')
                    continue
                img = {
                    'name':'%s.jpg'%datetime.fromtimestamp(frame.timestamp).strftime('%Y%m%d%H%M%S_%f'),
                    'content':frame.content,
                }
                image_list.append(img)
        elif self._cam_process:
            while True:
                frame = self._cam_process.recv_frame(timeout=0.1)
                if not frame:
                    break
                img = {
                    'name':'%s.jpg'%datetime.fromtimestamp(frame.timestamp).strftime('%Y%m%d%H%M%S_%f'),
                    'content':frame.content,
                }
                image_list.append(img)
        return image_list
    # def _filter_image(self):
    #     image_list = []
    #     while self._cam and self._cam.frame_ready():
    #         frame = self._cam.get_frame()
    #         if not self._image_valid(frame):
    #             continue
    #         h, w = frame.content.shape[0], frame.content.shape[1]
    #         if w > 640:
    #             factor = 640 / w
    #             h = int(h * factor)
    #             w = int(w * factor)
    #             img = cv2.resize(frame.content, (w, h))
    #         else:
    #             img = frame.content
    #         img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    #         img = Image.fromarray(img, mode='RGB')
    #         buf = BytesIO()
    #         img.save(buf, format='jpeg')
    #         img = {
    #             'name':'%s.jpg'%datetime.fromtimestamp(frame.timestamp).strftime('%Y%m%d%H%M%S_%f'),
    #             'content':buf,
    #         }
    #         image_list.append(img)

    #     return image_list
    # def _save_image(self):
    #     image_path = os.path.join(self._data_path, self._sess['name'], 'image')
    #     if not os.path.exists(image_path):
    #         os.makedirs(image_path, exist_ok=True)
    #     while self._cam and self._cam.frame_ready():
    #         frame = self._cam.get_frame()
    #         if not self._image_filter(frame):
    #             continue
    #         filename = '%s.jpg'%datetime.fromtimestamp(frame.timestamp).strftime('%Y%m%d%H%M%S_%f')
    #         h, w = frame.content.shape[0], frame.content.shape[1]
    #         if w > 640:
    #             factor = 640 / w
    #             h = int(h * factor)
    #             w = int(w * factor)
    #             img = cv2.resize(frame.content, (w, h))
    #         else:
    #             img = frame.content
    #         cv2.imwrite(os.path.join(image_path, filename), img)
    #     return True
    def _handle_reset_msg(self, params):
        if self._sess:
            sess = {
                    'name':self._sess['name'],
                    'plate':self._sess['plate'],
                    'dir_num':self._sess['dir_num'],
                    'direction':self._sess['direction'],
                    'data_path':self._sess['data_path'],
                    'collector':self._collector,
                    'ref_distance':self._collector.ref_distance,
                    'box_length':self._sess['box_length'],
                    'flag_reset':True,
                }
            self._logger.info('[%s]collect finish'%(self._sess['name']))
            appevents.publish_event(appevents.APP_EV_COLLECT_FINISH, data={'name':self._sess['name']})
            self._cam_snap_stop()
            sess['images'] = self._prepare_image()
            if not self._q_out.full():
                self._q_out.put(sess)
            self._sess = None
            self._frame_cache = []
            self._image_cache = []
            self._frames_h = self._frames_v = []
            self._flag_save_start = self._flag_save_finish = False
            
            if self._sess_queue.empty():
                appevents.publish_event(appevents.APP_EV_COLLECT_IDLE)
        return
    def _msg_handle(self, message):
        #self._logger.debug('handle msg, {}'.format(message))
        if message['msg'] == 'start':
            self._handle_start_msg(message.get('params'))
        elif message['msg'] == 'frame':
            self._handle_frame_msg(message.get('params'))
        elif message['msg'] == 'reset':
            self._handle_reset_msg(message.get('params'))
    def stop(self):
        self._queue.put(None)
        self.join()
    def run(self) -> None:
        self._logger.info('start angle_v:{}, angle_h:{}'.format(
                self._angle_range_v, self._angle_range_h))
        self._cam_init()
        while True:
            self._sess_check()
            try:
                msg = self._queue.get(block=True, timeout=0.1)
            except:
                continue
            if not msg:
                break
            try:
                self._msg_handle(msg)
            except Exception as e:
                self._logger.error('msg_handle error:{}'.format(traceback.format_exc()))
        self._cam_deinit()
        self._logger.info('exit ...')
