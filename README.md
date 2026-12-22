# Project Gameface
Project Gameface helps gamers control their mouse cursor using head movement and facial gestures.

## Platforms
- Windows (see guide below)

## Windows guide
### Download
1. Download the program from the [Release section](https://github.com/Jefrry/project-gameface/releases).
2. Run `run_app.exe`.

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

#### Restore a profile backup

1. Open your ProjectGameface user data folder (usually `%LOCALAPPDATA%\ProjectGameface` in File Explorer). The `backups` folder holds the five latest ZIP archives, dated in UTC.
2. Close all Gameface instances. Copy the entire user data folder somewhere safe.
3. Extract one archive into an empty folder. Move the current `settings.json` and `profiles_by_id` out of the user data folder. Copy both items from the same extracted backup into their place. Keep `backups` intact.
4. Restart Gameface and check the language, active profile, cursor settings and gesture bindings.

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
