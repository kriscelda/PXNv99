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
WHEEL_DEVICE_NAME = "PXN PXN-V99"
GEAR_DEVICE_NAME  = "LiteStar"

websocket = None
connection_status = {"connected": False, "success_count": 0, "fail_count": 0}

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

async def manual_control_override():
    """Allows manual JSON input to override car state during testing"""
    # Use sys.stderr to print instructions so they don't get cleared by the dashboard
    sys.stderr.write("\n[TEST MODE] Enter JSON to control car (e.g. {\"throttle\": 50}):\n")
    loop = asyncio.get_event_loop()
    while True:
        # Read from terminal without blocking the websocket
        user_input = await loop.run_in_executor(None, sys.stdin.readline)
        if user_input.strip():
            try:
                data = json.loads(user_input)
                state.update(data)
            except Exception as e:
                sys.stderr.write(f"Input Error: {e}\n")

async def websocket_receive_task():
    global websocket
    while True:
        if websocket:
            try:
                message = await websocket.recv()
                data = json.loads(message)
                state["gps"].update(data)
            except:
                await asyncio.sleep(0.1)
        await asyncio.sleep(0.01)

async def websocket_transmit_task():
    global websocket
    while True:
        if websocket:
            # Map degrees to 0-180 for ESP32
            steer_val = int((state["steering_deg"] + MAX_DEGREES) * (180 / (MAX_DEGREES * 2)))
            direction = 1 if state["gear"] == "G3" else 2 if state["gear"] == "G4" else 0
            
            data = {
                "steer": steer_val,
                "speed": state["throttle"],
                "brake": state["brake"],
                "dir": direction,
                "button": state["clutch"]
            }
            try:
                await websocket.send(json.dumps(data))
                connection_status["connected"] = True
            except:
                connection_status["connected"] = False
        await asyncio.sleep(0.05)

async def display_dashboard():
    while True:
        status = "ONLINE" if connection_status["connected"] else "OFFLINE"
        gps = f"LAT: {state['gps']['lat']:.4f} | LNG: {state['gps']['lng']:.4f} | SPD: {state['gps']['kmh']}"
        out = (f"STR: {state['steering_deg']:>5}° | GAS: {state['throttle']:>3}% | BRAKE: {state['brake']:>3}% | "
               f"GEAR: {state['gear']:<5} | {gps} | WS: {status}")
        
        # \r keeps it on one line. \033[K clears trailing characters.
        sys.stdout.write(f"\r{out}\033[K")
        sys.stdout.flush()
        await asyncio.sleep(0.1)

# --- HARDWARE LISTENERS (Commented out for Manual Test) ---
# async def read_steering_and_pedals():
#     dev = next((evdev.InputDevice(p) for p in evdev.list_devices() if evdev.InputDevice(p).name == WHEEL_DEVICE_NAME), None)
#     if not dev: return
#     abs_info = dict(dev.capabilities().get(ecodes.EV_ABS, []))
#     async for event in dev.async_read_loop():
#         if event.type == ecodes.EV_ABS and event.code in abs_info:
#             info = abs_info[event.code]
#             if event.code == ecodes.ABS_X: state["steering_deg"] = normalize_to_degrees(event.value, info.min, info.max)
#             elif event.code == ecodes.ABS_Z: state["throttle"] = normalize_percent(event.value, info.min, info.max)
#             elif event.code == ecodes.ABS_RZ: state["brake"] = normalize_percent(event.value, info.min, info.max)

async def main():
    global websocket
    uri = f"ws://{ESP32_IP}:81"
    try:
        websocket = await websockets.connect(uri)
    except Exception as e:
        print(f"Connection failed: {e}")
        return
    
    await asyncio.gather(
        # read_steering_and_pedals(),  <-- Disabled for manual override test
        # read_gear(),                 <-- Disabled for manual override test
        display_dashboard(), 
        websocket_transmit_task(),
        websocket_receive_task(),
        manual_control_override()    # <-- Enabled for manual override test
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")