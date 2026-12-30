import struct

import fastcrc

import apputils
from . import msg_pb2
ERROR_OK = 0
ERROR_PARAM_ERR = 1
ERROR_FAILED = 2
ERROR_ALREADY_START = 3
ERROR_NOT_START = 4

MSG_ID_STATUS = 1
MSG_ID_START = 2
MSG_ID_STOP = 3
MSG_ID_FILELSIT = 4
MSG_ID_FILE_DOWNLOAD = 5
MSG_ID_FILE_EXPORT = 6
MSG_ID_PULSE = 7
MSG_ID_RESUME = 8
MSG_ID_SESS_DELETE = 9
MSG_ID_MEA_STATUS = 10
MSG_ID_SESS_STATUS = 11

MSG_ID_NOTIFY_EVENTS = 0x8001
MSG_ID_NOTIFY_POINTS = 0x8002

class NoEnoughDataError(Exception):
    def __init__(self, *args: object, expected=0) -> None:
        super().__init__(*args)
        self.expected = expected
class ParseError(Exception):
    def __init__(self, *args: object) -> None:
        super().__init__(*args)
class MessageHanldeError(Exception):
    def __init__(self, *args: object, errno=ERROR_FAILED, message='') -> None:
        super().__init__(*args)
        self.errno = errno
        self.message = message
class WSPacket():
    MAGIC = 0x3736
    MAGIC_BYTES = MAGIC.to_bytes(2, 'big')
    HEADER_FMT = '>HHIIHH'
    MSG_INDEX = {
            str(MSG_ID_STATUS): (msg_pb2.StatusReq, msg_pb2.StatusResp),
            str(MSG_ID_NOTIFY_EVENTS): (None, msg_pb2.Event),
            str(MSG_ID_NOTIFY_POINTS): (None, msg_pb2.Points),
        }
    def __init__(self, seq = 0, msgid = 0, payload = None) -> None:
        self.seq = seq
        self.msgid = msgid
        self.payload_len = 0
        self.payload_crc = 0
        self.payload = payload
        self._header_size = struct.calcsize(self.HEADER_FMT)
        self.bytes_used = 0
        self._flag_req = False
    def _crc(self, content):
        return fastcrc.crc16.modbus(content)
    def _parse_header(self, content=b''):
        idx =  content.find(self.MAGIC_BYTES)
        if idx < 0:
            self.bytes_used = len(content)
            return False
        #record the insufficient bytes
        self.bytes_used = idx
        header_content = content[idx:]
        if len(header_content) < self._header_size:
            raise NoEnoughDataError(expected=self._header_size)
        magic, msgid, seq, payload_len, payload_crc, header_crc = struct.unpack(self.HEADER_FMT, header_content[:self._header_size])
        crc = self._crc(header_content[:self._header_size - 2])
        if crc != header_crc:
            #invalid header, skip magic bytes
            self.bytes_used += len(self.MAGIC_BYTES)
            raise ParseError('header crc not match, expect %04x but %04x found'%(crc, header_crc))
            return False
        self.msgid = msgid
        self.seq = seq
        self.payload_len = payload_len
        self.payload_crc = payload_crc
        return True

    def _parse_payload(self, content):
        key = str(self.msgid)
        if key not in self.MSG_INDEX.keys():
            raise ValueError('invalid msgid')
            return False
        req_cls, resp_cls = self.MSG_INDEX.get(key)
        decode_cls = req_cls if self._flag_req else resp_cls
        if decode_cls:
            self.payload = decode_cls.FromString(content)
        return True
        
    def parse(self, content=b'', request=True):
        if not self._parse_header(content=content):
            return False
        
        if len(content) - self.bytes_used < self.payload_len + self._header_size:
            raise NoEnoughDataError(expected=self._header_size + self.payload_len)
        
        #mark header bytes as used
        self.bytes_used += self._header_size
        #no need to parse payload
        if not self.payload_len:
            self.payload = None
            return True

        content_remain = content[self.bytes_used:]
        payload = content_remain[:self.payload_len]
        crc = self._crc(content=payload)
        self.bytes_used += self.payload_len
        if crc != self.payload_crc:
            raise ParseError('payload crc not match, expected %04x but %04x found'%(crc, self.payload_crc))
            return False
        self._flag_req = request
        return self._parse_payload(content=payload)
    def _format_payload(self):
        key = str(self.msgid)
        if key not in self.MSG_INDEX.keys():
            raise ValueError('invalid msgid')
        if type(self.payload) not in self.MSG_INDEX.get(key):
            raise TypeError('invalid payload type')
        return self.payload.SerializePartialToString()
    def _format_header(self):
        header = struct.pack(self.HEADER_FMT, self.MAGIC, self.msgid, 
                self.seq, self.payload_len, self.payload_crc, 0)
        header_crc = self._crc(header[:-2])
        return header[:-2] + header_crc.to_bytes(2, 'big')
    def format(self):
        watch = apputils.StopWatch()
        watch.start()
        payload = self._format_payload()
        watch.stop()
        self.payload_crc = self._crc(payload)
        self.payload_len = len(payload)
        header = self._format_header()
        if not header:
            return False
        return header + payload