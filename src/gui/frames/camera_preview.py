# Copyright 2023 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from math import ceil

from PIL import Image, ImageTk

from src.gui.frames.safe_disposable_frame import SafeDisposableFrame
from src.performance import limits


class CameraPreview(SafeDisposableFrame):
    interval_ms = ceil(1000 / limits.preview_fps)
    _preview_timer = None

    def enter(self):
        super().enter()
        if self._preview_timer is None and not self.is_destroyed:
            self._preview_timer = self.after(self.interval_ms, self._refresh)

    def _refresh(self):
        self._preview_timer = None
        if not self.is_active or self.is_destroyed:
            return
        if self.canvas.winfo_viewable():
            self.render_preview()
        self._preview_timer = self.after(self.interval_ms, self._refresh)

    def render_preview(self):
        frame = self.preview_frame()
        if frame is not None:
            image = Image.fromarray(frame).resize(self.preview_size)
            self.new_photo = ImageTk.PhotoImage(image=image)
            self.canvas.itemconfig(self.canvas_im, image=self.new_photo)

    def preview_frame(self):
        raise NotImplementedError

    def leave(self):
        super().leave()
        if self._preview_timer is not None:
            self.after_cancel(self._preview_timer)
            self._preview_timer = None

    def destroy(self):
        self.leave()
        super().destroy()
