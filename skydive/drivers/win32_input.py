"""Native 64-bit safe Win32 SendInput driver with Unicode typing and takeover detection."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import math
import sys
import time

from .base import InputDriver, UserTakeoverInterrupt, launch_target

# 64-bit safe pointer-sized unsigned integer for INPUT.dwExtraInfo
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

WHEEL_DELTA = 120
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_uint32),
        ("wParamL", ctypes.c_uint16),
        ("wParamH", ctypes.c_uint16),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("_union", _INPUT_UNION),
    ]


VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "bs": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "super": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "menu": 0x5D,
    "volumemute": 0xAD,
    "volumedown": 0xAE,
    "volumeup": 0xAF,
}
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = 0x6F + _i
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_c] = ord(_c.upper())
for _d in "0123456789":
    VK_MAP[_d] = ord(_d)

EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D}

SPEED_DURATIONS_S: dict[str, float] = {
    "slow": 0.55,
    "normal": 0.24,
    "fast": 0.09,
    "instant": 0.0,
}

TAKEOVER_THRESHOLD_PX = 45.0


def _ease_out_cubic(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def _utf16_code_units(text: str) -> list[int]:
    """Encode Python str into UTF-16LE uint16 code units (handles Spanish accents + emoji surrogates)."""
    raw = text.encode("utf-16-le")
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]


class Win32InputDriver(InputDriver):
    """Direct Win32 SendInput implementation (requires sys.platform == 'win32')."""

    def __init__(self, mouse_speed: str = "normal") -> None:
        super().__init__(mouse_speed=mouse_speed)
        if sys.platform != "win32":
            raise RuntimeError("Win32InputDriver solo funciona en Windows.")
        self._user32 = ctypes.windll.user32
        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT
        self._user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        self._user32.GetCursorPos.restype = wintypes.BOOL
        self._user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        self._user32.SetCursorPos.restype = wintypes.BOOL
        self._user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        self._user32.GetSystemMetrics.restype = ctypes.c_int
        self._last_expected_pos: tuple[int, int] | None = None

    def _send(self, inputs: list[INPUT]) -> None:
        if not inputs:
            return
        arr = (INPUT * len(inputs))(*inputs)
        self._user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def get_cursor_pos(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        if not self._user32.GetCursorPos(ctypes.byref(pt)):
            return (0, 0)
        return (int(pt.x), int(pt.y))

    def _check_takeover(self) -> None:
        if self._last_expected_pos is None:
            return
        cur = self.get_cursor_pos()
        dist = math.hypot(cur[0] - self._last_expected_pos[0], cur[1] - self._last_expected_pos[1])
        if dist > TAKEOVER_THRESHOLD_PX:
            self._last_expected_pos = None
            raise UserTakeoverInterrupt("Detectado movimiento manual del ratón; SkyDive se ha pausado.")

    def _set_cursor_abs(self, x: int, y: int) -> None:
        vx = self._user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = self._user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = max(1, self._user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) - 1)
        vh = max(1, self._user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) - 1)
        norm_x = int(round((x - vx) * 65535.0 / vw))
        norm_y = int(round((y - vy) * 65535.0 / vh))
        norm_x = max(0, min(65535, norm_x))
        norm_y = max(0, min(65535, norm_y))
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=norm_x,
                dy=norm_y,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=0,
            ),
        )
        self._send([inp])
        self._last_expected_pos = (int(x), int(y))

    def move_to(self, x: int, y: int, check_takeover: bool = True) -> None:
        if check_takeover:
            self._check_takeover()
        start_x, start_y = self.get_cursor_pos()
        target_x, target_y = int(x), int(y)
        duration = SPEED_DURATIONS_S.get(self.mouse_speed, 0.24)
        if duration <= 0.0 or math.hypot(target_x - start_x, target_y - start_y) < 4:
            self._set_cursor_abs(target_x, target_y)
            return

        step_s = 0.011
        steps = max(2, int(duration / step_s))
        self._last_expected_pos = (start_x, start_y)
        for i in range(1, steps + 1):
            if check_takeover and i > 1:
                self._check_takeover()
            t = _ease_out_cubic(i / steps)
            nx = int(round(start_x + (target_x - start_x) * t))
            ny = int(round(start_y + (target_y - start_y) * t))
            self._set_cursor_abs(nx, ny)
            time.sleep(step_s)

    def _mouse_button_flags(self, button: str) -> tuple[int, int]:
        if button == "right":
            return MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
        if button == "middle":
            return MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
        return MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

    def click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> None:
        self.move_to(x, y, check_takeover=True)
        self._check_takeover()
        down, up = self._mouse_button_flags(button)
        for idx in range(max(1, min(3, clicks))):
            self._send(
                [
                    INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, down, 0, 0)),
                    INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, up, 0, 0)),
                ]
            )
            if idx + 1 < clicks:
                time.sleep(0.06)

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left") -> None:
        self.move_to(x1, y1, check_takeover=True)
        down, up = self._mouse_button_flags(button)
        self._send([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, down, 0, 0))])
        time.sleep(0.05)
        try:
            self.move_to(x2, y2, check_takeover=False)
        finally:
            time.sleep(0.04)
            self._send([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, up, 0, 0))])

    def scroll(self, x: int, y: int, dy: int) -> None:
        self.move_to(x, y, check_takeover=False)
        amount = int(dy) * WHEEL_DELTA
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(0, 0, amount & 0xFFFFFFFF, MOUSEEVENTF_WHEEL, 0, 0),
        )
        self._send([inp])

    def type_text(self, text: str, press_enter: bool = False) -> None:
        for ch in text:
            if ch == "\r":
                continue
            if ch == "\n":
                self.press_key("enter")
                time.sleep(0.015)
                continue
            if ch == "\t":
                self.press_key("tab")
                time.sleep(0.015)
                continue
            units = _utf16_code_units(ch)
            events: list[INPUT] = []
            for unit in units:
                events.append(
                    INPUT(
                        type=INPUT_KEYBOARD,
                        ki=KEYBDINPUT(wVk=0, wScan=unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0),
                    )
                )
            for unit in units:
                events.append(
                    INPUT(
                        type=INPUT_KEYBOARD,
                        ki=KEYBDINPUT(
                            wVk=0,
                            wScan=unit,
                            dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                            time=0,
                            dwExtraInfo=0,
                        ),
                    )
                )
            self._send(events)
            time.sleep(0.008)
        if press_enter:
            time.sleep(0.03)
            self.press_key("enter")

    def press_key(self, key: str) -> None:
        vk = VK_MAP.get(key.strip().lower())
        if vk is None:
            if len(key) == 1:
                self.type_text(key, press_enter=False)
            return
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._send(
            [
                INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=ext, time=0, dwExtraInfo=0)),
                INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=ext | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0),
                ),
            ]
        )

    def hotkey(self, keys: tuple[str, ...] | list[str]) -> None:
        vks = [VK_MAP[k.strip().lower()] for k in keys if k.strip().lower() in VK_MAP]
        if not vks:
            return
        downs = [
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=(KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0), time=0, dwExtraInfo=0),
            )
            for vk in vks
        ]
        ups = [
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(
                    wVk=vk,
                    wScan=0,
                    dwFlags=(KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0) | KEYEVENTF_KEYUP,
                    time=0,
                    dwExtraInfo=0,
                ),
            )
            for vk in reversed(vks)
        ]
        self._send(downs)
        time.sleep(0.03)
        self._send(ups)

    def open_target(self, target: str) -> str:
        self._last_expected_pos = None
        return launch_target(target)
