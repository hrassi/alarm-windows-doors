# Alarm for door and window : gpio 32 for the door and 33 for windows
# gpio 25 for output but not used here
# we will be using for this project : gpio2 onboard led for internet connectivity
# set the esp_id variable (must be unique : ex    esp_id = "esp10"
# esp/notification    : topic to send notification
# set the interval time for arming the alarm : ARM_START_HOUR  and   ARM_END_HOUR
# set the minimum time to resend notification between 2 triger : alert_min_interval  for the door
# and window_alert_min_interval  for the window  in seconds

# ===============================================================
# ESP32 Alarm System – MQTT Remote Control
# ===============================================================
# 
# Topics for controlling the alarm remotely:
#
# 1. f"{esp_id}/alarm_mode"
#    - Controls the arming mode manually.
#    - Accepted payloads (case-insensitive):
#       "arm" or "on"    → force ARMED
#       "disarm" or "off" → force DISARMED
#       "auto"           → automatic mode (arm/disarm depends on ARM_START_HOUR and ARM_END_HOUR)
#
# 2. f"{esp_id}/arm_start"
#    - Set the starting hour for auto-arming.
#    - Payload: integer 0–23 (hour in 24h format)
#    - Invalid values are ignored, old value is preserved.
#
# 3. f"{esp_id}/arm_end"
#    - Set the ending hour for auto-arming.
#    - Payload: integer 0–23 (hour in 24h format)
#    - Invalid values are ignored, old value is preserved.
#
# 4. f"{esp_id}/alarm/status"
#    - Status topic published automatically whenever a setting changes (or an invalid value is received)
#    - Payload is JSON:
#       {
#           "alarm_mode": "arm"|"disarm"|"auto",
#           "start_hour": 21,
#           "end_hour": 6
#       }
#    - Can be used by your dashboard or Raspberry Pi to monitor current state.
#
# 5. esp/notification
#    - Only used for sending alarm triggers (door/window) to your Raspberry Pi.
#    - Payload examples:
#       "{esp_id}/ Clinic Door Open"
#       "{esp_id}/ Clinic Window Open"
#
# Notes:
# - All settings are persisted in 'alarm_config.json' and survive reboot.
# - Invalid MQTT inputs are ignored, old values remain, and current status is always published.
# - Manual mode overrides time-based auto mode until changed back.
#
# ===============================================================

# Alarm for door and window : gpio 32 for the door and 33 for windows
# gpio 25 for output but not used here


# we will be using for this project : gpio2 onboard led for internet connectivity

# set the esp_id variable (must be unique : ex    esp_id = "esp10"
# esp/notification    : topic to send notification
# set the interval time for arming the alarm : ARM_START_HOUR  and   ARM_END_HOUR
# set the minimum time to resend notification between 2 triger : alert_min_interval  for the door
# and window_alert_min_interval  for the window  in seconds


import network
import time
import machine
import _thread
from umqtt.simple import MQTTClient
import usocket as socket
import gc
import ntptime
import utime

# === ADDED === JSON persistence imports
import ujson

# === ADDED === Manual arming mode control
manual_mode = "auto"      # "auto", "arm", "disarm"
ARM_START_HOUR = 15   # 9 PM
ARM_END_HOUR   = 6    # 6 AM
CONFIG_FILE = "alarm_config.json"

# === ADDED === Flag to indicate status needs publishing
status_update_flag = False



TIMEZONE_OFFSET = 2
DST_START = (3, 29)
DST_END = (10, 25)
DST_OFFSET = 1

def is_dst(year, month, day):
    start = (year, DST_START[0], DST_START[1])
    end = (year, DST_END[0], DST_END[1])
    today = (year, month, day)
    return start <= today < end

def get_local_time_string():
    utc = utime.gmtime()
    year, month, day, hour, minute, second = utc[0], utc[1], utc[2], utc[3], utc[4], utc[5]
    offset = TIMEZONE_OFFSET
    if is_dst(year, month, day):
        offset += DST_OFFSET
        
    t = utime.mktime((year, month, day, hour, minute, second, 0, 0))
    t += offset * 3600

    local = utime.localtime(t)
    year, month, day, hour, minute, second = local[0], local[1], local[2], local[3], local[4], local[5]
    return "{:02d}-{:02d}-{:04d} {:02d}:{:02d}:{:02d}".format(day, month, year, hour, minute, second)



# Watchdog
wdt = machine.WDT(timeout=60000)


# Variables
thread_flag = True
launch_flag = True
led25_changed = 0
led25_status = 0


# === Alert minimum interval ===
alert_min_interval = 60  # for the door
window_alert_min_interval = 60  # for the window


# Configure the LED pins
led25 = machine.Pin(25, machine.Pin.OUT)
led2 = machine.Pin(2, machine.Pin.OUT)

led25.value(1)
led2.value(0)

# Configure inputs
button32 = machine.Pin(32, machine.Pin.IN, machine.Pin.PULL_UP)

# === ADDED === NEW WINDOW SENSOR ON GPIO33
button33 = machine.Pin(33, machine.Pin.IN, machine.Pin.PULL_UP)
critical_level_window = 0


# Start delay
for y in range (1,20):
    led2.value(1)
    time.sleep(0.1)
    led2.value(0)
    time.sleep(0.1)


#WIFI_SSID= "Rassi Net3"
WIFI_SSID = "Phoenix"
WIFI_PASSWORD = "xxxxxx"

esp_id = "esp10"

MQTT_ID = f"{esp_id}"+"_client"
MQTT_BROKER = "90b4xxxxxxxxxxxxxxxxxecb6480.s1.eu.hivemq.cloud"
MQTT_PORT = 8883
MQTT_USER = "sam02"
MQTT_PASSWORD = "xxxxxxhit67"
MQTT_TOPICS = f"{esp_id}/led25"



# WiFi
def connect_to_wifi():
    global wlan
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)

    while True:  # keep trying forever
        if not wlan.isconnected():
            print("Connecting to Wi-Fi...")
            
            try:
                wlan.disconnect()      # IMPORTANT
            except:
                pass
            
            wlan.connect(WIFI_SSID, WIFI_PASSWORD)

            timeout = 15  # seconds
            start = time.time()
            while not wlan.isconnected():
                if time.time() - start > timeout:
                    print("Still not connected, retrying...")
                    break
                time.sleep(0.5)

        if wlan.isconnected():
            print("Connected to Wi-Fi, IP:", wlan.ifconfig()[0])
            led2.value(1)
            return True

        time.sleep(3)  # wait a bit before retrying



# === ADDED === JSON Config load/save functions
def load_config():
    global manual_mode, ARM_START_HOUR, ARM_END_HOUR
    try:
        with open(CONFIG_FILE, "r") as f:
            data = ujson.load(f)
        manual_mode = data.get("mode", "auto")
        ARM_START_HOUR = data.get("arm_start", ARM_START_HOUR)
        ARM_END_HOUR = data.get("arm_end", ARM_END_HOUR)
    except Exception:
        print("No config file found or corrupted. Creating default config.")
        save_config()

def save_config():
    data = {
        "mode": manual_mode,
        "arm_start": ARM_START_HOUR,
        "arm_end": ARM_END_HOUR
    }
    try:
        with open(CONFIG_FILE, "w") as f:
            ujson.dump(data, f)
    except Exception as e:
        print("Config save error:", e)

# === ADDED === Mark status to publish
def mark_status_update():
    global status_update_flag
    status_update_flag = True

# === ADDED === Publish current status
def publish_status(mqtt_client):
    global status_update_flag
    if status_update_flag:
        payload = ujson.dumps({
            "alarm_mode": manual_mode,
            "start_hour": ARM_START_HOUR,
            "end_hour": ARM_END_HOUR
        })
        try:
            mqtt_client.publish(f"{esp_id}/alarm/status", payload)
            print("Status published:", payload)
        except Exception as e:
            print("Failed to publish status:", e)
        status_update_flag = False



def mqtt_message_callback(topic, msg):
    global led25_status, led25_changed
    global manual_mode, ARM_START_HOUR, ARM_END_HOUR
    global status_update_flag
    global alert_sent, window_alert_sent
    global client
    
    
    topic_decoded = topic.decode('utf-8')
    
    # Try to interpret payload as integer; if fails, use string
    try:
        message_value = int(msg)
    except:
        message_value = msg.decode('utf-8').lower()
    
    print(f"Message received on topic {topic_decoded}: {message_value}")

    # === ADDED === Handle alarm mode
    if topic_decoded == f"{esp_id}/alarm_mode":
        cmd = str(message_value).lower()
        if cmd in ["arm", "on"]:
            manual_mode = "arm"
        elif cmd in ["disarm", "off"]:
            manual_mode = "disarm"
        elif cmd == "auto":
            manual_mode = "auto"
        else:
            print("Invalid alarm_mode command received:", cmd)
        mark_status_update()
        save_config()
        return

    # === ADDED === Handle arm_start
    if topic_decoded == f"{esp_id}/arm_start":
        try:
            new_hour = int(msg)
            if 0 <= new_hour <= 23:
                ARM_START_HOUR = new_hour
                save_config()
            else:
                print("Invalid arm_start value (out of range)")
        except:
            print("Invalid arm_start value (not a number)")
        mark_status_update()
        return

    # === ADDED === Handle arm_end
    if topic_decoded == f"{esp_id}/arm_end":
        try:
            new_hour = int(msg)
            if 0 <= new_hour <= 23:
                ARM_END_HOUR = new_hour
                save_config()
            else:
                print("Invalid arm_end value (out of range)")
        except:
            print("Invalid arm_end value (not a number)")
        mark_status_update()
        return

    # === Original led25 handling ===
    if topic_decoded == f"{esp_id}/led25":
        try:
            message_value_int = int(msg)
            led25.value(0 if message_value_int == 1 else 1)
            led25_changed = 1
            led25_status = message_value_int
        except ValueError:
            print(f"Invalid message on topic {topic_decoded}: {msg}")
        return



connect_to_wifi()



# Internet check
def check_server_connectivity():
    global thread_flag
    led2.value(0)

    gc.collect()

    retries = 3
    timeout = 7
    delay = 3

    for attempt in range(retries):
        try:
            s = socket.socket()
            s.settimeout(timeout)
            s.connect(("8.8.8.8", 53))
            s.close()
            print("Internet OK")
            led2.value(1)
            return True
        except Exception as e:
            print(f"No connectivity attempt {attempt+1}/{retries}: {e}")
            time.sleep(delay)

    print("No internet after retries. Resetting in 5 sec")
    thread_flag = False
    time.sleep(5)
    machine.reset()



# Monitor thread
def periodic_check():
    global thread_flag
    while thread_flag == True :
        if check_server_connectivity() == False :
            led2.value(0)
            wlan.disconnect()
            wlan.active(False)
            time.sleep(2)
            machine.reset()
        time.sleep(10)




# MQTT client class
class MQTTClientWithTimeout(MQTTClient):
    def connect(self, clean_session=True):
        addr = socket.getaddrinfo(self.server, self.port)[0][-1]
        s = socket.socket()
        s.settimeout(30)
        s.connect(addr)
        self.sock = s
        return super().connect(clean_session)



# === ADDED === ARMING FUNCTION
def is_system_armed():
    # === DEBUG ===
    print("DEBUG → Checking armed status")
    print("manual_mode:", manual_mode)
    print("ARM_START_HOUR:", ARM_START_HOUR)
    print("ARM_END_HOUR:", ARM_END_HOUR)

    # Get local time string from your existing function
    local_str = get_local_time_string()  # format "dd-mm-yyyy hh:mm:ss"
    hour = int(local_str[11:13])        # extract the hour
    print("Current local hour:", hour)

    # === MANUAL MODE OVERRIDE ===
    if manual_mode == "arm":
        print("Armed due to manual_mode == arm")
        return True
    if manual_mode == "disarm":
        print("Disarmed due to manual_mode == disarm")
        return False

    # === AUTO MODE: time-based ===
    if ARM_START_HOUR < ARM_END_HOUR:
        armed = ARM_START_HOUR <= hour < ARM_END_HOUR
    else:
        armed = (hour >= ARM_START_HOUR) or (hour < ARM_END_HOUR)

    print("Auto mode → Armed?", armed)
    return armed



'''
def is_system_armed():
    # === ADDED: MANUAL OVERRIDE ===
    if manual_mode == "arm":
        return True
    if manual_mode == "disarm":
        return False
    # else auto → original time-based logic
    t = utime.localtime()
    hour = t[3]

    # Time range does NOT cross midnight
    if ARM_START_HOUR < ARM_END_HOUR:
        return ARM_START_HOUR <= hour < ARM_END_HOUR

    # Time range crosses midnight (21 → 6)
    return (hour >= ARM_START_HOUR) or (hour < ARM_END_HOUR)
'''


def main():
    
    global led25_status
    global led25_changed
    global launch_flag
    global critical_level_window
    
    # === ADDED === load saved config at startup
    load_config()
    print("Config loaded:", manual_mode, ARM_START_HOUR, ARM_END_HOUR)
    
    check_server_connectivity()
    gc.collect()
    time.sleep(1)

    print("Connecting to MQTT broker...")
    
    for attempt in range(1,6):
        try:
            check_server_connectivity()
            
            ntptime.settime()
            currenttime = utime.localtime()
            print("Current local time:", get_local_time_string())

            
            gc.collect()
            
            client = MQTTClientWithTimeout(
                client_id=MQTT_ID,
                server=MQTT_BROKER,
                port=MQTT_PORT,
                user=MQTT_USER,
                password=MQTT_PASSWORD,
                keepalive=60,
                ssl=True,
                ssl_params={'server_hostname':'90b4626652fe44619a4ad5567ecb6480.s1.eu.hivemq.cloud'}
            )
            
            # send notification when disconnected (LWT: offline notification )
            #client.set_last_will("esp/notification", f"{esp_id} alarm offline", retain=False, qos=1)

            client.set_callback(mqtt_message_callback)
            client.connect()

            # send  notification when connected
            #client.publish("esp/notification", f"{esp_id} alarm online", retain=False)

            print("MQTT connected!")
            for y in range (1,3):
                led2.value(0)
                time.sleep(0.1)
                led2.value(1)
                time.sleep(0.3)
                
            break
            
        except Exception as e:
            print(f"MQTT connection failed: {type(e).__name__}, {e}")
            if attempt < 5:
                print("retrying...")
                time.sleep(5)
            else:
                print("reset in 5 sec")
                time.sleep(3)
                machine.reset()

    client.subscribe(f"{esp_id}/led25")
    # === ADDED === subscribe to new topics
    client.subscribe(f"{esp_id}/alarm_mode")
    client.subscribe(f"{esp_id}/arm_start")
    client.subscribe(f"{esp_id}/arm_end")
    
    print("Subscribed to:", f"{esp_id}/led25", f"{esp_id}/alarm_mode", f"{esp_id}/arm_start", f"{esp_id}/arm_end")
    
    # send notification when connected to broker , comment the next line to cancel sending notofication when connected
    #client.publish("esp/notification",f"{esp_id}/ Alarm Connected to Broker",retain=False)
    
    
    if launch_flag == True:
        _thread.start_new_thread(periodic_check, ())
    
    last_time = time.time()
    
    alert_sent = False
    alert_sent_time = 0
    critical_level=0
    
    window_alert_sent = False
    window_alert_sent_time = 0
     
    
    last_ping = time.time()
    
    while True:
        try:
            current_time = time.time()
            client.check_msg()
            wdt.feed()

            if current_time - last_ping >= 30:
                client.ping()
                print("Ping sent")
                last_ping = current_time
            
            # === DOOR SENSOR ===
            if button32.value() == 1:
                if critical_level == 0:
                    print("Button32 pressed (DOOR)")
                    critical_level = 1
                    time.sleep(0.05)
            else:
                if critical_level == 1:
                    print("Button32 released (DOOR)")
                    critical_level = 0


            # === ADDED === WINDOW SENSOR ===
            if button33.value() == 1:
                if critical_level_window == 0:
                    print("Button33 pressed (WINDOW)")
                    critical_level_window = 1
                    time.sleep(0.05)
            else:
                if critical_level_window == 1:
                    print("Button33 released (WINDOW)")
                    critical_level_window = 0


            # LED output
            if led25_changed == 1:
                client.publish(f"{esp_id}/rled25", str(led25_status),retain=True)
                time_now = get_local_time_string()
                print ("OUTPUT Command")
                led25_changed = 0

            # === ADDED === Publish status if flagged
            publish_status(client)
            
            # === DOOR ALERT LOGIC WITH ARMING ===
            if critical_level == 1 and not alert_sent:
                if is_system_armed():
                    client.publish("esp/notification",f"{esp_id}/ Clinic Door Open",retain=False)
                    alert_sent = True
                    alert_sent_time = time.time()
                else:
                    print("Door opened but system DISARMED")
            
            elif critical_level == 0 and alert_sent:
                if time.time() - alert_sent_time > alert_min_interval:
                    print("Door restored, alert re-armed")
                    alert_sent = False


            #  WINDOW ALERT LOGIC WITH ARMING 
            if critical_level_window == 1 and not window_alert_sent:
                if is_system_armed():
                    client.publish("esp/notification", f"{esp_id}/ Clinic Window Open", retain=False)
                    window_alert_sent = True
                    window_alert_sent_time = time.time()
                else:
                    print("Window opened but system DISARMED")

            elif critical_level_window == 0 and window_alert_sent:
                if time.time() - window_alert_sent_time > window_alert_min_interval:
                    print("Window restored, alert re-armed")
                    window_alert_sent = False


            wdt.feed()
            time.sleep(1)
            
        except KeyboardInterrupt:
            print("Disconnecting...")
            led2.value(0)
            client.disconnect()
            print("Disconnected.")
        except OSError as e:
            global launch_flag
            print(f"Connection lost: {e}")
            led2.value(0)
            
            try:
                # send notification when disconnected
                #client.publish("esp/notification", f"{esp_id} alarm offline", retain=False)
                client.disconnect()
            except Exception:
                pass    
            
            time.sleep(5)
            try:
                client.connect()
                print("Reconnected to mqtt")
                client.subscribe(f"{esp_id}/led25")
                # send notification when connected
                #client.publish("esp/notification", f"{esp_id} alarm online", retain=False)
                print("Resubscribed + online published")
            except OSError as e:
                print(f"Reconnect failed: {e}")
                time.sleep(5)
            launch_flag = False
            print("Reconnecting...")
            time.sleep(3)
            continue



if __name__ == "__main__":
    main()
