
#!/usr/bin/env python3
import evdev
from evdev import ecodes
import asyncio
import sys
import json
import websockets


# --- WEBSOCKET CONFIGURATION ---
ESP32_IP = "192.168.100.88" 
#"192.168.88.213"  # Replace with your ESP32's IP address
websocket = None
connection_status = {"connected": False, "success_count": 0, "fail_count": 0}


# --- PXN V99 CONFIGURATION ---
MAX_DEGREES = 450.0
WHEEL_DEVICE_NAME = "PXN PXN-V99"
GEAR_DEVICE_NAME  = "LiteStar"


state = {
    "steering_deg": 0.0,
    "gear": "Neutral",
    "throttle": 0,
    "brake": 0,
    "clutch": 0,
}


# --- HELPERS ---
def normalize_to_degrees(v, mi, ma):
    return round(((v - mi) / (ma - mi) * 2 - 1) * MAX_DEGREES, 1)


def normalize_percent(v, mi, ma):
    return int((v - mi) / (ma - mi) * 100)


def setup_force_feedback(dev):
    """Setup assistive force feedback for easier steering control"""
    try:
        # Check if device supports force feedback
        if not hasattr(dev, 'ff_upload'):
            return None
        
        # Create assistive spring effect for better steering control - stronger centering assistance
        spring = evdev.ff.Spring(
            envelope=evdev.ff.Envelope(attack_level=0, fade_level=0, attack_length=40, fade_length=20),
            left_saturation=100,   # Moderate saturation for good assistance
            left_coeff=50,         # Moderate coefficient for helpful centering force
            right_saturation=100,
            right_coeff=50,
            deadband=0
        )
        
        effect_id = dev.ff_upload(spring)
        dev.ff_play(effect_id)
        print("Force feedback assist enabled (assistive spring effect)")
        return effect_id
    except Exception as e:
        print(f"Force feedback assist setup: {e}")
        return None


# --- ASYNC TASKS ---


async def websocket_transmit_task():
    """Sends data via WebSocket to ESP32"""
    global websocket
    while True:
        if websocket:
            # Map steering to 0-180 for Servo
            steer_val = int((state["steering_deg"] + MAX_DEGREES) * (180 / (MAX_DEGREES * 2)))
           
            # G3=Forward(1), G4=Reverse(2), Neutral=0
            direction = 0
            if state["gear"] == "G3": direction = 1
            elif state["gear"] == "G4": direction = 2
           
            # Prepare JSON data
            data = {
                "steer": steer_val,
                "speed": state["throttle"],
                "brake": state["brake"],
                "dir": direction,
                "button": state["clutch"]  # Using clutch as button for LED
            }
           
            try:
                await websocket.send(json.dumps(data))
                connection_status["connected"] = True
                connection_status["success_count"] += 1
            except Exception as e:
                connection_status["connected"] = False
                connection_status["fail_count"] += 1
                print(f"WebSocket send error: {e}")
                websocket = None  # Set to None to trigger reconnection
        else:
            connection_status["connected"] = False
            connection_status["fail_count"] += 1
       
        await asyncio.sleep(0.05)


async def reconnect_task():
    """Attempts to reconnect WebSocket if disconnected"""
    global websocket
    uri = f"ws://{ESP32_IP}:81"
    while True:
        if websocket is None:
            try:
                websocket = await websockets.connect(uri)
                print(f"Connected/Reconnected to WebSocket at {uri}")
            except Exception as e:
                print(f"WebSocket connection failed: {e}")
                await asyncio.sleep(5)  # Wait before retrying
        await asyncio.sleep(1)  # Check every second


async def display_dashboard():
    """Prints steering data and WebSocket connection health"""
    while True:
        status_msg = "ONLINE" if connection_status["connected"] else "OFFLINE"
       
        out = (f"STR: {state['steering_deg']:>5}° | GAS: {state['throttle']:>3}% | BRAKE: {state['brake']:>3}% | "
               f"GEAR: {state['gear']:<5} | WS: {status_msg} "
               f"(S:{connection_status['success_count']} F:{connection_status['fail_count']})")
       
        sys.stdout.write(f"\r{out}")
        sys.stdout.flush()
        await asyncio.sleep(0.1)


async def read_steering_and_pedals():
    dev = next((evdev.InputDevice(p) for p in evdev.list_devices() if evdev.InputDevice(p).name == WHEEL_DEVICE_NAME), None)
    if dev:
        # Setup assistive force feedback for easier steering control
        setup_force_feedback(dev)
    if not dev: return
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
    print("Transmitter Active...")
    try:
        await asyncio.gather(read_steering_and_pedals(), read_gear(), display_dashboard(), websocket_transmit_task(), reconnect_task())
    finally:
        if websocket:
            await websocket.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")


