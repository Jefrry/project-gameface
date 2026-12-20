import unittest
from unittest.mock import Mock

from src.gesture_indicators import GestureIndicators, Indicator


class IndicatorTest(unittest.TestCase):
    def test_reverse_mid_transition_and_color_at_threshold(self):
        bar = Mock()
        indicator = Indicator(bar, 40)
        indicator.update(0, 0.5, 0)
        indicator.update(1, 0.5, 10)
        bar.configure.assert_called_with(progress_color="#34A853")
        bar.set.assert_called_once_with(0)
        indicator.update(0, 0.5, 30)
        bar.set.assert_called_with(0.5)
        bar.configure.assert_called_with(progress_color="#FABB05")
        indicator.update(0, 0.5, 50)
        bar.set.assert_called_with(0.25)
        indicator.update(0, 0.5, 70)
        bar.set.assert_called_with(0)
        bar.reset_mock()
        indicator.update(0, 0, 80)
        bar.configure.assert_not_called()
        bar.set.assert_not_called()

    def test_equal_threshold_turns_green_bar_yellow_immediately(self):
        bar = Mock()
        indicator = Indicator(bar, 40)
        indicator.update(1, 0.5, 0)
        indicator.update(0.5, 0.5, 10)
        bar.configure.assert_called_with(progress_color="#FABB05")
        bar.set.assert_called_once_with(1)

    def test_one_timer_and_fresh_value_after_hiding(self):
        page = Mock(is_active=True, is_destroyed=False)
        bar = Mock()
        slider = Mock()
        slider.get.return_value = 50
        page.divs = {0: dict(selected_gesture="smile", volume_bar=bar, slider=slider)}
        read = Mock(side_effect=[[0.2], [0.9]])
        callbacks = []

        def schedule(delay, callback):
            callbacks.append(callback)
            return callback

        page.after.side_effect = schedule
        page.after_cancel.side_effect = callbacks.remove
        indicators = GestureIndicators(page, read, {"smile": 0})
        indicators.start()
        indicators.start()
        page.after.assert_called_once()
        callbacks.pop()()
        bar.set.assert_called_with(0.2)
        page.winfo_viewable.return_value = False
        callbacks.pop()()
        read.assert_called_once()
        self.assertFalse(callbacks)
        page.winfo_viewable.return_value = True
        indicators.start()
        callbacks.pop()()
        bar.set.assert_called_with(0.9)
        indicators.stop()
        self.assertFalse(callbacks)
