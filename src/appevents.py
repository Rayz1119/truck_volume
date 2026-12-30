from pubsub import pub
APP_EV_COLLECT_START = 'collect_start'
APP_EV_COLLECT_FINISH = 'collect_finish'
APP_EV_COLLECT_IDLE = 'collect_idle'
APP_EV_ANALYSE_START = 'analyse_start'
APP_EV_ANALYSE_FINISH = 'analyse_finish'
APP_EV_STORAGE_START = 'analyse_start'
APP_EV_STORAGE_FINISH = 'analyse_finish'
APP_EV_TRUCK_ENTER = 'truck_enter'
APP_EV_TRUCK_LEAVE = 'truck_leave'
APP_EV_PC = 'pc'
APP_EV_PC_RESULT = 'pc_result'
APP_EV_TOPIC = 'app.event'


def publish_event(ev, data=None):
    pub.sendMessage(APP_EV_TOPIC, ev={
        'event':ev,
        'data':data,
        })

def subscribe_events(handler):
    if not callable(handler):
        return False
    pub.subscribe(handler, APP_EV_TOPIC)
def unsubscribe_events(handler):
    pub.unsubscribe(handler, APP_EV_TOPIC)