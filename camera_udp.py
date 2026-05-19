import socket
import cv2
import numpy as np

UDP_IP = "0.0.0.0"
UDP_PORT = 5000

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((UDP_IP, UDP_PORT))

print("Listening...")

while True:

    # Receive frame size
    data, addr = sock.recvfrom(4)

    frame_size = int.from_bytes(data, byteorder='little')

    buffer = b''

    while len(buffer) < frame_size:
        packet, addr = sock.recvfrom(1500)
        buffer += packet

    jpg = np.frombuffer(buffer, dtype=np.uint8)

    frame = cv2.imdecode(jpg, cv2.IMREAD_COLOR)

    if frame is not None:
        cv2.imshow("ESP32 UDP Camera", frame)

    if cv2.waitKey(1) == 27:
        break

cv2.destroyAllWindows()