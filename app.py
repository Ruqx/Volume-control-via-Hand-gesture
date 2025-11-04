import cv2
import math
import os
import pygame
import numpy as np
from tkinter import Tk, filedialog
from ctypes import cast, POINTER
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
from pycaw.utils import AudioDeviceState
import time


# --------- MUSIC SELECTION ----------
def choose_song():
    """Open a file dialog to select a music file."""
    root = Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # show on top of terminal
    file_path = filedialog.askopenfilename(
        title="Select a music file",
        filetypes=[("Audio Files", "*.mp3 *.wav *.ogg *.flac")]
    )
    root.destroy()
    return file_path


# --------- INITIAL SETUP ----------
print("Do you want to select a song to play? (y/n): ", end="")
choice = input().strip().lower()
song_selected = False
music_paused = False

if choice == "y":
    song_path = choose_song()
    if song_path:
        pygame.mixer.init()
        pygame.mixer.music.load(song_path)
        pygame.mixer.music.play(-1)
        song_selected = True
        print(f"Playing: {os.path.basename(song_path)}")
    else:
        print("No song selected. Only volume control will work.")


# --------- SYSTEM VOLUME SETUP (new PyCAW API) ----------
from pycaw.api.audioclient import AudioClient
from pycaw.api.endpointvolume import IAudioEndpointVolume
from pycaw.utils import AudioUtilities

devices = AudioUtilities.GetSpeakers()  # current default output
if devices is None:
    raise RuntimeError("No audio output device found.")

# Get the underlying interface properly
interface = devices._device_interface  # new attribute in PyCAW 2024+
audio_client = AudioClient(interface)
endpoint_volume = audio_client._endpoint_volume
volume_interface = endpoint_volume._IAudioEndpointVolume

min_vol, max_vol = volume_interface.GetVolumeRange()[:2]



# --------- CAMERA SETUP ----------
cap = cv2.VideoCapture(0)
if not cap.isOpened():
    raise RuntimeError("Unable to access webcam.")

print("Webcam started. Use gestures to control volume and music. Press 'q' to quit.")
prev_y = None
last_toggle_time = 0


# --------- SIMPLE HAND DETECTION ----------
def detect_hand(frame):
    """Detect a hand using HSV skin segmentation and contours."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    lower = np.array([0, 20, 70], dtype=np.uint8)
    upper = np.array([20, 255, 255], dtype=np.uint8)
    mask = cv2.inRange(hsv, lower, upper)
    mask = cv2.GaussianBlur(mask, (7, 7), 0)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None, mask

    contour = max(contours, key=cv2.contourArea)
    if cv2.contourArea(contour) < 3000:
        return None, mask

    hull = cv2.convexHull(contour)
    cv2.drawContours(frame, [contour], -1, (0, 255, 0), 2)
    cv2.drawContours(frame, [hull], -1, (255, 0, 0), 2)
    return contour, mask


# --------- MAIN LOOP ----------
while cap.isOpened():
    success, frame = cap.read()
    if not success:
        continue

    frame = cv2.flip(frame, 1)
    h, w, _ = frame.shape
    current_time = time.time()

    contour, mask = detect_hand(frame)
    if contour is not None:
        x, y, w_box, h_box = cv2.boundingRect(contour)
        cv2.rectangle(frame, (x, y), (x + w_box, y + h_box), (0, 255, 255), 2)

        # Approximate "fingertips" using topmost & rightmost points
        topmost = tuple(contour[contour[:, :, 1].argmin()][0])
        rightmost = tuple(contour[contour[:, :, 0].argmax()][0])
        thumb_x, thumb_y = rightmost
        index_x, index_y = topmost

        # Draw reference points
        cv2.circle(frame, (thumb_x, thumb_y), 10, (255, 0, 0), -1)
        cv2.circle(frame, (index_x, index_y), 10, (255, 0, 0), -1)
        cv2.line(frame, (thumb_x, thumb_y), (index_x, index_y), (0, 255, 0), 2)

        hand_center_y = y + h_box // 2

        # ----- DISTANCE-BASED VOLUME CONTROL -----
        finger_distance = math.hypot(index_x - thumb_x, index_y - thumb_y)
        vol = min_vol + (finger_distance / 200) * (max_vol - min_vol)
        vol = max(min(vol, max_vol), min_vol)
        volume_interface.SetMasterVolumeLevel(vol, None)

        # ----- HAND UP/DOWN FINE ADJUSTMENT -----
        if prev_y is not None:
            delta_y = prev_y - hand_center_y
            if abs(delta_y) > 15:
                step = (max_vol - min_vol) / 100
                change = step * 2 if delta_y > 0 else -step * 2
                current_vol = volume_interface.GetMasterVolumeLevel()
                new_vol = max(min(current_vol + change, max_vol), min_vol)
                volume_interface.SetMasterVolumeLevel(new_vol, None)
        prev_y = hand_center_y

        # ----- PINCH FOR PLAY/PAUSE -----
        if finger_distance < 30 and (current_time - last_toggle_time) > 1.5:
            if song_selected:
                if not music_paused:
                    pygame.mixer.music.pause()
                    music_paused = True
                else:
                    pygame.mixer.music.unpause()
                    music_paused = False
                last_toggle_time = current_time

        # ----- DISPLAY INFO -----
        vol_percentage = int(
            (volume_interface.GetMasterVolumeLevel() - min_vol)
            / (max_vol - min_vol)
            * 100
        )
        cv2.putText(
            frame,
            f"Volume: {vol_percentage}%",
            (10, 50),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.2,
            (255, 255, 0),
            3,
        )
        if song_selected:
            status = "Paused" if music_paused else "Playing"
            cv2.putText(
                frame,
                f"Status: {status}",
                (10, 90),
                cv2.FONT_HERSHEY_SIMPLEX,
                1,
                (100, 255, 100),
                2,
            )

    cv2.imshow("Hand Volume & Media Control", frame)
    if cv2.waitKey(5) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()
if song_selected:
    pygame.mixer.music.stop()
