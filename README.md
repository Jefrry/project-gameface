# Project Gameface
Project Gameface helps gamers control their mouse cursor using head movement and facial gestures.

## Platforms
- Windows (see guide below)

## Windows guide
### Download
1. Download the program from the [Release section](https://github.com/Jefrry/project-gameface/releases).
2. Extract the ZIP into a new folder and run `run_app.exe`. If you used Gameface before, follow [Moving your profiles](#moving-your-profiles).

### Moving your profiles

**Keep your old Gameface folder until you have checked the transfer.** If the old
build stored your profiles inside its own folder (releases 0.3.34, 0.4.0, 0.5.0
and 0.6.1), import them once. Use the folder you played with so you get your
own changes. A fresh download only contains the original settings.

1. Close the old build. Open the new one. On a fresh install you will see
   one `default` profile. There is no import prompt.
2. Open the profile menu and choose **Manage Profiles** → **Import profiles**.
   Select the old unpacked folder containing `run_app.exe` or select its
   `_internal/configs` or `configs` folder directly. When both contain profiles,
   selecting the build folder uses `configs` next to `run_app.exe`. To import
   the other set, select `_internal/configs` directly. Import leaves the source intact.
3. Check the report for the active profile, final names and reasons for any
   skipped profiles. If `default` has different settings, the imported copy
   gets the first free name such as `default (2)`. Repeating the import skips
   identical copies. If the old active profile could not be imported, your
   current selection stays active. The interface language stays the same.
4. Restart Gameface. Check the active profile, cursor speed and both mouse
   and keyboard bindings before removing the old folder.

**Later updates.** Close Gameface and replace the application folder. Builds
that use the user data folder share profiles and language settings for the
same account, including development builds. Gameface updates older data
formats automatically at startup. If a build reports a newer data format,
open it with a newer build. You do not need to import again.

#### Restore a profile backup

1. Choose **Manage Profiles** → **Open profiles folder**. If the file manager
   fails to open, use the path in the message. If Gameface cannot start,
   check the usual location, `%LOCALAPPDATA%\ProjectGameface`.
2. Close **all** Gameface instances. Copy the entire data folder to a safe
   location outside it before changing anything.
3. In `backups`, choose a ZIP from before the change. Gameface keeps the
   five latest successful backups, taken before imports and each data format
   upgrade step. The filename gives the date and time in UTC.
4. Extract the ZIP into an empty folder. Check that it contains
   `settings.json` and either `profiles_by_id` or, for older backups, `profiles`.
   If either part is missing, stop and choose a complete backup.
5. Move the current `settings.json` and any `profiles_by_id` and `profiles`
   folders out of the data folder. Leave `backups` in place. Copy the settings
   file and the matching profile folder **from the same archive** into the
   data folder without merging or renaming them.
6. Restart Gameface and verify the language, active profile, cursor settings
   and gesture bindings. Older formats will be upgraded again.

### Python application
**Environment**
- Windows  
- Python 3.9

Install dependencies:
```
pip install -r requirements.txt
```

**Quick start**
1. Run the main application:
    ```
    python run_app.py
    ```

### Configs
The paths below describe the factory template for new profiles. To find
your saved settings, use **Manage Profiles** → **Open profiles folder**.

#### Basic config
`configs/default/cursor.json`

|                        |                                                    |
|------------------------|----------------------------------------------------|
| camera_id              | Default camera index on your machine.             |
| tracking_vert_idxs     | Tracking points for controlling cursor ([see](assets/images/uv_unwrap_full.png)) |
| spd_up                 | Cursor speed in the upward direction.             |
| spd_down               | Cursor speed in downward direction.               |
| spd_left               | Cursor speed in left direction.                   |
| spd_right              | Cursor speed in right direction.                  |
| pointer_smooth         | Amount of cursor smoothness.                      |
| shape_smooth           | Reduces action flicker.                           |
| hold_trigger_ms        | Hold action trigger delay in milliseconds.        |
| auto_play              | Automatically begin playing on launch.            |
| mouse_acceleration     | Increase cursor speed when the head moves quickly.|
| use_transformation_matrix | Control cursor using head direction (ignores tracking_vert_idxs). |

#### Keybind configs
`configs/default/mouse_bindings.json`  
`configs/default/keyboard_bindings.json`

Keybinding entry structure:
```
gesture_name: [device_name, action_name, threshold, trigger_type]
```

|              |                                                                                           |
|--------------|-------------------------------------------------------------------------------------------|
| gesture_name | Face expression name (see `src/shape_list.py`).                                           |
| device_name  | "mouse" or "keyboard".                                                                    |
| action_name  | For mouse: "left", "right", "middle". For keyboard: key value (e.g., "w").                |
| threshold    | Trigger threshold from 0.0 to 1.0.                                                        |
| trigger_type | "single" for a single trigger, "hold" for ongoing action.                                 |

### Build
```
pyinstaller build.spec
```

## Model used
MediaPipe Face Landmark Detection API [Task Guide](https://developers.google.com/mediapipe/solutions/vision/face_landmarker)  
[MediaPipe BlazeFace Model Card](https://storage.googleapis.com/mediapipe-assets/MediaPipe%20BlazeFace%20Model%20Card%20(Short%20Range).pdf)  
[MediaPipe FaceMesh Model Card](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20MediaPipe%20Face%20Mesh%20V2.pdf)  
[Mediapipe Blendshape V2 Model Card](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Blendshape%20V2.pdf)  

## Application
- Control mouse cursor in games.
- Intended users are people who choose to use face-control and head movement for gaming purposes.

## Out-of-scope applications
- Not intended for human life-critical decisions. 
- Predicted face landmarks do not provide facial recognition or identification and do not store any unique face representation.
## Frame rate limits

Optionally create `configs/performance.json` in the project root or beside
`run_app.exe` inside a folder named `configs`. Restart Gameface after editing.
All profiles share these limits. Switching profiles keeps the current settings.

```json
{
  "active_fps": 30,
  "paused_fps": 10,
  "preview_fps": 15,
  "indicator_fps": 30,
  "indicator_smoothing_ms": 40
}
```

The first three settings control active face detection, paused detection
(which checks for the resume gesture), and camera preview. On the mouse and
keyboard binding pages, `indicator_fps` sets the target refresh rate of visible
gesture bars. `indicator_smoothing_ms` sets the transition time in milliseconds
for their length. Color follows the latest reading immediately. Neither setting
changes gesture activation.
Use whole numbers from 1 to 1000. Missing or invalid fields keep their defaults.
A missing or unreadable file uses all defaults. Actual rates may be lower
depending on camera speed, processing time and timer resolution.
