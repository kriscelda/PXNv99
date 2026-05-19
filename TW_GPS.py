#!/usr/bin/env python3
import evdev
from evdev import ecodes
import asyncio
import sys
import json
import websockets

# --- CONFIGURATION ---
ESP32_IP = "192.168.89.248"
MAX_DEGREES = 450.0
WHEEL_DEVICE_NAME = "Logitech G923 Racing Wheel for PlayStation 4 and PC"
GEAR_DEVICE_NAME  = "LiteStar"

websocket = None
connection_status = {"connected": False, "success_count": 0, "fail_count": 0, "retrying": True}
last_sent_state = {} # To prevent flooding identical data

state = {
    "steering_deg": 0.0,
    "gear": "Neutral",
    "throttle": 0,
    "brake": 0,
    "clutch": 0,
    "gps": {"lat": 0.0, "lng": 0.0, "kmh": 0.0}
}

def normalize_to_degrees(v, mi, ma):
    return round(((v - mi) / (ma - mi) * 2 - 1) * MAX_DEGREES, 1)

def normalize_percent(v, mi, ma):
    return int((v - mi) / (ma - mi) * 100)

async def connection_manager():
    global websocket
    uri = f"ws://{ESP32_IP}:81"
    while True:
        try:
            async with websockets.connect(uri, ping_interval=5, ping_timeout=10) as ws:
                websocket = ws
                connection_status["connected"] = True
                print("\n[WS] Connected to ESP32")
                await ws.wait_closed()
        except Exception as e:
            connection_status["connected"] = False
            websocket = None
            await asyncio.sleep(1)

async def websocket_transmit_task():
    global websocket, last_sent_state
    while True:
        if websocket and connection_status["connected"]:
            try:
                # Convert steering to 0-180 for Servo
                steer_val = int((state["steering_deg"] + MAX_DEGREES) * (180 / (MAX_DEGREES * 2)))
                direction = 1 if state["gear"] == "G3" else 2 if state["gear"] == "G4" else 0
                
                current_packet = {
                    "steer": steer_val,
                    "speed": state["throttle"],
                    "brake": state["brake"],
                    "dir": direction,
                    "button": 1 if state["clutch"] > 50 else 0
                }

                # Only transmit if the values have actually changed
                if current_packet != last_sent_state:
                    await websocket.send(json.dumps(current_packet))
                    last_sent_state = current_packet.copy()
                    connection_status["success_count"] += 1

            except Exception:
                connection_status["connected"] = False

        await asyncio.sleep(0.02) # 50Hz polling for responsiveness

# --------------- DASHBOARD ----------------
async def display_dashboard():
    while True:
        status = "ONLINE" if connection_status["connected"] else "OFFLINE"
        gps_info = f"LAT: {state['gps']['lat']:.4f} | LNG: {state['gps']['lng']:.4f} | SPD: {state['gps']['kmh']}km/h"
        
        out = (f"STR: {state['steering_deg']:>5}° | GAS: {state['throttle']:>3}% | "
               f"BRAKE: {state['brake']:>3}% | GEAR: {state['gear']:<5} | "
               f"{gps_info} | WS: {status} "
               f"(OK:{connection_status['success_count']} FAIL:{connection_status['fail_count']})")
        
        sys.stdout.write(f"\r{out}\033[K")
        sys.stdout.flush()
        await asyncio.sleep(0.1)

# --------------- STEERING + PEDALS ----------------
async def read_steering_and_pedals():
    print("[INFO] Available input devices:")
    for p in evdev.list_devices():
        dev = evdev.InputDevice(p)
        print(f"  {dev.name} ({dev.path})")
    
    dev = next(
        (evdev.InputDevice(p) for p in evdev.list_devices()
         if WHEEL_DEVICE_NAME.lower() in evdev.InputDevice(p).name.lower()),
        None
    )
    
    if not dev:
        print("Wheel not found!")
        return
    
    print(f"[INFO] Connected to: {dev.name} ({dev.path})")
    
    caps = dev.capabilities().get(ecodes.EV_ABS, [])
    abs_info = {code: info for code, info in caps}
    
    AXIS_STEER = ecodes.ABS_X
    AXIS_THROTTLE = ecodes.ABS_Z
    AXIS_BRAKE = ecodes.ABS_RZ
    AXIS_CLUTCH = ecodes.ABS_Y
    
    steer_min, steer_max = abs_info[AXIS_STEER].min, abs_info[AXIS_STEER].max
    thr_min, thr_max = abs_info[AXIS_THROTTLE].min, abs_info[AXIS_THROTTLE].max
    brk_min, brk_max = abs_info[AXIS_BRAKE].min, abs_info[AXIS_BRAKE].max
    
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
                state["brake"] = normalize_percent(event.value, brk_max, brk_min)
            
            elif event.code == AXIS_CLUTCH:
                state["clutch"] = normalize_percent(event.value, cl_min, cl_max)

# --------------- GEAR ----------------
async def read_gear():
    dev = next(
        (evdev.InputDevice(p) for p in evdev.list_devices()
         if GEAR_DEVICE_NAME.lower() in evdev.InputDevice(p).name.lower()),
        None
    )
    
    if not dev:
        print("Gear shifter not found!")
        return
    
    print(f"[INFO] Connected to gear: {dev.name} ({dev.path})")
    
    btns = {288: "G1", 289: "G2", 290: "G3", 291: "G4", 292: "G5", 293: "REV"}
    
    async for event in dev.async_read_loop():
        if event.type == ecodes.EV_KEY:
            state["gear"] = btns.get(event.code, "Neutral") if event.value > 0 else "Neutral"

async def main():
    await asyncio.gather(
        connection_manager(),
        read_steering_and_pedals(),
        read_gear(),
        display_dashboard(),
        websocket_transmit_task()
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")