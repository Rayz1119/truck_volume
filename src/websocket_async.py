import asyncio
import logging
import os
import struct
import sys
import threading
import time

from collections.abc import Iterator, Iterable
from datetime import datetime
from io import BytesIO
from queue import Queue

from PIL import Image
import websockets.exceptions as ws_exceptions
try:
    from websockets.asyncio.server import serve, ServerConnection
except ImportError:  # older websockets (e.g. Ubuntu 24.04 apt package)
    from websockets.server import serve
    try:
        from websockets.server import WebSocketServerProtocol as ServerConnection
    except ImportError:
        from websockets.legacy.server import WebSocketServerProtocol as ServerConnection
from websockets.protocol import OPEN
from google.protobuf import message

import appevents
import apputils
from storage import MainStorage
from ws import msg_pb2
from ws.msg import *

class WebsocketServer():
    def __init__(self, connection:ServerConnection, handler=None, logger = None) -> None:
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._connection = connection
        self._connction_closed = False
        self._id = str(connection.id)
        self._notify_queue = Queue()
        
        self._cache = b''
        self._notify_seq = 0
        self._msg_handler = handler
    
    async def _msg_handle(self, packet:WSPacket):
        if callable(self._msg_handler):
            try:
                resp = self._msg_handler(packet)
            except Exception as e:
                self.notify_sys_err('message handle error: (seq:{:d}, msgid:{:d}), errorinfo:{}'.format(packet.seq, packet.msgid, e))
                self._logger.error('message handle error: (seq:{:d}, msgid:{:d})'.format(packet.seq, packet.msgid), exc_info=sys.exc_info())
                return False
            if not resp:
                self._logger.error('empty resp {}'.format(resp))
                return False
            if isinstance(resp, message.Message):
                resp_pkt = WSPacket(seq=packet.seq, msgid=packet.msgid, 
                        payload=resp)
                await self._send_pkt(resp_pkt)
            elif isinstance(resp, Iterable):
                for payload in resp:
                    pkt = WSPacket(seq=packet.seq, msgid=packet.msgid, 
                            payload=payload)
                    await self._send_pkt(pkt)
            else:
                self._logger.error('unknonw resp type, {}'.format(resp))
        return True
    async def _send(self, data):
        if not self._connection:
            return False
        if self._connction_closed:
            return False
        try:
            await self._connection.send(message=data, text=False)
        except ws_exceptions.ConnectionClosed:
            self._logger.error('[%s]connection closed'%self._id)
            self._connction_closed = True
            return False
        except:
            self._logger.error('[%s]send failed'%self._id)
        return True

    async def _send_pkt(self, pkt):
        ts = time.time()
        try:
            content = pkt.format()
        except Exception as e:
            self._logger.error('format error:{}'.format(e))
            return False
        self._logger.debug('format timecost:%f'%(time.time() - ts))
        await self._send(data=content)
        return True
    async def _data_consume(self):
        packet = WSPacket()
        if not len(self._cache):
            return 
        while True:
            if not self._cache:
                break
            try:
                res = packet.parse(content=self._cache)
            except NoEnoughDataError:
                break
            except Exception as e:
                self._logger.error('parse error, {}'.format(e))
                self._cache = self._cache[packet.bytes_used:]
                continue
            self._cache = self._cache[packet.bytes_used:]
            if res:
                await self._msg_handle(packet=packet)
        
    async def _notify_handle(self):
        size = self._notify_queue.qsize()
        while size > 0:
            pkt = self._notify_queue.get()
            await self._send_pkt(pkt=pkt)
            size -= 1

    async def dispatch(self):
        while True:
            await self._notify_handle()
            try:
                msg = await asyncio.wait_for(self._connection.recv(decode=False), timeout=0.1)
                # msg = await self._connection.recv(decode=False)
            except asyncio.exceptions.TimeoutError:
                if self._connection.state != OPEN:
                    self._logger.error('[%s]:closed'%(self._id, ))
                    break
                continue
            except ws_exceptions.ConnectionClosed:
                self._logger.error('[%s]:closed'%(self._id, ))
                break
            self._cache += msg
            await self._data_consume()
        
    def notify(self, pkt):
        self._notify_seq = self._notify_seq + 1
        pkt.seq = self._notify_seq
        self._notify_queue.put(pkt)
    def notify_sys_err(self, message=''):
        event = msg_pb2.Event(evid=msg_pb2.EVENT_ID_SYS_ERROR)
        event.sys_err.message = message
        pkt = WSPacket(msgid=MSG_ID_NOTIFY_EVENTS, payload=event)
        self.notify(pkt=pkt)
    def notify_sess_start(self, sess_id):
        event = msg_pb2.Event(evid=msg_pb2.EVENT_ID_SESS_START)
        event.sess_start.session_id = sess_id
        pkt = WSPacket(msgid=MSG_ID_NOTIFY_EVENTS, payload=event)
        self.notify(pkt=pkt)
    def notify_sess_finish(self, sess_id):
        event = msg_pb2.Event(evid=msg_pb2.EVENT_ID_SESS_FINISH)
        event.sess_finish.session_id = sess_id
        pkt = WSPacket(msgid=MSG_ID_NOTIFY_EVENTS, payload=event)
        self.notify(pkt=pkt)
    def notify_detect_result(self, sess_id, length=0, 
            width = 0, height=0, img_list=[], qr_list=[]):
        event = msg_pb2.Event(evid=msg_pb2.EVENT_ID_DETECT_RESULT)
        event.detect_result.result.session_id = sess_id
        event.detect_result.result.length = length
        event.detect_result.result.width = width
        event.detect_result.result.height = height
        pkt = WSPacket(msgid=MSG_ID_NOTIFY_EVENTS, payload=event)
        self.notify(pkt=pkt)

    def notify_points(self, frame_id, timestamp, total, positions, colors=None):
        msg = msg_pb2.Points(frame_id=frame_id, timestamp=int(timestamp * 1000), 
                total=total, positions=positions)
        if colors:
            msg.colors = colors
        pkt = WSPacket(msgid=MSG_ID_NOTIFY_EVENTS, payload=msg)
        self.notify(pkt=pkt)
        return True
    def close(self):
        self._connection.close()
    

class WebsocketServerThread(threading.Thread):
    def __init__(self, addr, port, start_cb=None, stop_cb=None, 
            pulse_cb = None, resume_cb = None, logger=None) -> None:
        super().__init__()
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._addr = addr
        self._port = port
        self._start_cb = start_cb
        self._stop_cb = stop_cb
        self._pulse_cb = pulse_cb
        self._resume_cb = resume_cb
        self._server = None
        self._server_task = None
        self._storage = None
        self._flag_stop = threading.Event()
        self._client_list:list[WebsocketServer] = []
        self._client_list_lock = threading.RLock()
        self._status_cache = msg_pb2.StatusInfo()
        self._current_session = ''
        self._result_list = []
        self._handler_index = {
            str(MSG_ID_STATUS): self._handle_status_msg,
        }
    def _handle_status_msg(self, request:msg_pb2.StatusReq):
        self._logger.info('recv satus request')
        self._logger.debug('status:{}'.format(self._status_cache))
        resp = msg_pb2.StatusResp(status=self._status_cache)
        resp.common.err = ERROR_OK
        resp.common.err_msg = 'ok'
        return resp
    
    def _msg_handle(self, packet:WSPacket):
        key = str(packet.msgid)
        handler = self._handler_index.get(key)
        if callable(handler):
            return handler(packet.payload)
        return None
    async def _start_server(self):
        self._server = await serve(handler=self._handler, host=self._addr, 
                port=self._port, ping_timeout=3, )
        self._server_task = asyncio.create_task(self._server.serve_forever())
        try:
            await self._server_task
        except asyncio.CancelledError:
            self._logger.debug('server canceled')
    def _stop_server(self):
        if self._server:
            self._server.close()
    def _register_client(self, client):
        with self._client_list_lock:
            self._client_list.append(client)
    def _unregister_client(self, client):
        with self._client_list_lock:
            self._client_list.remove(client)

    async def _handler(self, websocket:ServerConnection):
        server = WebsocketServer(connection=websocket, handler=self._msg_handle)
        self._register_client(server)
        await server.dispatch()
        self._unregister_client(server)
    def _on_ev_sys_err(self, evdata):
        message = evdata.get('message')
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_sys_err(message = message)
    def _on_ev_sess_start(self, evdata):
        sessid = evdata.get('session_id')
        self._current_session = sessid
        self._result_list = []
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_sess_start(sess_id=sessid)
    def _on_ev_sess_finish(self, evdata):
        sessid = evdata.get('session_id')
        self._current_session = ''
        self._result_list = []
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_sess_finish(sess_id=sessid)
    def _on_ev_sess_delete(self, evdata):
        sessid = evdata.get('session_id')
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_sess_delete(sessionid=sessid)
    def _on_ev_sess_pulse(self, evdata):
        sessid = evdata.get('session_id')
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_sess_pulse(sessionid=sessid)
        return True
    def _on_ev_sess_resume(self, evdata):
        sessid = evdata.get('session_id')
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_sess_resume(sessionid=sessid)
        return True
    def _on_ev_greep(self, evdata):
        self._logger.debug(f'{evdata}')
        if not evdata:
            return False
        abs_val = evdata.get('val')
        if abs_val:
            abs_val = (int(abs_val[0] * 1000), int(abs_val[1] * 1000))
        last_abs_val=evdata.get('last_val')
        if last_abs_val:
            last_abs_val = (int(last_abs_val[0] * 1000), int(last_abs_val[1] * 1000))
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_greeping(line=evdata.get('line'),
                        station_id=evdata.get('station_id'),
                        abs_val=abs_val,
                        last_abs_val=last_abs_val)
        return True
    def _on_ev_detect_result(self, evdata):
        self._logger.debug(f'{evdata}')
        if not evdata:
            return False
        station_id = evdata.get('station_id')
        if not station_id:
            return False
        missed = evdata.get('missed')
        mileage = evdata.get('mileage')
        frames = evdata.get('frames', [])
        tags_left = evdata.get('tags_left', 0)
        tags_right = evdata.get('tags_right', 0)
        qr_list = evdata.get('qr_list', [])
        img_list = []
        qrinfo_list = []
        if not missed:
            for frame in frames:
                content = frame['content']
                if not content.shape[0] * content.shape[1]:
                    self._logger.error('invalid image, name:{}, shape:{}'.format(
                        frame.get('name'), content.shape
                    ))
                    continue
                if len(content.shape) < 3:
                    mode = 'L'
                else:
                    mode = 'RGB'
                img = Image.fromarray(content, mode)
                buf = BytesIO()
                img.save(buf, 'jpeg')
                buf.seek(0)
                img = msg_pb2.Image(name='%s.jpg'%frame.get('name'), 
                        content=buf.read())
                img_list.append(img)
            for qr in qr_list:
                content = qr.get('content')
                if not content:
                    continue
                camname = qr.get('cam', '')
                qrinfo = msg_pb2.QRInfo(content=content, cam_name=camname)
                qrinfo_list.append(qrinfo)
        self._result_list.append({
            'station_id':station_id,
            'missed':missed,
            'mileage':mileage,
            'img_list':img_list,
            'tags_left':tags_left,
            'tags_right':tags_right,
            'qr_list':qrinfo_list,
        })
        with self._client_list_lock:
            for client in self._client_list:
                client.notify_detect_result(station_id, missed=missed, 
                        mileage=mileage, img_list=img_list, tags_left=tags_left, 
                        tags_right=tags_right, qr_list=qrinfo_list)
    def _on_app_event(self, ev):
        event = ev.get('event')
        evdata = ev.get('data')
        if not event:
            return True
        if event == appevents.APP_EV_SYS_ERROR:
            if evdata:
                self._on_ev_sys_err(evdata=evdata)
        elif event == appevents.APP_EV_SESS_START:
            if evdata:
                self._on_ev_sess_start(evdata)
        elif event == appevents.APP_EV_SESS_FINISH:
            if evdata:
                self._on_ev_sess_finish(evdata)
        elif event == appevents.APP_EV_DETECT_RESULT:
            self._on_ev_detect_result(evdata)
        elif event == appevents.APP_EV_SESS_PULSE:
            self._on_ev_sess_pulse(evdata)
        elif event == appevents.APP_EV_SESS_RESUME:
            self._on_ev_sess_resume(evdata)
        elif event == appevents.APP_EV_SESS_DELETE:
            self._on_ev_sess_delete(evdata)
        elif event == appevents.APP_EV_GREEP:
            self._on_ev_greep(evdata)

    def update_status_info(self, cpu_percent=0, mem_percent=0):
        self._status_cache.cpu_percent = cpu_percent
        self._status_cache.mem_percent = mem_percent

    def update_points_frame(self, frame_id, timestamp, arr_positions, arr_colors):
        total = arr_positions.shape[0]
        with self._client_list_lock:
            for client in self._client_list:
                off = 0
                while True:
                    positions = arr_positions[off:off + 1000]
                    colors  = arr_colors[off:off + 1000]
                    client.notify_points(frame_id, timestamp, total, 
                            positions=positions.tobytes(), colors=colors.tobytes())
                    off += 1000
                    if off >= total:
                        break
                client.notify_points(frame_id, timestamp, total, 
                        positions=b'', colors=b'')

    def stop(self):
        self._flag_stop.set()
        self.join()
    def _init(self):
        appevents.subscribe_events(self._on_app_event)
        
    def _deinit(self):
        self._logger.debug('wait connections close')
        while True:
            with self._client_list_lock:
                if not len(self._client_list):
                    break
            time.sleep(0.1)
    async def _stop_check(self):
        while not self._flag_stop.is_set():
            await asyncio.sleep(0.1)
        self._logger.debug('flag stop is set')
        self._stop_server()
    async def _main(self):
        await asyncio.gather(self._start_server(), self._stop_check())
    def run(self):
        self._logger.info('start')
        self._init()
        asyncio.run(self._main())
        self._deinit()
        self._logger.info('exit')