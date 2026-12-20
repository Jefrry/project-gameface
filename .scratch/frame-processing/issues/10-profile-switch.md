# 10: Оптимизация переключения профилей

Status: resolved

**What to build:** Сохранять предсказуемое управление при смене профиля и вычислять матрицу только для управления по направлению головы.

**Blocked by:** [07. Безопасная пауза и потеря лица](07-safe-pause.md)

[Спецификация](../spec.md)

## Критерии приёмки

- [x] До применения нового профиля Gameface прекращает автоповтор, однократно отпускает свои удержания и сбрасывает состояние жестов даже при совпадающих привязках.
- [x] Результаты прежнего профиля не вызывают действий. Уже активный жест в новом профиле требует расслабления и повторного выполнения, остальные жесты доступны.
- [x] При запуске и переключении матрица запрашивается только для управления по направлению головы. При неизменном режиме детектор не перезапускается.
- [x] Проверены оба направления смены режима, корректность движения и отсутствие скачка. Длительность перерыва и разница CPU с матрицей и без неё измерены отдельно.

## Comments

35 tests passed. Real profile loading with identical bindings releases W before replacement. Mocked mouse output verifies re-anchoring without a jump.
Local MediaPipe replay (20261219-211346, first 60 frames repeated three times per mode, 10 warmup frames). After initial startup, time from restart to first face was 30.25/32.16 ms enabling the matrix and 34.09/30.58 ms disabling it. Process CPU per frame with matrix 5.816/7.205 ms, without 6.163/5.990 ms. Mean difference 0.434 ms/frame, direction varied between pairs. All 180 frames per run produced tracking positions. Excludes live camera and UI latency.
