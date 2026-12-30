import base64
import logging
import os
import queue
import sys
import time
import threading
import uuid
from concurrent import futures
from datetime import datetime
from io import BytesIO

import cv2
import numpy
import grpc
import rclpy

import appevents
import lidar_service_pb2
import lidar_service_pb2_grpc
import volume_pb2
import volume_pb2_grpc
import storage
from lidar_listener_ros2 import PointCloud2Listener
from data_collector import DataCollectThread
from analyser2 import AnalyseThread


class LidarServicer(volume_pb2_grpc.LidarServiceServicer):
    def __init__(self, handler_func) -> None:
        super().__init__()
        self._handler = handler_func
    def _handle(self, api, request, context):
        return self._handler(api, request, context)
    def Start(self, request, context):
        return self._handle('start', request, context)
    def Status(self, request, context):
        return self._handle('get_sess_status', request, context)
    def PcEvent(self, request, context):
        return self._handle('pc_event', request, context)
    def Reset(self, request, context):
        return self._handle('reset', request, context)
    
       
class LidarListenerThread(threading.Thread):
    def __init__(self, queue_out, logger=None, angle_range=(-90, 90)) -> None:
        super().__init__()
        self._queue_out = queue_out
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._listener = PointCloud2Listener(logger=logger, topic='/xtsdk_ros/xtsdk_node/points',
                on_frame=self._on_frame, angle_range=angle_range)
        self.flag_stop = threading.Event()
        self._lock = threading.RLock()
    
    def _on_frame(self, frame):
        # self._logger.debug('%s-%d'%(frame.frame_id, frame.seq))
        self._queue_out.put(frame)
        
    def stop(self):
        self.flag_stop.set()
        self.join()
    def pulse(self):
        self._listener.pulse()
        # if self._listener_h.is_started():
        #     self._listener_h.stop()
    def resume(self):
        self._listener.resume()
        # if not self._listener_h.is_started():
        #     self._listener_h.start()
    def is_pulsed(self):
        return self._listener.is_pulsed()
    def run(self):
        self._logger.info('start')
        rate = self._listener.create_rate(100)
        self._listener.pulse()
        self._listener.start()

        while rclpy.ok():
            try:
                rclpy.spin_once(self._listener)
                time.sleep(0.01)
            except:
                break
            if self.flag_stop.is_set():
                break
        self._listener.destroy_rate(rate)
        # self.listener.stop()
        self._listener.stop()
        self._listener.destroy_node()
        self._logger.info('exit')

class LidarReportThread(threading.Thread):
    def __init__(self, addr='localhost', port=20000, data_path='', logger=None, q_in=None, q_out=None) -> None:
        super().__init__()
        self._addr = addr
        self._port = port
        self._storage = storage.MainStorage(data_path=data_path)
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._q_in = q_in if q_in else queue.Queue()
        self._q_out = q_out
        self._pc_queue = queue.Queue()
        self._pc_thread = None
    def _report(self, sess):
        sess_name = sess['name']
        sess_obj = self._storage.session_get(name=sess_name)
        if not sess_obj:
            return False
        if not sess_obj.is_finish():
            return False
        addr = "%s:%d"%(self._addr, self._port)
        channel = grpc.insecure_channel(addr)
        stub = volume_pb2_grpc.LidarServiceStub(channel=channel)
        req = volume_pb2.VolumeEventReq()
        req.common.req_id = sess_name
        req.common.code = 0
        req.status = 2
        req.volume = str(sess['volume'])
        req.length = int(sess.get('length', 0) * 1000)
        req.width = int(sess.get('width', 0) * 1000)
        req.height = int(sess.get('height', 0) * 1000)
        req.direction = sess['dir_num']
        img_cnt = 0
        images = sess.get('images')
        if not images:
            self._logger.error('images not exist')
            images = []
        for frame in images:
            #self._logger.debug('%s', file)
            img = volume_pb2.Image()
            img.id = str(uuid.uuid3(uuid.uuid4(), frame['name']))
            content = None
            if type(frame['content']) == bytes:
                content = frame['content']
            elif type(frame['content']) == BytesIO:
                content = frame['content'].getvalue()
            elif type(frame['content']) == numpy.ndarray:
                success, buf = cv2.imencode('.jpg', frame['content'])
                if success:
                    content = buf.tobytes()
            if not content:
                continue
            img.img = base64.b64encode(content)
            req.imgs.append(img)
            img_cnt += 1
        try:
            resp = stub.VolumeEvent(req)
        except Exception as e:
            self._logger.error('[{}]report failed, {}'.format(sess_name, e))
            return False
        self._logger.info('[{}]report finish, img_cnt:{}, resp:{}'.format(sess_name, img_cnt, resp))
        if not sess.get('flag_reset'):
            appevents.publish_event(appevents.APP_EV_PC_RESULT, {
                'session':sess_name,
                'data_list':sess.get('data_list'),
                'box_idx':sess.get('box_idx'),
            })
        return True
    def _generate_pc(self):
        while True:
            frame = self._pc_queue.get()
            if frame is None:
                break
            self._logger.debug('got frame')
            yield frame
    def _pc_report_task(self):
        addr = "%s:%d"%(self._addr, self._port)
        self._logger.debug('address:%s:%d'%(self._addr, self._port))
        try:
            channel = grpc.insecure_channel(addr)
            stub = volume_pb2_grpc.LidarServiceStub(channel=channel)
            stub.PcEvent(self._generate_pc())
        except Exception as e:
            self._logger.error('pc report error, {}'.format(e))
        
        channel.close()
        while self._pc_queue.qsize() > 0:
            self._pc_queue.get()
        self._logger.debug('exit')
        
        
    def _pc_report_start(self):
        self._pc_thread = threading.Thread(target=self._pc_report_task)
        self._pc_thread.start()
    def _pc_report_stop(self):
        if self._pc_thread.is_alive():
            self._pc_queue.put(None)
            
    def _on_pc_event(self, evdata):
        if not self._pc_thread:
            return False
        fields = [
            volume_pb2.PCField(name='x', type=volume_pb2.PC_FIELD_TYPE_DOUBLE),
            volume_pb2.PCField(name='y', type=volume_pb2.PC_FIELD_TYPE_DOUBLE)
        ]
        dtype={'names':['x', 'y'], 'formats':[float, float]}
        if not evdata:
            return False
        frames_h = evdata.get('frames_h')
        if not frames_h:
            return False
        sessid = evdata.get('session')
        if not sessid:
            self._logger.error('missing sessid')
            return False
        self._logger.debug('pc_event:session:%s,frame:%d'%(sessid, len(frames_h)))
        for frame in frames_h[-1:]:
            arr_pc = frame.get_orignal_data()
            arr = numpy.empty(len(arr_pc), dtype=dtype)
            arr['x'] = arr_pc['x']
            arr['y'] = arr_pc['y']
            req = volume_pb2.PCFrame(fields=fields, content=arr.tobytes(), req_id=sessid)
            self._logger.debug('put frame, queue len:%d'%self._pc_queue.qsize())
            self._pc_queue.put(req)
       
    def _on_appevent(self, ev):
        # if ev['event'] == appevents.APP_EV_PC:
        #     self._on_pc_event(ev.get('data'))
        # elif ev['event'] == appevents.APP_EV_COLLECT_START:
        #     self._pc_report_start()
        # elif ev['event'] == appevents.APP_EV_COLLECT_FINISH:
        #     self._pc_report_stop()
        return

    def run(self) -> None:
        self._logger.info('start ...')
        self._logger.debug('address:%s:%d', self._addr, self._port)
        appevents.subscribe_events(self._on_appevent)
        while True:
            try:
                sess = self._q_in.get(timeout=0.1)
            except:
                continue
            if not sess:
                break
            try:
                self._report(sess)
            except :
                self._logger.error('report error', exc_info=sys.exc_info())
            if self._q_out and not self._q_out.full():
                self._q_out.put(sess)
        appevents.unsubscribe_events(self._on_appevent)
        self._logger.info('exit ...')
        
    def stop(self):
        self._q_in.put(None)
        self.join()
        
class DataStorageThread(threading.Thread):
    def __init__(self, logger=None, data_path='', q_in = None) -> None:
        super().__init__()
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._data_path = data_path
        self._q_in = q_in if q_in else queue.Queue()
    def _save_images(self, sess):
        image_path = os.path.join(sess['data_path'], sess['name'], 'image')
        if not os.path.exists(image_path):
            os.makedirs(image_path, exist_ok=True)
        image_list = sess.get('images')
        if not image_list:
            self._logger.error('images not exist')
            return False
        for frame in image_list:
            filename = os.path.join(image_path, frame['name'])
            if type(frame['content']) == numpy.ndarray:
                cv2.imwrite(filename=filename, img=frame['content'])
            else:
                with open(filename, 'wb') as fp:
                    if type(frame['content']) == bytes:
                        fp.write(frame['content'])
                    elif type(frame['content']) == BytesIO:
                        fp.write(frame['content'].getvalue())

        return True

    def _storage(self, sess):
        self._logger.info('[%s] storage start ...'%sess['name'])
        collector = sess.get('collector')
        if collector:
            collector.save()
        self._save_images(sess)
        self._logger.info('[%s] storage finish ...'%sess['name'])
        return True
        
        
    def run(self):
        self._logger.info('start ...')
        while True:
            try:
                sess = self._q_in.get(timeout=0.1)
            except:
                continue
            if not sess:
                break
            try:
                self._storage(sess)
            except Exception as e:
                self._logger.error('storage error:{}'.format(e))
        self._logger.info('exit ...')
    def stop(self):
        self._q_in.put(None)
        self.join()

class LidarServiceThread(threading.Thread):
    STATUS_IDLE = 1
    STATUS_COLLECT = 2
    STATUS_ANALYSE = 3
    def __init__(self, port, logger=None, data_path='') -> None:
        super().__init__()
        self._port = port
        self._flag_stop = threading.Event()
        self._server = None
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._data_path = data_path
        self._config_obj = storage.Config(os.path.join(data_path, 'config'))
        self._auto_detect = self._config_obj.get('init', 'auto_detect')
        self._static_mode = self._config_obj.get('detect', 'static_mode')
        self._storage = storage.MainStorage(data_path=data_path)
        self._servicer = LidarServicer(handler_func=self._msg_handle)
        self._flag_start = False
        self._current_sess = None
        self._last_plate = None
        self._last_plate_ts = 0
        self._status = self.STATUS_IDLE
        self._pc_queue = None
        self._pc_intv = 0
        self._pc_count = 0
        self._api_list = {
            'start':self._handle_start_msg,
            'get_sess_status':self._handle_status_msg,
            'pc_event':self._handle_pc_event_msg,
            'reset':self._handle_reset_msg,
        }
        self._analyse_queue = queue.Queue(maxsize=100)
        self._collect_queue = queue.Queue(maxsize=100)
        self._frame_queue = queue.Queue(maxsize=100)
        self._analyse_out_queue = queue.Queue(maxsize=100)
        self._storage_queue = queue.Queue(maxsize=100)

        self._collect_thread = DataCollectThread(q_in=self._collect_queue, 
                q_out=self._analyse_queue, logger=logger, data_path=data_path)
        self._listener_thread = LidarListenerThread(queue_out=self._frame_queue,
                logger=logger)
        self._analyse_thread = AnalyseThread(logger=logger, q_in=self._analyse_queue,
                data_path=data_path, q_out=self._analyse_out_queue)
        self._report_thread = None
        self._storage_thread = DataStorageThread(logger=logger, 
                data_path=data_path, q_in=self._storage_queue)
        
    def _status_str(self):
        if self._status == self.STATUS_IDLE:
            return 'idle'
        elif self._status == self.STATUS_COLLECT:
            return 'collecting'
        elif self._status == self.STATUS_ANALYSE:
            return 'calculating'
        else:
            return 'unknown'
    def _events_init(self):
        appevents.subscribe_events(self._ev_handler)
    def _events_deinit(self):
        appevents.unsubscribe_events(self._ev_handler)
    def _ev_handler(self, ev):
        if ev['event'] == appevents.APP_EV_PC:
            self._on_pc_event(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_COLLECT_START:
            self._on_collect_start(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_COLLECT_FINISH:
            self._on_collect_finish(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_COLLECT_IDLE:
            self._on_collector_idle()
        elif ev['event'] == appevents.APP_EV_ANALYSE_START:
            self._on_analyse_start(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_ANALYSE_FINISH:
            self._on_analyse_finish(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_PC_RESULT:
            self._on_pc_res_event(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_TRUCK_ENTER:
            self._on_truck_enter(ev.get('data'))
        elif ev['event'] == appevents.APP_EV_TRUCK_LEAVE:
            self._on_truck_leave(ev.get('data'))

    def _on_collector_idle(self):
        if not self._auto_detect:
            self._logger.debug('pulse listener')
            self._listener_thread.pulse()
    def _on_collect_start(self, evdata):
        self._status = self.STATUS_COLLECT
        sess_name = evdata.get('name')
        if sess_name:
            self._storage.session_status_update(name=sess_name, 
                    status=storage.SessionRecord.STATUS_COLLECTING)
        if not self._auto_detect and self._listener_thread.is_pulsed():
            self._logger.debug('resume listener')
            self._listener_thread.resume()
    def _on_truck_enter(self, evdata):
        sess = evdata.get('sess')
        if not sess:
            return 
        record = self._storage.session_get(name=sess['name'])
        if not record:
            self._storage.session_start(sess['data_path'], name=sess['name'], 
                    plate=sess['plate'], inout=sess['dir_num'])
        self._storage.session_update_enter_time(name=sess['name'])
    def _on_truck_leave(self, evdata):
        sess = evdata.get('sess')
        if not sess:
            return 
        self._storage.session_update_leave_time(name=sess['name'])
    def _on_collect_finish(self, evdata):
        sess_name = evdata.get('name')
        if sess_name:
            self._storage.session_status_update(name=sess_name, 
                    status=storage.SessionRecord.STATUS_COLLECT_FINISH)
        if self._auto_detect:
            sess_data_path = os.path.join(self._data_path, 'sess', datetime.now().strftime('%Y%m%d'))
            self._send_collect_msg('start', {
                'name':str(uuid.uuid1()),
                'data_path':sess_data_path,
                'plate':'',
                'dir_num': 0,
                'direction': 'unknown',
                'box_length':0,
                })
    def _on_analyse_start(self, evdata):
        self._status = self.STATUS_ANALYSE
        sess_name = evdata.get('name')
        if sess_name:
            self._storage.session_status_update(name=sess_name, 
                    status=storage.SessionRecord.STATUS_ANALYSING)
    def _on_analyse_finish(self, evdata):
        if self._status == self.STATUS_ANALYSE:
            self._status = self.STATUS_IDLE
        sess_name = evdata.get('name')
        if sess_name:
            self._storage.session_status_update(name=sess_name, 
                    status=storage.SessionRecord.STATUS_ANALYSE_FINISH)
    def _clear_collect_queue(self):
        while self._collect_queue.qsize() > 0:
            try:
                self._collect_queue.get(timeout=0.1)
            except:
                break
        return True    
    def _send_collect_msg(self, msg='', params=None):
        self._collect_queue.put({
            'msg':msg,
            'params':params,
            'src':self.__class__.__name__,
        })
        return True
    def _handle_start_msg(self, request:volume_pb2.StartReq, context):
        resp = volume_pb2.StartResp()
        resp.common.req_id = request.req_id
        resp.common.msg = 'ok'
        self._logger.info('recv start req. req_id:%s, plate:%s, direction:%d, length:%d', 
                request.req_id, request.plate_number, request.direction, request.length)
        if not request.req_id:
            resp.common.code = lidar_service_pb2.ERRCODE_PARAM_ERR
            resp.common.msg = 'req_id is empty'
            self._logger.error('req_id is empty')
            return resp
        if not request.plate_number:
            resp.common.code = lidar_service_pb2.ERRCODE_PARAM_ERR
            resp.common.msg = 'plate is empty'
            self._logger.error('req_id is empty')
            return resp
        if self._storage.session_get(request.req_id):
            resp.common.code = lidar_service_pb2.ERRCODE_PARAM_ERR
            resp.common.msg = 'repeated req_id'
            self._logger.error('repeated req_id')
            return resp
        if not self._static_mode and self._last_plate and self._last_plate == request.plate_number:
            if time.time() - self._last_plate_ts < 30:
                resp.common.code = lidar_service_pb2.ERRCODE_PARAM_ERR
                resp.common.msg = 'repeated plate'
                self._logger.error('repeated plate')
                return resp
        self._last_plate = request.plate_number
        self._last_plate_ts = time.time()
        # if self._current_sess:
        #     self._current_sess = self._storage.session_get(self._current_sess.name)
        #     if not self._current_sess.is_finish():
        #         resp.common.code = lidar_service_pb2.ERRCODE_REPEATED_REQ
        #         resp.common.msg = 'current detect session not finish'
        #         self._logger.error('current detect session not finish')
        #         return resp
        name = request.req_id if request.req_id else None
        sess_data_path = os.path.join(self._data_path, 'sess', datetime.now().strftime('%Y%m%d'))
        inout = storage.SessionRecord.DIRECT_OUT if request.direction == 2 else storage.SessionRecord.DIRECT_IN
        self._current_sess = self._storage.session_start(sess_data_path, name=name, 
                plate=request.plate_number, inout=inout)
        self._flag_start = True
        self._send_collect_msg('start', {
                'name':self._current_sess.name,
                'data_path':sess_data_path,
                'plate':self._current_sess.plate,
                'dir_num': request.direction,
                'direction': 'out' if request.direction == 2 else 'in',
                'box_length':request.length/1000,
                })
        
        return resp
    def _handle_sess_status(self, request:volume_pb2.StatusReq, context):
        sess_name = request.req_id
        resp = volume_pb2.StatusResp()
        resp.common.req_id = request.req_id
        resp.common.msg = 'ok'
        if not request.req_id:
            resp.common.code = lidar_service_pb2.ERRCODE_PARAM_ERR
            resp.common.msg = 'req_id is empty'
            return resp
        sess = self._storage.session_get(name=sess_name)
        if not sess:
            resp.common.code = lidar_service_pb2.ERRCODE_NOT_EXIST
            resp.common.msg = 'not exist'
            return resp
        resp.status_code = 2 if sess.is_finish() else 1
        resp.status_msg = 'finish' if sess.is_finish() else 'detecting ...'
        return resp
    def _handle_status_msg(self, request:volume_pb2.StatusReq, context):
        resp = volume_pb2.StatusResp()
        resp.common.msg = 'ok'
        resp.status_code = self._status
        resp.status_msg = self._status_str()
        return resp

    def _handle_pc_event_msg(self, request:volume_pb2.PcEventReq, context):
        if self._pc_queue:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, 'repeated request')
        self._pc_queue = queue.Queue(maxsize=100)
        self._pc_intv = request.interval
        self._logger.debug('recv pc_event req, intv:%d'%(request.interval))
        while context.is_active():
            try:
                frame = self._pc_queue.get(timeout=0.1)
            except:
                continue
            yield frame
        self._logger.debug('pc_event req finish')
        self._pc_queue = None
    def _handle_reset_msg(self, request, context):
        self._logger.info('recv reset req.')
        if not self._auto_detect and not self._listener_thread.is_pulsed():
            self._logger.debug('pulse listener')
            self._listener_thread.pulse()
        resp = volume_pb2.ResetResp()
        resp.common.msg = 'ok'
        self._clear_collect_queue()
        self._send_collect_msg('reset')
        return resp
    def _msg_handle(self, api, request, context):
        if api not in self._api_list.keys():
            return None
        return self._api_list[api](request, context)  
    def _start_server(self):
        server_options = [
            ("grpc.keepalive_time_ms", 30000),
            ("grpc.keepalive_timeout_ms", 3000),
            ("grpc.http2.min_ping_interval_without_data_ms", 10000),
            # ("grpc.max_connection_idle_ms", 10000),
            # ("grpc.max_connection_age_ms", 30000),
            # ("grpc.max_connection_age_grace_ms", 5000),
            ("grpc.http2.max_pings_without_data", 0),
            ("grpc.keepalive_permit_without_calls", 0),
        ]
        self._server = grpc.server(futures.ThreadPoolExecutor(max_workers=10), 
                options=server_options)
        volume_pb2_grpc.add_LidarServiceServicer_to_server(
                servicer=self._servicer, server=self._server)
        address = "0.0.0.0:%d"%self._port
        self._server.add_insecure_port(address=address)
        self._server.start()
        
    def _stop_server(self):
        if not self._server:
            return False
        self._server.stop(0)
        self._server = None
    
    def stop(self):
        self._flag_stop.set()
        self.join()
    def _init(self):
        self._start_server()
        self._listener_thread.start()
        
        self._collect_thread.start()
        self._analyse_thread.start()
        address = self._config_obj.get('volume_service', 'address')
        port = self._config_obj.get('volume_service', 'port')
        self._report_thread = LidarReportThread(logger=self._logger, 
                q_in=self._analyse_out_queue, q_out=self._storage_queue,
                addr=address,
                port=20000, data_path=self._data_path)
        self._report_thread.start()
        self._storage_thread.start()
        self._events_init()
        if self._auto_detect:
            if self._listener_thread.is_pulsed():
                self._listener_thread.resume()
            sess_data_path = os.path.join(self._data_path, 'sess', datetime.now().strftime('%Y%m%d'))
            self._send_collect_msg('start', {
                'name':str(uuid.uuid1()),
                'data_path':sess_data_path,
                'plate':'',
                'dir_num': 0,
                'direction': 'unknown',
                'box_length':0,
                })
            
    def _deinit(self):
        self._events_deinit()
        self._listener_thread.stop()
        self._stop_server()
        self._collect_thread.stop()
        self._analyse_thread.stop()
        self._report_thread.stop()
        self._storage_thread.stop()
    def _frame_handle(self):
        while not self._frame_queue.empty():
            frame = self._frame_queue.get()
            self._send_collect_msg('frame', {'frame':frame})
        
    def _data_dispatch(self):
        if not self._frame_queue.empty():
            self._frame_handle()
    def _on_pc_res_event(self, evdata):
        if not self._pc_queue:
            return False
        if self._pc_queue.full():
            self._logger.error('queue full')
            return False
        sessid = evdata.get('session', None)
        data_list = evdata.get('data_list', None)
        box_idx = evdata.get('box_idx', None)
        if not data_list:
            return False
        if box_idx is None:
            return False
        fields = [
            volume_pb2.PCField(name='z', type=volume_pb2.PC_FIELD_TYPE_FLOAT),
            volume_pb2.PCField(name='x', type=volume_pb2.PC_FIELD_TYPE_FLOAT),
            volume_pb2.PCField(name='y', type=volume_pb2.PC_FIELD_TYPE_FLOAT)
        ]
        # dtype={'names':['x', 'y', 'z'], 'formats':[float, float, float]}
        data = data_list[int(len(data_list)/2)]
        cluster = data['cluster']
        arr_points = cluster.point.positions.numpy()
        self._logger.debug('format pc frame, session:%s, points:%d'%(sessid, len(arr_points)))
        off = 0
        while off < len(arr_points):
            arr_tmp  =arr_points[off:off+1000]
            req = volume_pb2.PCFrame(fields=fields, name='points', 
                    content=arr_tmp.tobytes(), req_id=sessid)
            # self._logger.debug('put frame, queue len:%d'%self._pc_queue.qsize())
            self._pc_queue.put(req)
            off += 1000
        #put empty frame
        req = volume_pb2.PCFrame(fields=fields, req_id=sessid)
        # self._logger.debug('put frame, queue len:%d'%self._pc_queue.qsize())
        self._pc_queue.put(req)

    def _on_pc_event(self, evdata):
        if self._listener_thread.is_pulsed():
            return False
        if not self._pc_queue:
            return False
        if self._pc_queue.full():
            self._logger.error('queue full')
            return False
        flag_save_start = evdata.get('save_start')
        flag_save_finish = evdata.get('save_finish')
        fields = [
            volume_pb2.PCField(name='x', type=volume_pb2.PC_FIELD_TYPE_DOUBLE),
            volume_pb2.PCField(name='y', type=volume_pb2.PC_FIELD_TYPE_DOUBLE)
        ]
        dtype={'names':['x', 'y'], 'formats':[float, float]}
        if not evdata:
            return False
        frames_h = evdata.get('frames_h')
        if not frames_h:
            return False
        sessid = evdata.get('session')
        if not sessid:
            self._logger.error('missing sessid')
            return False
        #self._logger.debug('pc_event:session:%s,frame:%d'%(sessid, len(frames_h)))
        if not flag_save_start:
            frames_h = frames_h[-1:]
            intv = 0
        else:
            intv = self._pc_intv
        for frame in frames_h:
            if self._pc_count < intv:
                self._pc_count += 1
                continue
            self._pc_count = 0
            arr_pc = frame.get_orignal_data()
            arr = numpy.empty(len(arr_pc), dtype=dtype)
            arr['x'] = arr_pc['x']
            arr['y'] = arr_pc['y']
            req = volume_pb2.PCFrame(fields=fields, name='h', 
                    timestamp=int(frame.timestamp * 1000), 
                    content=arr.tobytes(), req_id=sessid)
            # self._logger.debug('put frame, queue len:%d'%self._pc_queue.qsize())
            self._pc_queue.put(req)
            if self._pc_queue.full():
                self._logger.error('queue full')
                return False
        frames_v = evdata.get('frames_v')
        if not frames_v:
            return True
        #handle frame_v
        for frame in frames_v:
            arr_pc = frame.get_orignal_data()
            arr = numpy.empty(len(arr_pc), dtype=dtype)
            arr['x'] = arr_pc['x']
            arr['y'] = arr_pc['y']
            req = volume_pb2.PCFrame(fields=fields, name='v', 
                    timestamp=int(frame.timestamp * 1000), 
                    content=arr.tobytes(), req_id=sessid)
            # self._logger.debug('put frame, queue len:%d'%self._pc_queue.qsize())
            self._pc_queue.put(req)
  
    def run(self) -> None:
        self._logger.info('start ...')
        self._init()
        while not self._flag_stop.is_set():
            try:
                frame = self._frame_queue.get(timeout=0.1)
            except:
                continue
            if not frame:
                break
            if self._listener_thread.is_pulsed():
                continue
            self._send_collect_msg('frame', {'frame':frame})
        self._deinit()
        self._logger.info('exit ...')