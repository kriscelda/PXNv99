#!/usr/bin/env python3
"""
PXN V99 Telemetry Dashboard + pigpio Stabilized SG90 Servo
--------------------------------------------------
Optimized for hardware-timed PWM on GPIO 12 to eliminate jitter.
Wiring: SG90 Orange (Signal) -> GPIO 12, Red -> 5V, Brown -> GND
"""

import evdev
from evdev import ecodes
import asyncio
import sys
import pigpio  # Replaced gpiozero
from time import sleep

# --- CONFIGURATION ---
MAX_DEGREES = 450.0
WHEEL_DEVICE_NAME = "PXN PXN-V99"
GEAR_DEVICE_NAME  = "LiteStar"

# --- SERVO CONFIGURATION (pigpio) ---
SERVO_PIN = 12
pi = pigpio.pi()

# Standard SG90 Pulse Widths in microseconds
MIN_PULSE = 500   # Usually 0 degrees
MID_PULSE = 1500  # Usually 90 degrees
MAX_PULSE = 2500  # Usually 180 degrees

if not pi.connected:
    print("CRITICAL: Could not connect to pigpiod. Run 'sudo pigpiod' first.")
    sys.exit(1)

# --- SMOOTHING PARAMETERS ---
DEADZONE = 0.5 
UPDATE_INTERVAL = 0.02 # 50Hz update for even smoother tracking

# Pedal axis mappings
AXIS_THROTTLE = ecodes.ABS_Z
AXIS_BRAKE    = ecodes.ABS_RZ
AXIS_CLUTCH   = ecodes.ABS_THROTTLE

GEAR_BUTTONS = {
    288: "Gear 1", 289: "Gear 2", 290: "Gear 3",
    291: "Gear 4", 292: "Gear 5", 293: "Reverse",
}

# --- SHARED STATE ---
state = {
    "steering_deg":    0.0,
    "gear":            "Neutral",
    "throttle":        0,
    "brake":           0,
    "clutch":          0,
    "wheel_connected": False,
    "gear_connected":  False,
    "last_servo_deg":  0.0,
    "error_msg":       "",
}

# --- ANSI COLORS ---
RED, GREEN, CYAN, YELLOW, GRAY = "\033[91m", "\033[92m", "\033[96m", "\033[93m", "\033[90m"
BOLD, RESET = "\033[1m", "\033[0m"

# --- HELPERS ---
def normalize_to_degrees(value, min_val, max_val):
    if max_val == min_val: return 0.0
    return round(((value - min_val) / (max_val - min_val) * 2 - 1) * MAX_DEGREES, 1)

def normalize_percent(value, min_val, max_val):
    if max_val == min_val: return 0
    return int((value - min_val) / (max_val - min_val) * 100)

def build_steering_bar(degrees):
    bar_len = 36
    pos = max(0, min(bar_len, int((degrees + MAX_DEGREES) / (2 * MAX_DEGREES) * bar_len)))
    return f"{CYAN}L {GRAY}[{RESET}{'═' * pos}🏎️  {'═' * (bar_len - pos)}{GRAY}]{CYAN} R{RESET}"

def build_pedal_bar(percent, color):
    bar_len = 16
    filled = int(percent / 100 * bar_len)
    return f"{color}{'█' * filled}{GRAY}{'░' * (bar_len - filled)}{RESET} {percent:>3}%"

def find_device(target_name, exact_match=False):
    try:
        for path in evdev.list_devices():
            dev = evdev.InputDevice(path)
            if exact_match and dev.name == target_name: return dev
            if not exact_match and target_name.lower() in dev.name.lower(): return dev
    except: pass
    return None

# --- ASYNC TASKS ---
async def update_servo_task():
    """Maps wheel angle to pulse width using pigpio hardware timing"""
    while True:
        current_deg = state["steering_deg"]

        # Deadzone check
        if abs(current_deg - state.get("last_servo_deg", 0.0)) < DEADZONE:
            await asyncio.sleep(UPDATE_INTERVAL)
            continue

        state["last_servo_deg"] = current_deg

        # Calculate ratio (-1.0 to 1.0) based on max wheel lock
        ratio = current_deg / MAX_DEGREES
        
        # Invert direction as requested and map to pulse width
        # formula: Midpoint + (Inverted Ratio * Pulse Range / 2)
        pulse = MID_PULSE + (-ratio * (MAX_PULSE - MIN_PULSE) / 2)
        
        # Clamp pulse width for safety
        pulse = max(MIN_PULSE, min(MAX_PULSE, pulse))

        # Send to hardware
        pi.set_servo_pulsewidth(SERVO_PIN, pulse)

        await asyncio.sleep(UPDATE_INTERVAL)

async def read_steering_and_pedals():
    device = find_device(WHEEL_DEVICE_NAME, exact_match=True)
    if not device:
        state["error_msg"] = f"{YELLOW}⚠️  Wheel '{WHEEL_DEVICE_NAME}' not found.{RESET}"
        return

    state["wheel_connected"] = True
    abs_info = dict(device.capabilities().get(ecodes.EV_ABS, []))

    try:
        async for event in device.async_read_loop():
            if event.type != ecodes.EV_ABS: continue
            info = abs_info.get(event.code)
            if not info: continue
            
            if event.code == ecodes.ABS_X:
                state["steering_deg"] = normalize_to_degrees(event.value, info.min, info.max)
            elif event.code == AXIS_THROTTLE:
                state["throttle"] = normalize_percent(event.value, info.min, info.max)
            elif event.code == AXIS_BRAKE:
                state["brake"] = normalize_percent(event.value, info.min, info.max)
            elif event.code == AXIS_CLUTCH:
                state["clutch"] = normalize_percent(event.value, info.min, info.max)
    except OSError:
        state["wheel_connected"] = False

async def read_gear():
    device = find_device(GEAR_DEVICE_NAME, exact_match=False)
    if not device: return
    state["gear_connected"] = True
    try:
        async for event in device.async_read_loop():
            if event.type != ecodes.EV_KEY: continue
            if event.value in (1, 2) and event.code in GEAR_BUTTONS:
                state["gear"] = GEAR_BUTTONS[event.code]
            elif event.value == 0:
                state["gear"] = "Neutral"
    except OSError:
        state["gear_connected"] = False

async def display_dashboard():
    sys.stdout.write("\033[2J")
    while True:
        sys.stdout.write("\033[H")
        w_status = f"{BOLD}{(GREEN + 'ONLINE ') if state['wheel_connected'] else (RED + 'OFFLINE')}{RESET}"
        g_status = f"{BOLD}{(GREEN + 'ONLINE ') if state['gear_connected']  else (RED + 'OFFLINE')}{RESET}"

        dashboard = f"""
{GRAY}╔══════════════════════════════════════════════════════════════════════════════╗{RESET}
{GRAY}║{RESET}                 🏎️  {BOLD}PXN V99 TELEMETRY DASH + PIGPIO{RESET}                 {GRAY}║{RESET}
{GRAY}╠══════════════════════════════════════════════════════════════════════════════╣{RESET}
{GRAY}║{RESET}    🎡 {BOLD}WHEEL{RESET}                🕹️  {BOLD}GEAR{RESET}                🦶 {BOLD}PEDALS{RESET}               {GRAY}║{RESET}
{GRAY}║{RESET}    Status : {w_status}         Status : {g_status}     {GREEN}Gas     :{RESET} {build_pedal_bar(state['throttle'], GREEN)}  {GRAY}║{RESET}
{GRAY}║{RESET}    Angle   : {state['steering_deg']:+8.1f}°      Gear     : {CYAN}{state['gear']:<9}{RESET}  {RED}Brake :{RESET} {build_pedal_bar(state['brake'], RED)}  {GRAY}║{RESET}
{GRAY}║{RESET}                                                  {CYAN}Clutch:{RESET} {build_pedal_bar(state['clutch'], CYAN)}  {GRAY}║{RESET}
{GRAY}║{RESET}         {build_steering_bar(state['steering_deg'])}                 {GRAY}║{RESET}
{GRAY}╚══════════════════════════════════════════════════════════════════════════════╝{RESET}
{state['error_msg']}
🛑 Press {BOLD}Ctrl+C{RESET} to exit..."""
        sys.stdout.write(dashboard)
        sys.stdout.flush()
        await asyncio.sleep(0.05)

async def main():
    # Center servo on start
    pi.set_servo_pulsewidth(SERVO_PIN, MID_PULSE)
    await asyncio.sleep(0.5)
    
    try:
        await asyncio.gather(
            read_steering_and_pedals(),
            read_gear(),
            display_dashboard(),
            update_servo_task(),
        )
    finally:
        pi.set_servo_pulsewidth(SERVO_PIN, 0) # Detach equivalent
        pi.stop()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.stdout.write("\033[2J\033[H")
        print(f"{GREEN}🏁 Dashboard stopped. Hardware PWM released.{RESET}")