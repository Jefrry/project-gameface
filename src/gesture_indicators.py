"""Visual feedback for mouse and keyboard gesture bindings."""
from time import perf_counter
from tkinter import Canvas, EventType, Misc

from src.performance import limits


class Indicator:
    def __init__(self, bar, duration_ms):
        self.bar = bar
        self.duration_ms = duration_ms
        self.target = None
        self.displayed = None
        self.color = None

    def update(self, value, threshold, now_ms):
        color = "#34A853" if value > threshold else "#FABB05"
        if color != self.color:
            self.bar.configure(progress_color=color)
            self.color = color

        # Sample the previous transition before redirecting it to a new target.
        position = value
        if self.target is not None:
            elapsed = now_ms - self.started
            position = self.target
            if elapsed < self.duration_ms:
                position = self.origin + (self.target - self.origin) * elapsed / self.duration_ms
        if value != self.target:
            self.origin = position
            self.started = now_ms
            self.target = value
        if position != self.displayed:
            self.bar.set(position)
            self.displayed = position


class GestureIndicators:
    def __init__(self, page, read_values, indices):
        self.page = page
        self.read_values = read_values
        self.indices = indices
        self.timer = None
        self.states = {}
        self.viewport = page.master if isinstance(page.master, Canvas) else None
        if self.viewport is not None:
            # Scrolling moves the embedded frame without unmapping its rows.
            Misc.bind(page, "<Configure>", lambda event: self.start(), add="+")
            self.viewport.bind("<Configure>", lambda event: self.start(), add="+")
        self.window = page.winfo_toplevel()
        # Toplevel bindings also receive events from descendants.
        self.window.bind("<Map>", self._visibility, add="+")
        self.window.bind("<Unmap>", self._visibility, add="+")

    def _visibility(self, event):
        # A tab can be remapped while its children remain mapped.
        widget = self.page
        while widget is not None:
            if event.widget is widget:
                if event.type == EventType.Unmap:
                    self.stop()
                else:
                    self.start()
                return
            widget = widget.master

    def watch(self, bar):
        bar.bind("<Map>", lambda event: self.start())
        bar.bind("<Unmap>", lambda event: self.states.pop(bar, None))

    def start(self):
        if self.page.is_active and not self.page.is_destroyed and self.timer is None:
            self.timer = self.page.after(1, self._tick)

    def stop(self):
        if self.timer is not None:
            self.page.after_cancel(self.timer)
            self.timer = None
        self.states.clear()

    def _visible_rows(self):
        if self.viewport is not None:
            top = self.viewport.winfo_rooty()
            bottom = top + self.viewport.winfo_height()
        for row in self.page.divs.values():
            bar = row["volume_bar"]
            if row["selected_gesture"] == "None" or not bar.winfo_viewable():
                continue
            if self.viewport is not None:
                y = bar.winfo_rooty()
                if y >= bottom or y + bar.winfo_height() <= top:
                    self.states.pop(bar, None)
                    continue
            yield row

    def _tick(self):
        self.timer = None
        if self.page.is_destroyed or not self.page.is_active or not self.page.winfo_viewable():
            self.stop()
            return

        now = perf_counter() * 1000
        visible = list(self._visible_rows())
        if not visible:
            self.states.clear()
            return

        values = self.read_values()
        for row in visible:
            bar = row["volume_bar"]
            gesture = row["selected_gesture"]
            if bar not in self.states or self.states[bar][0] != gesture:
                self.states[bar] = (gesture, Indicator(bar, limits.indicator_smoothing_ms))
            value = 0.0 if values is None else float(values[self.indices[gesture]])
            self.states[bar][1].update(value, row["slider"].get() / 100, now)

        remaining = 1000 / limits.indicator_fps - (perf_counter() * 1000 - now)
        self.timer = self.page.after(max(1, round(remaining)), self._tick)
