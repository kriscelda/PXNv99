#!/usr/bin/env python3
import evdev
from evdev import ecodes
import asyncio
import sys
import json
import websockets

# --- CONFIGURATION ---
ESP32_IP = "192.168.100.88" #"192.168.89.248"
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
    "gps": {"lat": 0.0, "lng": 0.0, "kmh": 0.0} # New GPS State
}

def normalize_to_degrees(v, mi, ma):
    return round(((v - mi) / (ma - mi) * 2 - 1) * MAX_DEGREES, 1)

def normalize_percent(v, mi, ma):
    return int((v - mi) / (ma - mi) * 100)

def setup_force_feedback(dev):
    """Setup light force feedback assist for easier steering control"""
    try:
        # Check if device supports force feedback
        if not hasattr(dev, 'ff_upload'):
            return None
        
        # Create a light spring effect for assist - helps return to center with minimal resistance
        spring = evdev.ff.Spring(
            envelope=evdev.ff.Envelope(attack_level=0, fade_level=0, attack_length=0, fade_length=0),
            left_saturation=100,   # Light saturation
            left_coeff=50,         # Very light coefficient for minimal spring effect
            right_saturation=100,
            right_coeff=50,
            deadband=0
        )
        
        effect_id = dev.ff_upload(spring)
        dev.ff_play(effect_id)
        print("Force feedback assist enabled (light spring effect)")
        return effect_id
    except Exception as e:
        print(f"Force feedback assist setup: {e}")
        return None

async def websocket_receive_task():
    """Receives GPS telemetry from ESP32"""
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
                connection_status["success_count"] += 1
            except:
                connection_status["connected"] = False
                connection_status["fail_count"] += 1
        await asyncio.sleep(0.05)

async def display_dashboard():
    while True:
        status = "ONLINE" if connection_status["connected"] else "OFFLINE"
        gps_info = f"LAT: {state['gps']['lat']:.4f} | LNG: {state['gps']['lng']:.4f} | SPD: {state['gps']['kmh']}km/h"
        
        out = (f"STR: {state['steering_deg']:>5}° | GAS: {state['throttle']:>3}% | BRAKE: {state['brake']:>3}% | "
               f"GEAR: {state['gear']:<5} | {gps_info} | WS: {status}")
        
        # \r moves to start of line, \033[K clears the line from cursor to end
        sys.stdout.write(f"\r{out}\033[K")
        sys.stdout.flush()
        await asyncio.sleep(0.1)

async def read_steering_and_pedals():
    dev = next((evdev.InputDevice(p) for p in evdev.list_devices() if evdev.InputDevice(p).name == WHEEL_DEVICE_NAME), None)
    if not dev: return
    
    # Setup minimal force feedback to reduce opposition
    setup_force_feedback(dev)
    
    abs_info = dict(dev.capabilities().get(ecodes.EV_ABS, []))
    async for event in dev.async_read_loop():
        if event.type == ecodes.EV_ABS and event.code in abs_info:
            info = abs_info[event.code]
            if event.code == ecodes.ABS_X: state["steering_deg"] = normalize_to_degrees(event.value, info.min, info.max)
            elif event.code == ecodes.ABS_Z: state["throttle"] = normalize_percent(event.value, info.min, info.max)
            elif event.code == ecodes.ABS_RZ: state["brake"] = normalize_percent(event.value, info.min, info.max)
            elif event.code == ecodes.ABS_THROTTLE: state["clutch"] = normalize_percent(event.value, info.min, info.max)

async def read_gear():
    dev = next((evdev.InputDevice(p) for p in evdev.list_devices() if GEAR_DEVICE_NAME.lower() in evdev.InputDevice(p).name.lower()), None)
    if not dev: return
    btns = {288: "G1", 289: "G2", 290: "G3", 291: "G4", 292: "G5", 293: "REV"}
    async for event in dev.async_read_loop():
        if event.type == ecodes.EV_KEY:
            state["gear"] = btns.get(event.code, "Neutral") if event.value > 0 else "Neutral"

async def main():
    global websocket
    uri = f"ws://{ESP32_IP}:81"
    try:
        websocket = await websockets.connect(uri)
    except Exception as e:
        print(f"Connection failed: {e}")
        return
    
    await asyncio.gather(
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
        print("\nStopped.")
