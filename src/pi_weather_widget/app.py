"""
Windows 11 Desktop Weather Widget
---------------------------------
A lightweight, always-on-top desktop widget showing current local weather.

- No API keys required (uses Open-Meteo + ip-api.com, both free)
- Auto-detects location by IP
- Refreshes automatically every 10 minutes
- Drag the card to move it; right-click for menu; double-click to refresh

Run with:  pi-weather-widget            (installed entry point)
           pythonw -m pi_weather_widget.app   (from source, no console)
"""

import json
import os
import queue
import threading
import time
import traceback
import tkinter as tk
from datetime import datetime
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

# ----------------------------- Configuration ------------------------------ #

WIDTH, HEIGHT = 300, 630  # widget size (px)
MIN_W, MIN_H = 260, 580   # minimum resizable size
RESIZE_MARGIN = 8         # px hit margin for resize edges/corner
REFRESH_MS   = 10 * 60 * 1000          # auto-refresh interval: 10 min

ICONS_DIR    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")

# Per-user data lives in %LOCALAPPDATA%\PiWeatherWidget (created automatically)
APP_DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA",
                                           os.path.expanduser("~")),
                            "PiWeatherWidget")
os.makedirs(APP_DATA_DIR, exist_ok=True)
CACHE_FILE    = os.path.join(APP_DATA_DIR, "weather_cache.json")
SETTINGS_FILE = os.path.join(APP_DATA_DIR, "widget_settings.json")
ERR_LOG_FILE  = os.path.join(APP_DATA_DIR, "widget_err.log")

# ----------------------------- Color palettes ---------------------------- #

THEMES = {
    "dark": {
        "bg":   "#1b1b2f",
        "bg_alt": "#24243e",
        "fg":   "#eaeaf2",
        "fg_dim": "#9a9ab0",
        "accent": "#7aa2f7",
        "outline":  "#34345a",
        "active_bg":    "#2e2e52",
        "active_fg":    "#11112b",
    },
    "light": {
        "bg":   "#f5f5fa",
        "bg_alt": "#e4e4f0",
        "fg":   "#2a2a3c",
        "fg_dim": "#6a6a80",
        "accent": "#3b5bdb",
        "outline":  "#c8c8dc",
        "active_bg":    "#d4d4e8",
        "active_fg":    "#1a1a2e",
    },
}

UA = {"User-Agent": "PiWeatherWidget/1.0"}

# ----------------------------- Weather codes ------------------------------ #
# WMO weather interpretation codes -> (emoji, description)

def _icons(is_day: bool):
    sun, moon = "\u2600\ufe0f", "\U0001F319"
    return {
        0:  (sun if is_day else moon, "Clear sky"),
        1:  ("\U0001F324\uFE0F" if is_day else "\U0001F319", "Mainly clear"),
        2:  ("\u26C5" if is_day else "\u2601\ufe0f", "Partly cloudy"),
        3:  ("\u2601\ufe0f", "Overcast"),
        45: ("\U0001F32B\uFE0F", "Fog"),
        48: ("\U0001F32B\uFE0F", "Rime fog"),
        51: ("\U0001F326\uFE0F", "Light drizzle"),
        53: ("\U0001F326\uFE0F", "Drizzle"),
        55: ("\U0001F327\uFE0F", "Heavy drizzle"),
        56: ("\U0001F327\uFE0F", "Freezing drizzle"),
        57: ("\U0001F327\uFE0F", "Freezing drizzle"),
        61: ("\U0001F327\uFE0F", "Light rain"),
        63: ("\U0001F327\uFE0F", "Rain"),
        65: ("\U0001F327\uFE0F", "Heavy rain"),
        66: ("\U0001F327\uFE0F", "Freezing rain"),
        67: ("\U0001F327\uFE0F", "Freezing rain"),
        71: ("\U0001F328\uFE0F", "Light snow"),
        73: ("\U0001F328\uFE0F", "Snow"),
        75: ("\U0001F328\uFE0F", "Heavy snow"),
        77: ("\u2744\uFE0F", "Snow grains"),
        80: ("\U0001F326\uFE0F" if is_day else "\U0001F327\uFE0F", "Light showers"),
        81: ("\U0001F327\uFE0F", "Showers"),
        82: ("\U0001F327\uFE0F", "Violent showers"),
        85: ("\U0001F328\uFE0F", "Snow showers"),
        86: ("\U0001F328\uFE0F", "Heavy snow showers"),
        95: ("\u26C8\uFE0F", "Thunderstorm"),
        96: ("\u26C8\uFE0F", "Thunderstorm, hail"),
        99: ("\u26C8\uFE0F", "Thunderstorm, heavy hail"),
    }

# WMO weather code -> PNG icon name in icons/ (day variants where relevant)
def _icon_name(code, is_day):
    if code in (0, 1):
        return "sun" if is_day else "moon"
    if code == 2:
        return "partly_cloudy_day" if is_day else "partly_cloudy_night"
    if code == 3:
        return "cloudy"
    if code in (45, 48):
        return "fog"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
                80, 81, 82):
        return "rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (95, 96, 99):
        return "storm"
    return None

try:
    from PIL import Image, ImageDraw, ImageTk
    _PIL_OK = True
except ImportError:
    _PIL_OK = False

try:
    import pystray
    from pystray import MenuItem as _MenuItem, Menu as _Menu
    _PYSTRAY_OK = True
except ImportError:
    _PYSTRAY_OK = False   # no tray support; widget still works fine

# ----------------------------- Data fetching ------------------------------ #

def _get_json(url: str, timeout: int = 15):
    req = Request(url, headers=UA)
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def fetch_location():
    """IP-based geolocation (free tier of ip-api.com)."""
    d = _get_json("http://ip-api.com/json/?fields=status,city,regionName,countryCode,lat,lon")
    if d.get("status") != "success":
        raise RuntimeError("Location lookup failed")
    return {
        "name": f"{d['city']}, {d['regionName']}" if d["regionName"] else d["city"],
        "lat": d["lat"], "lon": d["lon"],
    }

def fetch_weather(lat: float, lon: float):
    url = (f"https://api.open-meteo.com/v1/forecast"
           f"?latitude={lat}&longitude={lon}"
           f"&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
           f"weather_code,wind_speed_10m,is_day"
           f"&hourly=temperature_2m,precipitation_probability,weather_code"
           f"&daily=sunrise,sunset,weather_code,temperature_2m_max,temperature_2m_min"
           f"&timezone=auto&forecast_days=6")
    d = _get_json(url)
    c = d["current"]

    # Next 4 hourly slots starting from the upcoming hour
    h = d.get("hourly", {})
    times = h.get("time", [])
    pops = h.get("precipitation_probability") or [None] * len(times)
    idx = next((i for i, t in enumerate(times) if t > c["time"]), max(len(times) - 4, 0))
    forecast = [{
        "time": times[i][11:16],
        "temp": round(h["temperature_2m"][i]),
        "code": h["weather_code"][i],
        "pop": pops[i],
    } for i in range(idx, min(idx + 4, len(times)))]

    def _hhmm(s):
        return s[11:16] if s else None

    daily = d.get("daily", {})

    # First 5 days: date, code, max/min temps (Celsius; converted at display time)
    dtimes = daily.get("time", [])
    dcodes = daily.get("weather_code") or [None] * len(dtimes)
    daily5 = [{
        "date": dtimes[i],
        "code": dcodes[i],
        "tmax": round(daily["temperature_2m_max"][i]),
        "tmin": round(daily["temperature_2m_min"][i]),
    } for i in range(min(5, len(dtimes)))]

    return {
        "temp": round(c["temperature_2m"]),
        "feels": round(c["apparent_temperature"]),
        "humidity": c["relative_humidity_2m"],
        "wind": round(c["wind_speed_10m"]),
        "code": c["weather_code"],
        "is_day": c["is_day"] == 1,
        "time": c["time"],
        "sunrise": _hhmm((daily.get("sunrise") or [""])[0]),
        "sunset": _hhmm((daily.get("sunset") or [""])[0]),
        "forecast": forecast,
        "daily5": daily5,
    }

def load_cache():
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def save_cache(loc, wx):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({"location": loc, "weather": wx}, f)
    except Exception:
        pass

def load_settings():
    """Widget settings (currently just the °C/°F unit preference)."""
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    theme = s.get("theme", "dark")
    if theme not in THEMES:
        theme = "dark"

    def _int_or(key, default):
        try:
            return int(s[key])
        except (KeyError, TypeError, ValueError):
            return default

    w = max(MIN_W, _int_or("w", WIDTH))
    h = max(MIN_H, _int_or("h", HEIGHT))
    x = s.get("x")
    y = s.get("y")
    try:
        x, y = int(x), int(y)
    except (TypeError, ValueError):
        x = y = None                      # no saved position -> default placement
    return {"unit": "F" if s.get("unit") == "F" else "C", "theme": theme,
            "w": w, "h": h, "x": x, "y": y}

def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f)
    except Exception:
        pass

# ----------------------------- The widget --------------------------------- #

class WeatherWidget:
    def __init__(self):
        self.settings = load_settings()
        self.pal = THEMES[self.settings["theme"]]
        self.w, self.h = self.settings["w"], self.settings["h"]  # saved size
        self.root = tk.Tk()
        self.root.title("Weather")
        self.root.overrideredirect(True)          # frameless, widget-like
        self.root.attributes("-alpha", 0.96)      # slight transparency
        try:
            self.root.attributes("-toolwindow", True)  # hide from taskbar
        except tk.TclError:
            pass

        # Position: saved spot if available, else bottom-right of the screen
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = self.settings["x"], self.settings["y"]
        if x is None or y is None:
            x, y = sw - self.w - 40, sh - self.h - 90   # above taskbar-ish
        # Keep at least part of the window on-screen (multi-monitor / resolution changes)
        x = max(-self.w + 80, min(x, sw - 80))
        y = max(0, min(y, sh - 60))
        self.root.geometry(f"{self.w}x{self.h}+{x}+{y}")

        # Canvas card background
        self.canvas = tk.Canvas(self.root, width=self.w, height=self.h,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._themed = []   # (widget, {tk_prop: palette_role}) for live re-theming
        # 3D PNG icons: name -> PhotoImage(s). Cached on self so they are not GC'd.
        self._icon_imgs = {}      # "hero"/"small" -> {name: ImageTk.PhotoImage}
        self._load_icons()
        self._bg_id = self.canvas.create_polygon(
            self._round_rect_pts(6, 6, self.w - 6, self.h - 6, 18),
            smooth=True, fill=self.pal["bg"], outline=self.pal["outline"])

        self._build_ui()
        self._bind_events()
        self._resize = None                      # active resize drag (zone/start info)

        self.data = load_cache()   # show last known data immediately (if any)
        if self.data:
            self.render(self.data["location"], self.data["weather"])

        self.q = queue.Queue()
        self.root.after(100, self._poll_queue)
        self.refresh()                          # initial fetch
        self.root.after(REFRESH_MS, self._auto_refresh)

    # ---------- UI construction ----------
    def _round_rect_pts(self, x1, y1, x2, y2, r):
        """Point list for a rounded-rectangle polygon."""
        return [x1+r,y1, x2-r,y1, x2,y1, x2,y1+r, x2,y2-r, x2,y2, x2-r,y2,
                x1+r,y2, x1,y2, x1,y2-r, x1,y1+r, x1,y1]

    def _load_icons(self):
        """Load icons/*.png via Pillow, resized to hero (96px) and row (28px)."""
        if not _PIL_OK:
            return
        for size_key, px in (("hero", 96), ("small", 28)):
            self._icon_imgs[size_key] = {}
            for name in ("sun", "moon", "partly_cloudy_day", "partly_cloudy_night",
                         "cloudy", "fog", "rain", "snow", "storm"):
                path = os.path.join(ICONS_DIR, f"{name}.png")
                try:
                    img = Image.open(path).convert("RGBA").resize((px, px), Image.LANCZOS)
                    self._icon_imgs[size_key][name] = ImageTk.PhotoImage(img, master=self.root)
                except Exception:
                    pass   # missing/corrupt PNG -> emoji fallback

    def _set_icon(self, label, size_key, name, emoji):
        """Show the 3D icon if loaded, otherwise fall back to the emoji."""
        img = self._icon_imgs.get(size_key, {}).get(name) if name else None
        if img is not None:
            label.config(image=img, text="")
        else:
            label.config(image="", text=emoji)

    def _reg(self, widget, **roles):
        """Register a widget so _apply_theme can re-color it on theme change.

        roles maps tk config properties to palette keys, e.g.
        self._reg(lbl, bg="bg", fg="fg_dim"). The current palette is applied
        immediately, then again every time the theme changes.
        """
        self._themed.append((widget, roles))
        widget.config(**{prop: self.pal[role] for prop, role in roles.items()})
        return widget

    def _build_ui(self):
        pal = self.pal
        w = self.w - 40
        # Header: location + refresh button
        self.loc_lbl = tk.Label(self.root, text="Locating\u2026", anchor="w",
                                font=("Segoe UI", 10, "bold"), bg=pal["bg"], fg=pal["fg_dim"])
        self._reg(self.loc_lbl, bg="bg", fg="fg_dim")
        self._loc_win = self.canvas.create_window(
            20, 22, anchor="nw", window=self.loc_lbl, width=w - 138)

        refresh_btn = tk.Button(self.root, text="\u21bb", command=self.refresh,
                                font=("Segoe UI", 12), bg=pal["bg_alt"], fg=pal["accent"],
                                activebackground=pal["active_bg"], activeforeground=pal["active_fg"],
                                relief="flat", cursor="hand2", bd=0)
        self._reg(refresh_btn, bg="bg_alt", fg="accent",
                  activebackground="active_bg", activeforeground="active_fg")
        self._refresh_win = self.canvas.create_window(
            self.w - 34, 28, anchor="ne", window=refresh_btn, width=26, height=26)

        # "_" minimize-to-tray button (left of the unit toggle)
        min_btn = tk.Button(self.root, text="_", command=self._minimize_to_tray,
                            font=("Segoe UI", 11, "bold"), bg=pal["bg_alt"], fg=pal["accent"],
                            activebackground=pal["active_bg"], activeforeground=pal["active_fg"],
                            relief="flat", cursor="hand2", bd=0)
        self._reg(min_btn, bg="bg_alt", fg="accent",
                  activebackground="active_bg", activeforeground="active_fg")
        self._min_win = self.canvas.create_window(
            self.w - 102, 28, anchor="ne", window=min_btn, width=26, height=26)

        # °C/°F unit toggle (header); the label shows the current unit
        self.unit_btn = tk.Button(self.root, text=f"\u00b0{self.settings['unit']}",
                                  command=self._toggle_unit,
                                  font=("Segoe UI", 11, "bold"), bg=pal["bg_alt"], fg=pal["accent"],
                                  activebackground=pal["active_bg"], activeforeground=pal["active_fg"],
                                  relief="flat", cursor="hand2", bd=0)
        self._reg(self.unit_btn, bg="bg_alt", fg="accent",
                  activebackground="active_bg", activeforeground="active_fg")
        self._unit_win = self.canvas.create_window(
            self.w - 68, 28, anchor="ne", window=self.unit_btn, width=30, height=26)

        # Big icon + temperature
        self.icon_lbl = tk.Label(self.root, text="\u26C5", font=("Segoe UI Emoji", 64),
                                 bg=pal["bg"], fg=pal["fg"])
        self._reg(self.icon_lbl, bg="bg", fg="fg")
        self._icon_win = self.canvas.create_window(self.w // 2, 120,
                                                   window=self.icon_lbl)

        self.temp_lbl = tk.Label(self.root, text="--\u00b0", anchor="center",
                                 font=("Segoe UI", 48, "bold"), bg=pal["bg"], fg=pal["fg"])
        self._reg(self.temp_lbl, bg="bg", fg="fg")
        self._temp_win = self.canvas.create_window(self.w // 2, 205,
                                                   window=self.temp_lbl)

        self.desc_lbl = tk.Label(self.root, text="", anchor="center",
                                 font=("Segoe UI", 12), bg=pal["bg"], fg=pal["accent"])
        self._reg(self.desc_lbl, bg="bg", fg="accent")
        self._desc_win = self.canvas.create_window(self.w // 2, 248,
                                                   window=self.desc_lbl)

        self.feels_lbl = tk.Label(self.root, text="", anchor="center",
                                  font=("Segoe UI", 9), bg=pal["bg"], fg=pal["fg_dim"])
        self._reg(self.feels_lbl, bg="bg", fg="fg_dim")
        self._feels_win = self.canvas.create_window(self.w // 2, 272,
                                                    window=self.feels_lbl)

        # Sunrise / sunset
        self.sun_lbl = tk.Label(self.root, text="", anchor="center",
                                font=("Segoe UI", 9), bg=pal["bg"], fg=pal["fg_dim"])
        self._reg(self.sun_lbl, bg="bg", fg="fg_dim")
        self._sun_win = self.canvas.create_window(self.w // 2, 294,
                                                  window=self.sun_lbl)

        # Detail panels: humidity + wind
        inner = tk.Frame(self.root, bg=pal["bg_alt"])
        self._reg(inner, bg="bg_alt")
        self._detail_win = self.canvas.create_window(
            20, 314, anchor="nw", window=inner, width=w, height=84)
        self.hum_val = tk.Label(inner, text="--%", font=("Segoe UI", 10, "bold"),
                                bg=pal["bg_alt"], fg=pal["fg"])
        self._reg(self.hum_val, bg="bg_alt", fg="fg")
        self.wind_val = tk.Label(inner, text="-- km/h", font=("Segoe UI", 10, "bold"),
                                 bg=pal["bg_alt"], fg=pal["fg"])
        self._reg(self.wind_val, bg="bg_alt", fg="fg")
        inner.grid_columnconfigure(0, weight=1)
        inner.rowconfigure((0, 1), weight=1)
        labels = [("Humidity", self.hum_val), ("Wind", self.wind_val)]
        for row, (name, valw) in enumerate(labels):
            name_lbl = tk.Label(inner, text=name, font=("Segoe UI", 9), bg=pal["bg_alt"],
                                fg=pal["fg_dim"])
            self._reg(name_lbl, bg="bg_alt", fg="fg_dim")
            name_lbl.grid(row=row, column=0, padx=(12, 0), sticky="w")
            valw.grid(row=row, column=1, padx=(0, 12), sticky="e")

        # Forecast row: next hours
        fc_title = tk.Label(self.root, text="NEXT HOURS", anchor="w",
                            font=("Segoe UI", 8, "bold"), bg=pal["bg"], fg=pal["fg_dim"])
        self._reg(fc_title, bg="bg", fg="fg_dim")
        self._fc_title_win = self.canvas.create_window(
            20, 416, anchor="nw", window=fc_title)

        self.fc_time, self.fc_icon, self.fc_temp = [], [], []
        self._fc_cols = []   # list of per-column canvas item id lists [time, icon, temp]
        fw = w / 4
        for i in range(4):
            xc = 20 + fw * i + fw / 2
            t = tk.Label(self.root, text="", font=("Segoe UI", 8), bg=pal["bg"], fg=pal["fg_dim"])
            ic = tk.Label(self.root, text="", font=("Segoe UI Emoji", 14), bg=pal["bg"], fg=pal["fg"])
            tp = tk.Label(self.root, text="", font=("Segoe UI", 10, "bold"), bg=pal["bg"], fg=pal["fg"])
            self._reg(t, bg="bg", fg="fg_dim")
            self._reg(ic, bg="bg", fg="fg")
            self._reg(tp, bg="bg", fg="fg")
            self._fc_cols.append([self.canvas.create_window(xc, 444, window=t),
                                  self.canvas.create_window(xc, 472, window=ic),
                                  self.canvas.create_window(xc, 500, window=tp)])
            self.fc_time.append(t); self.fc_icon.append(ic); self.fc_temp.append(tp)

        # 5-day forecast row
        self.d5_day, self.d5_icon, self.d5_temp = [], [], []
        self._d5_cols = []   # list of per-column canvas item id lists [day, icon, temp]
        dw = w / 5
        for i in range(5):
            xc = 20 + dw * i + dw / 2
            day = tk.Label(self.root, text="", font=("Segoe UI", 8), bg=pal["bg"], fg=pal["fg_dim"])
            ic = tk.Label(self.root, text="", font=("Segoe UI Emoji", 14), bg=pal["bg"], fg=pal["fg"])
            tp = tk.Label(self.root, text="", font=("Segoe UI", 9, "bold"), bg=pal["bg"], fg=pal["fg"])
            self._reg(day, bg="bg", fg="fg_dim")
            self._reg(ic, bg="bg", fg="fg")
            self._reg(tp, bg="bg", fg="fg")
            self._d5_cols.append([self.canvas.create_window(xc, 530, window=day),
                                  self.canvas.create_window(xc, 558, window=ic),
                                  self.canvas.create_window(xc, 586, window=tp)])
            self.d5_day.append(day); self.d5_icon.append(ic); self.d5_temp.append(tp)

        self.time_lbl = tk.Label(self.root, text="", anchor="center",
                                 font=("Segoe UI", 8), bg=pal["bg"], fg=pal["fg_dim"])
        self._reg(self.time_lbl, bg="bg", fg="fg_dim")
        self._time_win = self.canvas.create_window(self.w // 2, self.h - 16,
                                                   window=self.time_lbl)

        # Position everything based on current size (idempotent)
        self._layout()

    def _layout(self):
        """Reposition every element for the current self.w / self.h."""
        w, h = self.w, self.h
        inner_w = w - 40                    # panel/margin width used everywhere
        cx = w // 2                        # horizontal center for top elements

        # Background card
        self.canvas.coords(self._bg_id, *self._round_rect_pts(6, 6, w - 6, h - 6, 18))

        # Header: location label + refresh/unit buttons
        self.canvas.coords(self._loc_win, 20, 22)
        self.canvas.itemconfigure(self._loc_win, width=inner_w - 138)
        self.canvas.coords(self._refresh_win, w - 34, 28)
        self.canvas.coords(self._min_win, w - 102, 28)
        self.canvas.coords(self._unit_win, w - 68, 28)

        # Top block (centered column)
        for item, y in ((self._icon_win, 120), (self._temp_win, 205),
                        (self._desc_win, 248), (self._feels_win, 272),
                        (self._sun_win, 294)):
            self.canvas.coords(item, cx, y)

        # Detail panels (humidity + wind)
        self.canvas.coords(self._detail_win, 20, 314)
        self.canvas.itemconfigure(self._detail_win, width=inner_w, height=84)

        # NEXT HOURS title + 4 hourly columns spanning inner_w
        self.canvas.coords(self._fc_title_win, 20, 416)
        fw = inner_w / 4
        for i, col in enumerate(self._fc_cols):
            xc = 20 + fw * i + fw / 2
            self.canvas.coords(col[0], xc, 444)   # time
            self.canvas.coords(col[1], xc, 472)   # icon
            self.canvas.coords(col[2], xc, 500)   # temp

        # 5 daily columns spanning inner_w
        dw = inner_w / 5
        for i, col in enumerate(self._d5_cols):
            xc = 20 + dw * i + dw / 2
            self.canvas.coords(col[0], xc, 530)   # day
            self.canvas.coords(col[1], xc, 558)   # icon
            self.canvas.coords(col[2], xc, 586)   # temp

        # Footer ("Updated …") anchored to the bottom
        self.canvas.coords(self._time_win, cx, h - 16)

    def _bind_events(self):
        # Drag to move / drag edges & corner to resize (frameless window)
        for tgt in (self.root, self.canvas):
            tgt.bind("<Button-1>", self._drag_start)
            tgt.bind("<B1-Motion>", self._drag_move)
            tgt.bind("<ButtonRelease-1>", self._drag_end)
            tgt.bind("<Motion>", self._hover_cursor)
            tgt.bind("<Leave>", lambda e: self.root.config(cursor=""))
        # Right-click menu
        pal = self.pal
        self.menu = tk.Menu(self.root, tearoff=0, bg=pal["bg_alt"], fg=pal["fg"],
                            activebackground=pal["accent"], activeforeground=pal["active_fg"])
        self.menu.add_command(label="Refresh now", command=self.refresh)
        self.menu.add_command(label="Toggle theme", command=self._toggle_theme)
        self.menu.add_separator()
        if _PYSTRAY_OK:
            self.menu.add_command(label="Minimize to Tray",
                                  command=self._minimize_to_tray)
        self.menu.add_command(label="Close widget", command=self.root.destroy)
        self.root.bind("<Button-3>", self._show_menu)
        # Double-click = refresh
        self.root.bind("<Double-Button-1>", lambda e: self.refresh())

    # ---------- Resize / move ----------
    def _resize_zone(self, x, y):
        """Which resize zone (if any) contains point (x, y) in widget coords."""
        near_r = x >= self.w - RESIZE_MARGIN
        near_b = y >= self.h - RESIZE_MARGIN
        if near_r and near_b:
            return "se"                          # bottom-right corner
        if near_r:
            return "e"                           # right edge
        if near_b:
            return "s"                           # bottom edge
        return None

    def _hover_cursor(self, e):
        zone = self._resize_zone(e.x, e.y)
        cur = {"se": "size_nw_se", "e": "sb_h_double_arrow",
               "s": "sb_v_double_arrow"}.get(zone, "")
        self.root.config(cursor=cur)

    def _apply_resize(self, nw, nh):
        """Apply a new widget size: state, window geometry, canvas, layout."""
        self.w, self.h = max(MIN_W, nw), max(MIN_H, nh)
        self.root.geometry(f"{self.w}x{self.h}")   # keep top-left anchor
        self.canvas.config(width=self.w, height=self.h)
        self._layout()

    def _drag_start(self, e):
        zone = self._resize_zone(e.x, e.y)
        if zone:
            self._resize = (zone, e.x_root, e.y_root, self.w, self.h)
        else:
            self._dx, self._dy = e.x, e.y

    def _drag_move(self, e):
        if self._resize is None:                 # plain drag-to-move
            x = self.root.winfo_x() + e.x - self._dx
            y = self.root.winfo_y() + e.y - self._dy
            self.root.geometry(f"+{x}+{y}")
            return
        zone, sx, sy, sw, sh = self._resize
        nw, nh = sw, sh                          # right/bottom edge drag only
        if zone in ("e", "se"):
            nw = sw + (e.x_root - sx)
        if zone in ("s", "se"):
            nh = sh + (e.y_root - sy)
        self._apply_resize(nw, nh)

    def _drag_end(self, e):
        self._resize = None
        self._save_geometry()

    def _save_geometry(self):
        """Persist current size & position so the widget reopens exactly here."""
        self.settings.update(
            w=self.w, h=self.h,
            x=self.root.winfo_x(), y=self.root.winfo_y())
        save_settings(self.settings)

    def _show_menu(self, e):
        try: self.menu.tk_popup(e.x_root, e.y_root)
        finally: self.menu.grab_release()

    # ---------- Data ----------
    def refresh(self):
        threading.Thread(target=self._fetch_worker, daemon=True).start()

    def _fetch_worker(self):
        try:
            loc = fetch_location()
            wx = fetch_weather(loc["lat"], loc["lon"])
            save_cache(loc, wx)
            self.q.put(("ok", (loc, wx)))
        except (URLError, HTTPError, RuntimeError, KeyError, ValueError, OSError) as e:
            self.q.put(("err", str(e)))

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "ok":
                    self.render(*payload)
                else:
                    self._set_status(f"\u26a0 {payload[:40]}")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _auto_refresh(self):
        self.refresh()
        self.root.after(REFRESH_MS, self._auto_refresh)

    # ---------- Theme ----------
    def _toggle_theme(self):
        self.settings["theme"] = "light" if self.settings["theme"] == "dark" else "dark"
        save_settings(self.settings)
        self._apply_theme()

    def _apply_theme(self):
        """Re-apply the current palette to every themed widget, canvas card, and menu."""
        pal = self.pal = THEMES[self.settings["theme"]]
        self.canvas.itemconfigure(self._bg_id, fill=pal["bg"], outline=pal["outline"])
        for widget, roles in self._themed:
            try:
                widget.config(**{prop: pal[role] for prop, role in roles.items()})
            except tk.TclError:
                pass   # widget may be destroyed during teardown
        self.menu.config(bg=pal["bg_alt"], fg=pal["fg"],
                         activebackground=pal["accent"], activeforeground=pal["active_fg"])

    # ---------- Units ----------
    def _toggle_unit(self):
        self.settings["unit"] = "F" if self.settings["unit"] == "C" else "C"
        save_settings(self.settings)
        self.unit_btn.config(text=f"\u00b0{self.settings['unit']}")
        if getattr(self, "data", None):
            loc, wx = self.data["location"], self.data["weather"]
            self.render(loc, wx)

    def _temp_u(self, t_c):
        """Celsius -> current display unit (int)."""
        return round(t_c * 9 / 5 + 32) if self.settings["unit"] == "F" else round(t_c)

    def _wind_text(self, kmh):
        if self.settings["unit"] == "F":
            return f"{round(kmh * 0.621371)} mph"
        return f"{kmh} km/h \u00b7 {round(kmh * 0.54)} kn"

    # ---------- Rendering ----------
    def render(self, loc, wx):
        icons = _icons(wx["is_day"])
        icon, desc = icons.get(wx["code"], ("\u26C5", "Unknown"))
        self.loc_lbl.config(text=f"\U0001F4CD  {loc['name']}")
        self._set_icon(self.icon_lbl, "hero", _icon_name(wx["code"], wx["is_day"]), icon)
        self.temp_lbl.config(text=f"{self._temp_u(wx['temp'])}\u00b0")
        self.desc_lbl.config(text=desc)
        self.feels_lbl.config(text=f"Feels like {self._temp_u(wx['feels'])}\u00b0{self.settings['unit']}")

        # Sunrise / sunset
        sr, ss = wx.get("sunrise"), wx.get("sunset")
        if sr and ss:
            self.sun_lbl.config(text=f"\U0001F305 {sr}     \U0001F307 {ss}")

        self.hum_val.config(text=f"{wx['humidity']}%")
        self.wind_val.config(text=self._wind_text(wx["wind"]))

        # Forecast row (next hours)
        fc = wx.get("forecast", [])
        icons_day, icons_night = _icons(True), _icons(False)
        for i in range(4):
            t_lbl, ic_lbl, tp_lbl = self.fc_time[i], self.fc_icon[i], self.fc_temp[i]
            if i < len(fc):
                f = fc[i]
                hour = int(f["time"][:2])
                day_icons = icons_day if 6 <= hour < 19 else icons_night
                ic, _d = day_icons.get(f["code"], ("\u26C5", ""))
                is_slot_day = 6 <= hour < 19
                self._set_icon(ic_lbl, "small",
                               _icon_name(f["code"], is_slot_day), ic)
                pop = f.get("pop")
                t_txt = f["time"] + (f" \u00b7 \U0001F4A7{pop}%" if pop and pop >= 30 else "")
                t_lbl.config(text=t_txt)
                tp_lbl.config(text=f"{self._temp_u(f['temp'])}\u00b0")
            else:
                t_lbl.config(text=""); ic_lbl.config(image="", text=""); tp_lbl.config(text="")
        # 5-day row (weekday / "Today", icon, max°/min°)
        daily = wx.get("daily5", [])
        day_icons = _icons(True)          # day icons read better on a daily strip
        today = datetime.now().date()
        for i in range(5):
            if i < len(daily):
                dd = datetime.strptime(daily[i]["date"], "%Y-%m-%d").date()
                ic, _d = day_icons.get(daily[i]["code"], ("\u26C5", ""))
                self.d5_day[i].config(text="Today" if dd == today else dd.strftime("%a"))
                self._set_icon(self.d5_icon[i], "small",
                               _icon_name(daily[i]["code"], True), ic)
                self.d5_temp[i].config(
                    text=f"{self._temp_u(daily[i]['tmax'])}\u00b0/"
                         f"{self._temp_u(daily[i]['tmin'])}\u00b0")
            else:
                self.d5_day[i].config(text="")
                self.d5_icon[i].config(image="", text="")
                self.d5_temp[i].config(text="")

        try:
            t = datetime.fromisoformat(wx["time"])
            self.time_lbl.config(text=f"Updated {t.strftime('%H:%M')} \u00b7 local time")
        except Exception:
            self.time_lbl.config(text="")

    def _set_status(self, text):
        self.loc_lbl.config(text=text)

    # ---------- System tray ----------
    def _tray_icon_path(self):
        """PNG path for the tray icon: current weather icon, else partly_cloudy_day."""
        name = None
        wx = (self.data or {}).get("weather")
        if wx:
            name = _icon_name(wx.get("code", 2), wx.get("is_day", True))
        for cand in ([name] if name else []) + ["partly_cloudy_day"]:
            path = os.path.join(ICONS_DIR, f"{cand}.png")
            if os.path.exists(path):
                return path
        return None

    def _log_tray_error(self, msg):
        """Append a timestamped tray/pystray error to widget_err.log."""
        try:
            with open(ERR_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().isoformat(timespec='seconds')}] {msg}\n"
                        + traceback.format_exc() + "\n")
        except OSError:
            pass   # never let logging break the widget

    def _tray_image(self):
        """Valid 64x64 RGBA PIL.Image for the tray icon.

        Loads the current weather PNG (converted/resized), and falls back to a
        drawn blue circle if anything fails, so pystray always gets an image.
        """
        if not _PIL_OK:
            return None
        try:
            path = self._tray_icon_path()
            img = Image.open(path).convert("RGBA").resize((64, 64), Image.LANCZOS)
            # touch it once to confirm the image data is readable
            img.load()
            if img.size != (64, 64) or img.mode != "RGBA":
                raise ValueError(f"unexpected tray image {img.size} {img.mode}")
            return img
        except Exception as exc:
            self._log_tray_error(f"tray PNG failed, using drawn fallback: {exc}")
        # Fallback: 64x64 transparent canvas with a solid blue circle
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((2, 2, 61, 61), fill=(59, 91, 219, 255))
        return img

    def _minimize_to_tray(self):
        """Hide the window and show the tray icon (no-op without pystray).

        The pystray event loop runs in a daemon thread; the Tk window is only
        withdrawn once that thread has actually started. Any pystray failure is
        logged to widget_err.log and the window stays visible.
        """
        if not _PYSTRAY_OK:
            self._log_tray_error("pystray not available; cannot minimize to tray")
            return
        try:
            if self._tray_icon is None:
                img = self._tray_image()
                if img is None:
                    raise RuntimeError("no tray image available (Pillow missing)")
                self._tray_icon = pystray.Icon(
                    "weather_widget",
                    img,
                    "Weather Widget",
                    _Menu(
                        _MenuItem("Show Weather", self._tray_show, default=True),
                        _MenuItem("Quit", self._tray_quit),
                    ),
                )
                self._tray_thread = threading.Thread(
                    target=self._tray_icon.run, daemon=True)
                self._tray_thread.start()
                # Confirm the tray thread is alive before hiding the window
                deadline = time.monotonic() + 3.0
                while not self._tray_thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.05)
                if not self._tray_thread.is_alive():
                    raise RuntimeError("pystray tray thread failed to start")
            # Make sure the (persistent) icon is visible before hiding the window
            try:
                self._tray_icon.visible = True
            except Exception:
                pass
            self.root.withdraw()
        except Exception as exc:
            self._log_tray_error(f"pystray error: {exc}")

    def _tray_show(self):
        """pystray callback: marshal restore onto the Tk thread."""
        self.root.after(0, self._restore_from_tray)

    def _tray_quit(self):
        """pystray callback: marshal quit onto the Tk thread."""
        self.root.after(0, self._quit_all)

    def _restore_from_tray(self):
        # If the tray thread ever died, clear the icon so a fresh one is made
        if self._tray_thread is not None and not self._tray_thread.is_alive():
            self._tray_icon = None
            self._tray_thread = None
        # Never stop() the tray icon here -- only _quit_all() stops it, so the
        # single persistent pystray thread stays alive across minimize/restore.
        if self._tray_icon is not None:
            try:
                self._tray_icon.visible = False
            except Exception:
                pass
        self.root.deiconify()
        self.root.lift()

    def _quit_all(self):
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self._tray_icon = None       # pystray.Icon, created on first minimize
        self._tray_thread = None     # persistent pystray event-loop thread
        self.root.mainloop()


def main():
    """Entry point for the installed `pi-weather-widget` command."""
    WeatherWidget().run()


if __name__ == "__main__":
    main()
