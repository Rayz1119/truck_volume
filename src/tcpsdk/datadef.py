LC_UNKNOWN = 0 #未知颜色
LC_BLUE = 1 #蓝色
LC_YELLOW = 2 #黄色
LC_WHITE = 3 #白色
LC_BLACK = 4 #黑色
LC_GREEN = 5 #绿色

LT_UNKNOWN = 0  #未知车牌
LT_BLUE = 1 #蓝牌小汽车
LT_BLACK = 2 #黑牌小汽车
LT_YELLOW = 3 #单排黄牌
LT_YELLOW2 = 4 #双排黄牌（大车尾牌，农用车）
LT_POLICE = 5 #警车车牌
LT_ARMPOL = 6 #武警车牌
LT_INDIVI = 7 #个性化车牌
LT_ARMY = 8 #单排军车牌
LT_ARMY2 = 9 #双排军车牌
LT_EMBASSY = 10 #使馆车牌
LT_HONGKONG = 11 #香港进出中国大陆车牌
LT_TRACTOR = 12 #农用车牌
LT_COACH = 13 #教练车牌
LT_MACAO = 14 #澳门进出中国大陆车牌
LT_ARMPOL2 = 15 #双层武警车牌
LT_ARMPOL_ZONGDUI = 16 #武警总队车牌
LT_ARMPOL2_ZONGDUI = 17 #双层武警总队车牌

DIRECTION_LEFT = 0 #左
DIRECTION_RIGHT = 1 #右
DIRECTION_UP = 2 #上
DIRECTION_DOWN = 3 #下

LCOLOUR_WHITE = 0 #白
LCOLOUR_SILVER = 1 #灰(银)
LCOLOUR_YELLOW = 2 #黄
LCOLOUR_PINK = 3 #粉
LCOLOUR_RED = 4 #红
LCOLOUR_GREEN = 5 #绿
LCOLOUR_BLUE = 6 #蓝
LCOLOUR_BROWN = 7 #棕
LCOLOUR_BLACK = 8 #黑
 
TRIGGER_TYPE_AUTO = 0 # 自动
TRIGGER_TYPE_EXTERNAL = 1 # 外部
TRIGGER_TYPE_SOFTWARE = 2 # 软件
TRIGGER_TYPE_VLOOP = 3 # 虚拟地感线圈

class VZLPRCResultType():
    REALTIME = 0
    STABLE = 1
    FORCE_TRIGGER = 2
    IO_TRIGGER = 3
    VLOOP_TRIGGER = 4
    MULTI_TRIGGER = 5
    def __init__(self) -> None:
        pass

 
