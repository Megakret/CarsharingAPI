"""UI-демонстрация аренды автомобиля (симулятор датчика).

Программа подключается к API как датчик автомобиля и показывает его состояние
на экране. Полный цикл аренды разворачивается так: пользователь начинает аренду
не через этот UI (ручка ``/cars/{id}/rents/start``), сервер создаёт команду
``unlock``; датчик опрашивает команды, разблокирует машину и подтверждает
выполнение. При завершении аренды приходит ``lock`` — машина блокируется.

Запуск::

    uv run python demonstration/main.py
"""

from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

from api_client import ApiError, CarSharingApi, Coordinates, Parking

# Интервалы опроса (мс).
COMMAND_INTERVAL_MS = 1000
STATE_INTERVAL_MS = 2000
PARKING_INTERVAL_MS = 10000
MOTION_INTERVAL_MS = 33

# Реалистичный масштаб поля: 1 пиксель = 1 метр, скорость 80 км/ч.
METERS_PER_PIXEL = 1.0
METERS_PER_DEGREE_LAT = 111_320.0
SPEED_KMH = 500.0
TRAIL_POINT_DISTANCE_M = 10.0
PARKING_RADIUS_M = 30.0
# Парковки запрашиваются с запасом вокруг машины и кэшируются,
# чтобы отрисовка не зависела от момента последнего запроса.
FETCH_RADIUS_M = 3000.0
CACHE_MAX_DISTANCE_M = 10_000.0

DEFAULT_BASE_URL = "http://localhost:8000"
DEFAULT_LATITUDE = 55.65
DEFAULT_LONGITUDE = 37.55
# Стартовый пробег: сервер запрещает уменьшать пробег, а в seed-данных он
# достигает 13700 км, поэтому значение по умолчанию должно быть не меньше.
DEFAULT_MILEAGE = 20000

FIELD_WIDTH = 760
FIELD_HEIGHT = 560


class CarDemoApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Carsharing — демонстрация аренды")
        self.resizable(False, False)
        self._apply_cyrillic_fonts()

        self.api: CarSharingApi | None = None
        self.connected = False
        self._closing = False

        self.car_id = 0
        self.car_lat = DEFAULT_LATITUDE
        self.car_lon = DEFAULT_LONGITUDE
        self.mileage_km = float(DEFAULT_MILEAGE)
        self.unlocked = False
        self.parkings: dict[int, Parking] = {}
        self.trail: list[tuple[float, float]] = []
        self._last_trail_point: tuple[float, float] | None = None
        self._pressed_keys: set[str] = set()
        self._last_motion_time = time.monotonic()

        self._build_config_frame()
        self._build_status_frame()
        self._build_field()

        for key, direction in (
            ("Left", "left"),
            ("Right", "right"),
            ("Up", "up"),
            ("Down", "down"),
        ):
            self.bind(
                f"<KeyPress-{key}>",
                lambda _event, direction=direction: self._press(direction),
            )
            self.bind(
                f"<KeyRelease-{key}>",
                lambda _event, direction=direction: self._release(direction),
            )
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._redraw()
        self.after(MOTION_INTERVAL_MS, self._tick_motion)

    def _apply_cyrillic_fonts(self) -> None:
        """Задать шрифт с поддержкой кириллицы для всех виджетов.

        Дефолтный шрифт Tk на некоторых Linux-системах не содержит кириллицы,
        из-за чего подписи на кнопках и перед числами не отображаются.
        """
        for name in (
            "TkDefaultFont",
            "TkTextFont",
            "TkMenuFont",
            "TkHeadingFont",
            "TkCaptionFont",
            "TkTooltipFont",
        ):
            try:
                tkfont.nametofont(name).configure(family="Adwaita Mono")
            except tk.TclError:
                pass
        try:
            tkfont.nametofont("TkFixedFont").configure(family="Adwaita Mono Mono")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ UI --
    def _build_config_frame(self) -> None:
        frame = tk.LabelFrame(self, text="Настройки датчика")
        frame.pack(fill="x", padx=8, pady=(8, 4))

        self.base_url_var = tk.StringVar(value=DEFAULT_BASE_URL)
        self.api_key_var = tk.StringVar()
        self.car_id_var = tk.StringVar()
        self.lat_var = tk.StringVar(value=str(DEFAULT_LATITUDE))
        self.lon_var = tk.StringVar(value=str(DEFAULT_LONGITUDE))
        self.mileage_var = tk.StringVar(value=str(DEFAULT_MILEAGE))

        row1 = tk.Frame(frame)
        row1.pack(fill="x", pady=2)
        self._field(row1, "Base URL", self.base_url_var, 30)
        self._field(row1, "API-ключ (X-Api-Key)", self.api_key_var, 30)
        self._field(row1, "ID автомобиля", self.car_id_var, 8)

        row2 = tk.Frame(frame)
        row2.pack(fill="x", pady=2)
        self._field(row2, "Широта", self.lat_var, 12)
        self._field(row2, "Долгота", self.lon_var, 12)
        self._field(row2, "Пробег, км", self.mileage_var, 12)

        buttons = tk.Frame(frame)
        buttons.pack(fill="x", pady=(4, 2))
        self.connect_button = tk.Button(
            buttons, text="Подключиться", command=self._connect
        )
        self.connect_button.pack(side="left", padx=6)
        self.disconnect_button = tk.Button(
            buttons, text="Отключиться", command=self._disconnect, state="disabled"
        )
        self.disconnect_button.pack(side="left", padx=6)
        tk.Label(
            buttons,
            text="Стрелки: движение (80 км/ч, 1 px = 1 м) после подключения.",
            fg="#6b7280",
        ).pack(side="left", padx=12)

    def _field(
        self, parent: tk.Frame, label: str, var: tk.StringVar, width: int
    ) -> tk.Entry:
        row = tk.Frame(parent)
        row.pack(side="left", padx=6)
        tk.Label(row, text=label).pack(side="left")
        entry = tk.Entry(row, textvariable=var, width=width)
        entry.pack(side="left", padx=(4, 0))
        return entry

    def _build_status_frame(self) -> None:
        frame = tk.Frame(self)
        frame.pack(fill="x", padx=8, pady=4)

        self.status_var = tk.StringVar(value="Заблокирован")
        self.status_label = tk.Label(
            frame, textvariable=self.status_var, font=("Adwaita Mono", 20, "bold")
        )
        self.status_label.pack(anchor="w")

        self.connection_var = tk.StringVar(value="Не подключено")
        tk.Label(frame, textvariable=self.connection_var, fg="#374151").pack(
            anchor="w"
        )
        self.error_var = tk.StringVar(value="")
        tk.Label(frame, textvariable=self.error_var, fg="#b91c1c").pack(anchor="w")

        self.info_var = tk.StringVar(value="")
        tk.Label(frame, textvariable=self.info_var, fg="#6b7280").pack(anchor="w")

        self.parking_var = tk.StringVar(value="")
        tk.Label(frame, textvariable=self.parking_var, fg="#374151").pack(anchor="w")

    def _build_field(self) -> None:
        self.canvas = tk.Canvas(
            self,
            width=FIELD_WIDTH,
            height=FIELD_HEIGHT,
            bg="#eef2f7",
            highlightthickness=0,
        )
        self.canvas.pack(padx=8, pady=(0, 8))
        self.canvas.bind("<Button-1>", lambda _event: self.canvas.focus_set())

    # --------------------------------------------------------- подключение --
    def _connect(self) -> None:
        try:
            car_id = int(self.car_id_var.get())
            latitude = float(self.lat_var.get())
            longitude = float(self.lon_var.get())
            mileage = float(self.mileage_var.get())
        except ValueError:
            messagebox.showerror(
                "Ошибка", "Проверьте числовые поля: ID, широта, долгота, пробег."
            )
            return

        base_url = self.base_url_var.get().strip()
        api_key = self.api_key_var.get().strip()
        if not base_url or not api_key:
            messagebox.showerror("Ошибка", "Укажите Base URL и API-ключ датчика.")
            return

        self.api = CarSharingApi(base_url, api_key)
        self.car_id = car_id
        self.car_lat = latitude
        self.car_lon = longitude
        self.mileage_km = mileage
        self.unlocked = False
        self.parkings = {}
        self.trail = [(self.car_lat, self.car_lon)]
        self._last_trail_point = (self.car_lat, self.car_lon)
        self._pressed_keys.clear()
        self._last_motion_time = time.monotonic()
        self._set_error("")

        try:
            # Первичная проверка: валидность ключа и существование автомобиля.
            self._poll_commands()
        except ApiError as exc:
            self.api = None
            self._set_connection("Не подключено")
            self._set_error(str(exc))
            messagebox.showerror("Ошибка подключения", str(exc))
            return

        self.connected = True
        self.connect_button.config(state="disabled")
        self.disconnect_button.config(state="normal")
        self._set_connection("Подключено")
        self.canvas.focus_set()
        self._start_loops()
        self._redraw()

    def _disconnect(self) -> None:
        self.connected = False
        self.api = None
        self.unlocked = False
        self.parkings = {}
        self._pressed_keys.clear()
        self.connect_button.config(state="normal")
        self.disconnect_button.config(state="disabled")
        self._set_connection("Не подключено")
        self._set_error("")
        self._redraw()

    # ------------------------------------------------------------ движение --
    def _press(self, direction: str) -> None:
        if self.connected and self.unlocked:
            self._pressed_keys.add(direction)

    def _release(self, direction: str) -> None:
        self._pressed_keys.discard(direction)

    def _tick_motion(self) -> None:
        if self._closing:
            return
        now = time.monotonic()
        dt = min(now - self._last_motion_time, 0.25)
        self._last_motion_time = now
        if self.connected and self.unlocked and self._pressed_keys and dt > 0:
            self._advance(dt)
        self.after(MOTION_INTERVAL_MS, self._tick_motion)

    def _advance(self, dt: float) -> None:
        dx = float("right" in self._pressed_keys) - float(
            "left" in self._pressed_keys
        )
        dy = float("up" in self._pressed_keys) - float("down" in self._pressed_keys)
        if dx == 0.0 and dy == 0.0:
            return
        length = math.hypot(dx, dy)
        dx /= length
        dy /= length
        distance_m = SPEED_KMH * 1000 / 3600 * dt
        self.car_lat += dy * distance_m / METERS_PER_DEGREE_LAT
        self.car_lon += dx * distance_m / (
            METERS_PER_DEGREE_LAT * math.cos(math.radians(self.car_lat))
        )
        self.mileage_km += distance_m / 1000
        self._append_trail_point()
        self._redraw()

    def _append_trail_point(self) -> None:
        if self._last_trail_point is not None:
            last_lat, last_lon = self._last_trail_point
            if (
                self._distance_m(last_lat, last_lon, self.car_lat, self.car_lon)
                < TRAIL_POINT_DISTANCE_M
            ):
                return
        self.trail.append((self.car_lat, self.car_lon))
        self._last_trail_point = (self.car_lat, self.car_lon)
        if len(self.trail) > 120:
            self.trail = self.trail[-120:]

    # ------------------------------------------------------------- масштаб --
    @staticmethod
    def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        mean_lat = math.radians((lat1 + lat2) / 2)
        dlat_m = (lat2 - lat1) * METERS_PER_DEGREE_LAT
        dlon_m = (lon2 - lon1) * METERS_PER_DEGREE_LAT * math.cos(mean_lat)
        return math.hypot(dlat_m, dlon_m)

    def _world_to_screen(
        self, latitude: float, longitude: float
    ) -> tuple[float, float]:
        cx, cy = FIELD_WIDTH / 2, FIELD_HEIGHT / 2
        meters_per_deg_lon = METERS_PER_DEGREE_LAT * math.cos(
            math.radians(self.car_lat)
        )
        x = cx + (longitude - self.car_lon) * meters_per_deg_lon / METERS_PER_PIXEL
        y = cy - (latitude - self.car_lat) * METERS_PER_DEGREE_LAT / METERS_PER_PIXEL
        return x, y

    @staticmethod
    def _point_in_polygon(
        latitude: float, longitude: float, boundary: tuple[Coordinates, ...]
    ) -> bool:
        inside = False
        count = len(boundary)
        for index in range(count):
            start = boundary[index]
            end = boundary[(index + 1) % count]
            if (start.latitude > latitude) != (end.latitude > latitude):
                crossing_lon = (
                    (end.longitude - start.longitude)
                    * (latitude - start.latitude)
                    / (end.latitude - start.latitude)
                    + start.longitude
                )
                if longitude < crossing_lon:
                    inside = not inside
        return inside

    def _current_parking(self) -> Parking | None:
        for parking in self.parkings.values():
            if parking.boundary and len(parking.boundary) >= 3:
                if self._point_in_polygon(
                    self.car_lat, self.car_lon, parking.boundary
                ):
                    return parking
            elif (
                self._distance_m(
                    self.car_lat,
                    self.car_lon,
                    parking.location.latitude,
                    parking.location.longitude,
                )
                <= PARKING_RADIUS_M
            ):
                return parking
        return None

    # ----------------------------------------------------------- отрисовка --
    def _redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        cx, cy = FIELD_WIDTH / 2, FIELD_HEIGHT / 2

        self._draw_grid(canvas)
        for parking in self.parkings.values():
            self._draw_parking(canvas, parking)
        self._draw_trail(canvas)
        self._draw_car(canvas, cx, cy)

        self._update_status()
        self._update_info()

    def _draw_grid(self, canvas: tk.Canvas) -> None:
        step = 40
        for x in range(0, FIELD_WIDTH + 1, step):
            canvas.create_line(x, 0, x, FIELD_HEIGHT, fill="#d8dee6")
        for y in range(0, FIELD_HEIGHT + 1, step):
            canvas.create_line(0, y, FIELD_WIDTH, y, fill="#d8dee6")

    def _draw_trail(self, canvas: tk.Canvas) -> None:
        for index, (lat, lon) in enumerate(self.trail):
            x, y = self._world_to_screen(lat, lon)
            radius = max(1, int(4 * index / max(1, len(self.trail))))
            canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill="#93c5fd", outline="",
            )

    def _draw_car(self, canvas: tk.Canvas, cx: float, cy: float) -> None:
        canvas.create_rectangle(
            cx - 24, cy - 14, cx + 24, cy + 6,
            fill="#3b82f6", outline="#1d4ed8", width=2,
        )
        canvas.create_rectangle(
            cx - 8, cy - 14, cx + 14, cy - 4,
            fill="#93c5fd", outline="#1d4ed8",
        )
        for wx in (cx - 16, cx + 16):
            canvas.create_oval(
                wx - 5, cy + 6, wx + 5, cy + 16,
                fill="#111827", outline="",
            )

    def _draw_parking(self, canvas: tk.Canvas, parking: Parking) -> None:
        if parking.boundary and len(parking.boundary) >= 3:
            points = [
                self._world_to_screen(point.latitude, point.longitude)
                for point in parking.boundary
            ]
            min_x = min(x for x, _ in points)
            max_x = max(x for x, _ in points)
            min_y = min(y for _, y in points)
            max_y = max(y for _, y in points)
            if (
                max_x < -20
                or min_x > FIELD_WIDTH + 20
                or max_y < -20
                or min_y > FIELD_HEIGHT + 20
            ):
                return
            parked = self._point_in_polygon(
                self.car_lat, self.car_lon, parking.boundary
            )
            outline = "#16a34a" if parked else "#1d4ed8"
            fill = "#bbf7d0" if parked else "#bfdbfe"
            canvas.create_polygon(
                [coordinate for point in points for coordinate in point],
                fill=fill,
                outline=outline,
                width=2,
            )
            x, y = self._world_to_screen(
                parking.location.latitude, parking.location.longitude
            )
            canvas.create_text(
                x, y, text="P", fill=outline, font=("Adwaita Mono", 12, "bold")
            )
            if parked:
                canvas.create_text(
                    (min_x + max_x) / 2,
                    min_y - 10,
                    text=parking.name,
                    fill="#065f46",
                    font=("Adwaita Mono", 9, "bold"),
                )
            return

        x, y = self._world_to_screen(
            parking.location.latitude, parking.location.longitude
        )
        if not (-50 <= x <= FIELD_WIDTH + 50 and -50 <= y <= FIELD_HEIGHT + 50):
            return
        parked = (
            self._distance_m(
                self.car_lat,
                self.car_lon,
                parking.location.latitude,
                parking.location.longitude,
            )
            <= PARKING_RADIUS_M
        )
        fill = "#22c55e" if parked else "#1e3a8a"
        canvas.create_rectangle(
            x - 14, y - 14, x + 14, y + 14,
            fill=fill, outline="#ffffff", width=2,
        )
        canvas.create_text(
            x, y, text="P", fill="#ffffff", font=("Adwaita Mono", 12, "bold")
        )
        if parked:
            canvas.create_text(
                x, y - 24, text=parking.name,
                fill="#065f46", font=("Adwaita Mono", 9, "bold"),
            )

    # ------------------------------------------------------------- статус --
    def _update_status(self) -> None:
        if self.unlocked:
            self.status_var.set("Разблокирован")
            self.status_label.config(fg="#16a34a")
        else:
            self.status_var.set("Заблокирован")
            self.status_label.config(fg="#b91c1c")

    def _update_info(self) -> None:
        current = self._current_parking()
        if current is None:
            self.parking_var.set("Машина вне парковки")
        else:
            self.parking_var.set(f"Машина на парковке: {current.name}")
        self.info_var.set(
            f"Позиция: {self.car_lat:.5f}, {self.car_lon:.5f}   "
            f"Пробег: {int(self.mileage_km)} км   "
            f"Парковок в кэше: {len(self.parkings)}"
        )

    def _set_connection(self, text: str) -> None:
        self.connection_var.set(text)

    def _set_error(self, text: str) -> None:
        self.error_var.set(text)

    def _on_close(self) -> None:
        self._closing = True
        self.connected = False
        self.destroy()

    # -------------------------------------------------------- циклы опроса --
    def _start_loops(self) -> None:
        self.after(COMMAND_INTERVAL_MS, self._tick_commands)
        self.after(STATE_INTERVAL_MS, self._tick_state)
        self._tick_parkings()

    def _tick_commands(self) -> None:
        if not self.connected or self._closing:
            return
        try:
            self._poll_commands()
        except ApiError as exc:
            self._set_error(str(exc))
        self.after(COMMAND_INTERVAL_MS, self._tick_commands)

    def _poll_commands(self) -> None:
        if self.api is None:
            return
        commands = self.api.get_commands(self.car_id)
        for command in commands:
            if command.status != "pending":
                continue
            if command.type == "unlock":
                self.unlocked = True
            elif command.type == "lock":
                self.unlocked = False
                self._pressed_keys.clear()
            else:
                continue
            try:
                self.api.ack_command(self.car_id, command.id, "executed")
            except ApiError as exc:
                self._set_error(f"Не удалось подтвердить команду: {exc}")
        self._redraw()

    def _tick_state(self) -> None:
        if not self.connected or self._closing:
            return
        try:
            self._send_state()
        except ApiError as exc:
            self._set_error(str(exc))
        self.after(STATE_INTERVAL_MS, self._tick_state)

    def _send_state(self) -> None:
        if self.api is None:
            return
        self.api.update_state(
            self.car_id,
            latitude=self.car_lat,
            longitude=self.car_lon,
            mileage=int(self.mileage_km),
        )

    def _tick_parkings(self) -> None:
        if not self.connected or self._closing:
            return
        try:
            self._fetch_parkings()
        except ApiError as exc:
            self._set_error(str(exc))
        self.after(PARKING_INTERVAL_MS, self._tick_parkings)

    def _fetch_parkings(self) -> None:
        if self.api is None:
            return
        lat_delta = FETCH_RADIUS_M / METERS_PER_DEGREE_LAT
        lon_delta = FETCH_RADIUS_M / (
            METERS_PER_DEGREE_LAT * math.cos(math.radians(self.car_lat))
        )
        fetched = self.api.nearby_parkings(
            min_latitude=self.car_lat - lat_delta,
            min_longitude=self.car_lon - lon_delta,
            max_latitude=self.car_lat + lat_delta,
            max_longitude=self.car_lon + lon_delta,
        )
        for parking in fetched:
            self.parkings[parking.id] = parking
        self._prune_parkings()
        self._redraw()

    def _prune_parkings(self) -> None:
        self.parkings = {
            parking_id: parking
            for parking_id, parking in self.parkings.items()
            if self._distance_m(
                self.car_lat,
                self.car_lon,
                parking.location.latitude,
                parking.location.longitude,
            )
            <= CACHE_MAX_DISTANCE_M
        }


def main() -> None:
    app = CarDemoApp()
    app.mainloop()


if __name__ == "__main__":
    main()
