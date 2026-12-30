from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Mapping as _Mapping, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class EventId(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    EVENT_ID_UNSPECIFIED: _ClassVar[EventId]
    EVENT_ID_SYS_ERROR: _ClassVar[EventId]
    EVENT_ID_SESS_START: _ClassVar[EventId]
    EVENT_ID_SESS_FINISH: _ClassVar[EventId]
    EVENT_ID_DETECT_RESULT: _ClassVar[EventId]
EVENT_ID_UNSPECIFIED: EventId
EVENT_ID_SYS_ERROR: EventId
EVENT_ID_SESS_START: EventId
EVENT_ID_SESS_FINISH: EventId
EVENT_ID_DETECT_RESULT: EventId

class CommonResp(_message.Message):
    __slots__ = ("err", "err_msg")
    ERR_FIELD_NUMBER: _ClassVar[int]
    ERR_MSG_FIELD_NUMBER: _ClassVar[int]
    err: int
    err_msg: str
    def __init__(self, err: _Optional[int] = ..., err_msg: _Optional[str] = ...) -> None: ...

class StatusReq(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class StatusInfo(_message.Message):
    __slots__ = ("cpu_percent", "mem_percent", "mea_status")
    CPU_PERCENT_FIELD_NUMBER: _ClassVar[int]
    MEM_PERCENT_FIELD_NUMBER: _ClassVar[int]
    MEA_STATUS_FIELD_NUMBER: _ClassVar[int]
    cpu_percent: float
    mem_percent: float
    mea_status: int
    def __init__(self, cpu_percent: _Optional[float] = ..., mem_percent: _Optional[float] = ..., mea_status: _Optional[int] = ...) -> None: ...

class StatusResp(_message.Message):
    __slots__ = ("common", "status")
    COMMON_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    common: CommonResp
    status: StatusInfo
    def __init__(self, common: _Optional[_Union[CommonResp, _Mapping]] = ..., status: _Optional[_Union[StatusInfo, _Mapping]] = ...) -> None: ...

class Image(_message.Message):
    __slots__ = ("name", "content")
    NAME_FIELD_NUMBER: _ClassVar[int]
    CONTENT_FIELD_NUMBER: _ClassVar[int]
    name: str
    content: bytes
    def __init__(self, name: _Optional[str] = ..., content: _Optional[bytes] = ...) -> None: ...

class DetectResult(_message.Message):
    __slots__ = ("session_id", "length", "width", "height", "volume")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    LENGTH_FIELD_NUMBER: _ClassVar[int]
    WIDTH_FIELD_NUMBER: _ClassVar[int]
    HEIGHT_FIELD_NUMBER: _ClassVar[int]
    VOLUME_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    length: float
    width: float
    height: float
    volume: float
    def __init__(self, session_id: _Optional[str] = ..., length: _Optional[float] = ..., width: _Optional[float] = ..., height: _Optional[float] = ..., volume: _Optional[float] = ...) -> None: ...

class Event(_message.Message):
    __slots__ = ("evid", "sys_err", "sess_start", "sess_finish", "detect_result")
    EVID_FIELD_NUMBER: _ClassVar[int]
    SYS_ERR_FIELD_NUMBER: _ClassVar[int]
    SESS_START_FIELD_NUMBER: _ClassVar[int]
    SESS_FINISH_FIELD_NUMBER: _ClassVar[int]
    DETECT_RESULT_FIELD_NUMBER: _ClassVar[int]
    evid: EventId
    sys_err: EvSysError
    sess_start: EvSessStart
    sess_finish: EvSessFinish
    detect_result: EvDetectResult
    def __init__(self, evid: _Optional[_Union[EventId, str]] = ..., sys_err: _Optional[_Union[EvSysError, _Mapping]] = ..., sess_start: _Optional[_Union[EvSessStart, _Mapping]] = ..., sess_finish: _Optional[_Union[EvSessFinish, _Mapping]] = ..., detect_result: _Optional[_Union[EvDetectResult, _Mapping]] = ...) -> None: ...

class EvSysError(_message.Message):
    __slots__ = ("message",)
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    message: str
    def __init__(self, message: _Optional[str] = ...) -> None: ...

class EvSessStart(_message.Message):
    __slots__ = ("session_id", "plate")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    PLATE_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    plate: str
    def __init__(self, session_id: _Optional[str] = ..., plate: _Optional[str] = ...) -> None: ...

class EvSessFinish(_message.Message):
    __slots__ = ("session_id",)
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    def __init__(self, session_id: _Optional[str] = ...) -> None: ...

class EvDetectResult(_message.Message):
    __slots__ = ("result",)
    RESULT_FIELD_NUMBER: _ClassVar[int]
    result: DetectResult
    def __init__(self, result: _Optional[_Union[DetectResult, _Mapping]] = ...) -> None: ...

class Points(_message.Message):
    __slots__ = ("frame_id", "timestamp", "total", "positions", "colors")
    FRAME_ID_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_FIELD_NUMBER: _ClassVar[int]
    TOTAL_FIELD_NUMBER: _ClassVar[int]
    POSITIONS_FIELD_NUMBER: _ClassVar[int]
    COLORS_FIELD_NUMBER: _ClassVar[int]
    frame_id: int
    timestamp: int
    total: int
    positions: bytes
    colors: bytes
    def __init__(self, frame_id: _Optional[int] = ..., timestamp: _Optional[int] = ..., total: _Optional[int] = ..., positions: _Optional[bytes] = ..., colors: _Optional[bytes] = ...) -> None: ...
