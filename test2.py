#!/usr/bin/env python3
import evdev
from evdev import ecodes
import asyncio
import sys
import json
import websockets


# --- CONFIGURATION ---
ESP32_IP = "192.168.130.184"
MAX_DEGREES = 450.0
WHEEL_DEVICE_NAME = "Logitech G923 Racing Wheel for PlayStation 4 and PC"
GEAR_DEVICE_NAME  = "G923"
websocket = None
connection_status = {"connected": False, "success_count": 0, "fail_count": 0, "retrying": True}

state = {
    "steering_deg": 0.0,
    "gear": "Neutral",
    "throttle": 0,
    "brake": 0,
    "clutch": 0,
    "gps": {"lat": 0.0, "lng": 0.0, "kmh": 0.0}
}

# ---------------- NORMALIZATION ----------------
def normalize_to_degrees(v, mi, ma):
    return round(((v - mi) / (ma - mi) * 2 - 1) * MAX_DEGREES, 1)

def normalize_percent(v, mi, ma):
    return int((v - mi) / (ma - mi) * 100)

# ---------------- CONNECTION MANAGER ----------------
async def connection_manager():
    global websocket
    uri = f"ws://{ESP32_IP}:81"
    

    while True:
        try:
            # Attempt connection with shorter timeouts to detect drops faster
            async with websockets.connect(
                uri,
                ping_interval=2, 
                ping_timeout=2,
                close_timeout=1
            ) as ws:
                websocket = ws
                connection_status["connected"] = True
                connection_status["retrying"] = True
                print(f"\n[WS] Connected to {ESP32_IP}")

                # This keeps the 'async with' block open until the connection drops
                await ws.wait_closed()

        except Exception as e:
            # Clear socket state on failure
            websocket = None
            connection_status["connected"] = False
            # This loop will run forever, retrying every 2 seconds
            sys.stdout.write(f"\r[WS] Connection lost ({e}). Retrying... \033[K")
            sys.stdout.flush()
            await asyncio.sleep(2)

# ---------------- RECEIVE ----------------
async def websocket_receive_task():
    global websocket
    while True:
        if websocket and connection_status["connected"]:
            try:
                # Increase timeout slightly for GPS stability
                message = await asyncio.wait_for(websocket.recv(), timeout=2.0)
                data = json.loads(message)
                
                # Check if the keys exist before updating
                if "lat" in data:
                    state["gps"].update(data)
                    # Uncomment to verify receipt in your terminal
                    # print(f"Received GPS: {data}") 
            except Exception as e:
                pass
        await asyncio.sleep(0.01)

# ---------------- TRANSMIT ----------------
async def websocket_transmit_task():
    global websocket
    while True:
        if websocket and connection_status["connected"]:
            try:
                # Steering normalization to 0-180 for the Servo
                steer_val = int((state["steering_deg"] + MAX_DEGREES) * (180 / (MAX_DEGREES * 2)))
                
                # Gear logic
                direction = 1 if state["gear"] == "G3" else 2 if state["gear"] == "G4" else 0

                data = {
                    "steer": steer_val,
                    "speed": state["throttle"],
                    "brake": state["brake"],
                    "dir": direction,
                    "button": state["clutch"]
                }

                await websocket.send(json.dumps(data))
                connection_status["success_count"] += 1
            except Exception:
                connection_status["fail_count"] += 1
                connection_status["connected"] = False
        await asyncio.sleep(0.05) # 20Hz update rate

# ---------------- DASHBOARD ----------------
async def display_dashboard():
    while True:
        status = "\033[92mONLINE\033[0m" if connection_status["connected"] else "\033[91mOFFLINE\033[0m"
        
        gps_info = f"LAT: {state['gps']['lat']:.4f} | LNG: {state['gps']['lng']:.4f} | SPD: {state['gps']['kmh']}km/h"

        out = (f"STR: {state['steering_deg']:>5}° | GAS: {state['throttle']:>3}% | "
               f"BRAKE: {state['brake']:>3}% | GEAR: {state['gear']:<5} | "
               f"{gps_info} | WS: {status} "
               f"(OK:{connection_status['success_count']} FAIL:{connection_status['fail_count']})")

        sys.stdout.write(f"\r{out}\033[K")
        sys.stdout.flush()
        await asyncio.sleep(0.1)

# ---------------- STEERING + PEDALS ----------------
async def read_steering_and_pedals():
    dev = next(
        (evdev.InputDevice(p) for p in evdev.list_devices()
         if WHEEL_DEVICE_NAME.lower() in evdev.InputDevice(p).name.lower()),
        None
    )

    if not dev:
        print(f"\n[ERROR] {WHEEL_DEVICE_NAME} not found!")
        return

    caps = dev.capabilities().get(ecodes.EV_ABS, [])
    abs_info = {code: info for code, info in caps}

    AXIS_STEER = ecodes.ABS_X
    AXIS_THROTTLE = ecodes.ABS_Z
    AXIS_BRAKE = ecodes.ABS_RZ
    AXIS_CLUTCH = ecodes.ABS_Y

    steer_min, steer_max = abs_info[AXIS_STEER].min, abs_info[AXIS_STEER].max
    thr_min, thr_max = abs_info[AXIS_THROTTLE].min, abs_info[AXIS_THROTTLE].max
    brk_min, brk_max = abs_info[AXIS_BRAKE].max, abs_info[AXIS_BRAKE].min


    cl_min, cl_max = (0, 255)
    if AXIS_CLUTCH in abs_info:
        cl_min, cl_max = abs_info[AXIS_CLUTCH].min, abs_info[AXIS_CLUTCH].max

    async for event in dev.async_read_loop():
        if event.type == ecodes.EV_ABS:
            if event.code == AXIS_STEER:
                state["steering_deg"] = normalize_to_degrees(event.value, steer_min, steer_max)
            elif event.code == AXIS_THROTTLE:
                state["throttle"] = normalize_percent(event.value, thr_max, thr_min)
            elif event.code == AXIS_BRAKE:
                state["brake"] = normalize_percent(event.value, brk_min, brk_max)
            elif event.code == AXIS_CLUTCH:
                state["clutch"] = normalize_percent(event.value, cl_min, cl_max)

# ---------------- GEAR ----------------
async def read_gear():
    dev = next(
        (evdev.InputDevice(p) for p in evdev.list_devices()
         if GEAR_DEVICE_NAME.lower() in evdev.InputDevice(p).name.lower()),
        None
    )

    if not dev:
        print(f"\n[ERROR] {GEAR_DEVICE_NAME} not found!")
        return

    btns = {300: "G1", 301: "G2", 302: "G3", 303: "G4", 704: "G5", 705: "G6", 706: "REV"}

    async for event in dev.async_read_loop():
        if event.type == ecodes.EV_KEY:
            state["gear"] = btns.get(event.code, "Neutral") if event.value > 0 else "Neutral"

# ---------------- MAIN ----------------
async def main():
    print("[INFO] Starting Controller Service...")
    await asyncio.gather(
        connection_manager(),
        read_steering_and_pedals(),
        read_gear(),
        display_dashboard(),
        websocket_transmit_task(),
        websocket_receive_task()
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[INFO] Stopped by user.")