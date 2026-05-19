import time
import RPi.GPIO as GPIO
from pyrf24 import RF24, RF24_PA_LOW

# --- 1. PIN CONFIGURATION ---
# Using BCM numbering
BTN_LED = 17    # Physical Pin 11
BTN_BUZZER = 27 # Physical Pin 13

GPIO.setmode(GPIO.BCM)
GPIO.setup(BTN_LED, GPIO.IN, pull_up_down=GPIO.PUD_UP)
GPIO.setup(BTN_BUZZER, GPIO.IN, pull_up_down=GPIO.PUD_UP)

# --- 2. NRF24L01 SETUP ---
# CE = 25, CSN = 0 (Internal index for /dev/spidev0.0)
radio = RF24(25, 0)
address = b"1Node" # Must match ESP32 address exactly

if not radio.begin():
    print("NRF24L01 hardware not responding!")
    sys.exit()

radio.setPALevel(RF24_PA_LOW)
radio.openWritingPipe(address)
radio.stopListening()  # Set as Transmitter

# --- 3. STATE VARIABLES ---
last_led_btn = True
siren_active = False
last_buzzer_sent = 3 # Track last sent buzzer state to avoid flooding

print("Transmitter Initialized. Press buttons to control ESP32.")

try:
    while True:
        # --- LED TOGGLE LOGIC ---
        current_led_btn = GPIO.input(BTN_LED)
        # Check for falling edge (button press)
        if current_led_btn == GPIO.LOW and last_led_btn == GPIO.HIGH:
            siren_active = not siren_active
            # Send 1 for ON, 0 for OFF
            payload = bytes([1 if siren_active else 0])
            radio.write(payload)
            print(f"Sent LED Command: {'ON' if siren_active else 'OFF'}")
            time.sleep(0.2) # Hardware Debounce
        last_led_btn = current_led_btn

        # --- BUZZER MOMENTARY LOGIC ---
        # Logic: Send '2' while held, send '3' once when released
        if GPIO.input(BTN_BUZZER) == GPIO.LOW:
            radio.write(bytes([2])) # Command 2: Buzzer ON
            last_buzzer_sent = 2
        else:
            # Only send the OFF command once to keep the radio clear
            if last_buzzer_sent == 2:
                radio.write(bytes([3])) # Command 3: Buzzer OFF
                print("Buzzer Released")
                last_buzzer_sent = 3
        
        time.sleep(0.01) # Small loop delay

except KeyboardInterrupt:
    print("\nClosing program...")
    GPIO.cleanup()