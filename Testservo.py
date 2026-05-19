import pigpio
import time

# Initialize the pigpio library
pi = pigpio.pi()

# Define your pin (GPIO 12 = Physical Pin 32)
SERVO_PIN = 12

if not pi.connected:
    print("Could not connect to pigpio daemon. Did you run 'sudo pigpiod'?")
    exit()

def sweep():
    try:
        print("Starting Hardware PWM Sweep on GPIO 12...")
        while True:
            # Sweep from 0 to 180 degrees
            # 500 is ~0 deg, 2500 is ~180 deg
            for pulse in range(500, 2501, 50):
                pi.set_servo_pulsewidth(SERVO_PIN, pulse)
                time.sleep(0.05)
            
            # Sweep back
            for pulse in range(2500, 499, -50):
                pi.set_servo_pulsewidth(SERVO_PIN, pulse)
                time.sleep(0.05)

    except KeyboardInterrupt:
        print("\nCleaning up...")
        pi.set_servo_pulsewidth(SERVO_PIN, 0) # Turn off the signal
        pi.stop()

if __name__ == "__main__":
    sweep()