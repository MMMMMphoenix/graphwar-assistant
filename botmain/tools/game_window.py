"""Drive the Java game window for testing (click, type, screenshot, geometry).

This is a test harness, not part of the assistant. The assistant never clicks
or types on its own: it only reads the screen and, by default, hands the
recommendation to a human. This tool exists so that a match can be set up
reproducibly while perception and calibration are being developed.

Why the click code looks unusual
--------------------------------
The Java frame is DPI-unaware while this process is DPI-aware. Windows
virtualises screen coordinates for the unaware window, so a real cursor click
at client position (x, y) does not arrive at AWT as (x, y) and the click lands
somewhere else. AWT hit-tests on the coordinates carried by the window
message, so posting WM_LBUTTONDOWN/WM_LBUTTONUP with CLIENT coordinates is
exact and does not depend on the cursor, focus, or display scaling.

Usage (run from botmain):

    py -3 tools/game_window.py info
    py -3 tools/game_window.py shot debug/menu
    py -3 tools/game_window.py click 395 440
    py -3 tools/game_window.py postclick 315 500
    py -3 tools/game_window.py type botroom
    py -3 tools/game_window.py type "2*sin(0.3*x)"
    py -3 tools/game_window.py paste "2*sin(0.3*(x - 3.2))"

``type`` supports ASCII letters, digits, spaces, and the formula characters
``!@#$%^&*()_+-=[]{};:'"<>,.?/\\|`~``.  It sends virtual-key events, so it
follows the active keyboard layout.  The installed layout is Chinese with an
IME, which swallows or composes letters (``x`` is especially likely to start a
pinyin syllable) and even eats Ctrl+A/Ctrl+V.  Both ``type`` and ``paste``
therefore first attach the US layout to the game window with
``WM_INPUTLANGCHANGEREQUEST``; the switch is per-window, not system-wide.
Neither command presses Enter or clicks the fire button.

Coordinates for both click commands are capture coordinates, i.e. pixels in the
image written by ``shot`` (which are AWT logical client pixels). This process is
DPI-aware while the Java frame is not, so the frame is stretched on screen by
the system DPI scale. ``click`` converts capture coordinates to physical screen
pixels before moving the cursor. On this machine the scale is 1.5, and posted
mouse messages (``postclick``) are ignored by the current Java build; keep it
only as a diagnostic.
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

import cv2
import win32api

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.perception import window_capture as wc  # noqa: E402

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_A = 0x41
VK_V = 0x56
VK_DELETE = 0x2E
VK_OEM_1 = 0xBA      # ; :
VK_OEM_PLUS = 0xBB   # = +
VK_OEM_COMMA = 0xBC  # , <
VK_OEM_MINUS = 0xBD  # - _
VK_OEM_PERIOD = 0xBE # . >
VK_OEM_2 = 0xBF      # / ?
VK_OEM_3 = 0xC0      # ` ~
VK_OEM_4 = 0xDB      # [ {
VK_OEM_5 = 0xDC      # \ |
VK_OEM_6 = 0xDD      # ] }
VK_OEM_7 = 0xDE      # ' "

# character -> (virtual key, needs Shift)
UNSHIFTED = {
    **{c: 0x41 + i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")},
    **{str(d): 0x30 + d for d in range(10)},
    " ": 0x20,
    "-": VK_OEM_MINUS,
    "=": VK_OEM_PLUS,
    ".": VK_OEM_PERIOD,
    ",": VK_OEM_COMMA,
    "/": VK_OEM_2,
    ";": VK_OEM_1,
    "'": VK_OEM_7,
    "`": VK_OEM_3,
    "[": VK_OEM_4,
    "\\": VK_OEM_5,
    "]": VK_OEM_6,
}
SHIFTED = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5",
    "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "-", "+": "=", "<": ",", ">": ".", "?": "/",
    ":": ";", '"': "'", "~": "`", "{": "[", "|": "\\", "}": "]",
}

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_INPUTLANGCHANGEREQUEST = 0x0050


def key_sequence(text: str) -> list[tuple[int, bool]]:
    """Translate ASCII text into (virtual key, shift) events.

    This is deliberately a pure function so the mapping can be tested without
    sending keyboard events.  Only ASCII is supported; the formula box has no
    need for IME input.
    """
    sequence: list[tuple[int, bool]] = []
    for ch in text:
        if "a" <= ch.lower() <= "z" and ch.isalpha():
            sequence.append((0x41 + ord(ch.lower()) - ord("a"), ch.isupper()))
        elif ch in UNSHIFTED:
            sequence.append((UNSHIFTED[ch], False))
        elif ch in SHIFTED:
            base = SHIFTED[ch]
            sequence.append((UNSHIFTED[base], True))
        else:
            raise ValueError(f"unsupported character: {ch!r}")
    return sequence


def find_game_window() -> int:
    hwnd = wc.find_window("Graphwar")
    if hwnd is None:
        raise SystemExit("Graphwar window not found; start it with game/run.sh")
    return hwnd


def focus(hwnd: int) -> None:
    """Bring the window to the foreground, working around foreground lock."""
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    cur_thread = kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(fg_thread, cur_thread, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        user32.AttachThreadInput(fg_thread, cur_thread, False)
    time.sleep(0.4)


def client_origin(hwnd: int) -> tuple[int, int]:
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def dpi_scale() -> float:
    """Screen pixels per capture pixel for the (DPI-unaware) game frame."""
    try:
        return user32.GetDpiForSystem() / 96.0
    except AttributeError:  # pragma: no cover - pre-1607 Windows
        dc = user32.GetDC(0)
        try:
            return ctypes.windll.gdi32.GetDeviceCaps(dc, 88) / 96.0  # LOGPIXELSX
        finally:
            user32.ReleaseDC(0, dc)


def click(hwnd: int, x: int, y: int) -> None:
    """Real cursor click at capture coordinates (logical client pixels)."""
    focus(hwnd)
    ox, oy = client_origin(hwnd)
    scale = dpi_scale()
    user32.SetCursorPos(ox + round(x * scale), oy + round(y * scale))
    time.sleep(0.15)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
    time.sleep(0.5)


def click_capture(hwnd: int, x: int, y: int) -> None:
    """Real cursor click at screenshot pixels, without DPI scaling.

    ``click`` treats its coordinates as AWT logical pixels and multiplies by
    the system scale.  The PrintWindow screenshot is already a physical-size
    bitmap whose content is drawn at the top-left; Fire at screenshot
    ``(210, 713)`` was therefore sent to ``(327, 1116)``, off-screen, which
    opened the Windows Start menu.  Use this function for positions measured
    directly on a saved screenshot.
    """
    focus(hwnd)
    ox, oy = client_origin(hwnd)
    user32.SetCursorPos(ox + int(x), oy + int(y))
    time.sleep(0.15)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.5)


def post_click(hwnd: int, x: int, y: int) -> None:
    """Click by posting client coordinates straight to the window.

    Preferred for the Java frame: immune to DPI virtualisation, focus, and the
    cursor being somewhere else.
    """
    lparam = (y << 16) | (x & 0xFFFF)
    user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lparam)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, lparam)  # MK_LBUTTON
    time.sleep(0.05)
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam)
    time.sleep(0.5)


def type_text(text: str) -> None:
    try:
        sequence = key_sequence(text)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    for vk, shift in sequence:
        if shift:
            win32api.keybd_event(VK_SHIFT, 0, 0, 0)
            time.sleep(0.02)
        win32api.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
        win32api.keybd_event(vk, 0, 2, 0)
        if shift:
            time.sleep(0.02)
            win32api.keybd_event(VK_SHIFT, 0, 2, 0)
        time.sleep(0.05)


def _set_clipboard_text(text: str) -> None:
    """Put text on the clipboard.

    Done through ctypes rather than win32clipboard: on this machine
    ``win32clipboard.SetClipboardData`` kills the process with exit code 127
    (a missing entry point in the pywin32 build), silently and with no
    traceback.  The raw Win32 calls work.
    """
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.SetClipboardData.restype = wintypes.HANDLE

    data = (text + "\0").encode("utf-16-le")
    if not u32.OpenClipboard(None):
        raise OSError(ctypes.get_last_error(), "OpenClipboard failed")
    try:
        u32.EmptyClipboard()
        handle = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise OSError(ctypes.get_last_error(), "GlobalAlloc failed")
        pointer = k32.GlobalLock(handle)
        if not pointer:
            k32.GlobalFree(handle)
            raise OSError(ctypes.get_last_error(), "GlobalLock failed")
        ctypes.memmove(pointer, data, len(data))
        k32.GlobalUnlock(handle)
        if not u32.SetClipboardData(CF_UNICODETEXT, handle):
            k32.GlobalFree(handle)
            raise OSError(ctypes.get_last_error(), "SetClipboardData failed")
    finally:
        u32.CloseClipboard()


def use_english_layout(hwnd: int) -> None:
    """Attach the US keyboard layout to the game window.

    The installed layout is Chinese (0x0804) with an IME.  Even clipboard
    shortcuts are swallowed while the IME owns the window's input context, so
    switch this window (not the whole system) to en-US before typing/pasting.
    """
    hkl = user32.LoadKeyboardLayoutW("00000409", 1)  # KLF_ACTIVATE
    if not hkl:
        raise SystemExit("could not load the US keyboard layout")
    user32.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 0, hkl)
    time.sleep(0.2)


def _chord(modifier: int, key: int) -> None:
    win32api.keybd_event(modifier, 0, 0, 0)
    time.sleep(0.05)
    win32api.keybd_event(key, 0, 0, 0)
    time.sleep(0.05)
    win32api.keybd_event(key, 0, 2, 0)
    time.sleep(0.05)
    win32api.keybd_event(modifier, 0, 2, 0)
    time.sleep(0.1)


def paste_text(hwnd: int, text: str) -> None:
    """Replace the focused field's content without involving the keyboard IME.

    The game window is brought forward, switched to the US layout, and the
    field is expected to have been clicked already.  Ctrl+A selects the old
    formula and Ctrl+V inserts the new one from the clipboard.  Switching the
    layout matters: with the Chinese IME owning the window, even Ctrl+A and
    Ctrl+V are swallowed and the field looks unchanged.
    """
    focus(hwnd)
    use_english_layout(hwnd)
    _set_clipboard_text(text)
    _chord(VK_CONTROL, VK_A)
    _chord(VK_CONTROL, VK_V)
    time.sleep(0.3)


def fire_burst(hwnd: int, tag: str, count: int = 20, interval: float = 0.05) -> None:
    """Click Fire and save a burst of frames.

    The fired trajectory is animated and then cleared, so a single screenshot
    a second later usually catches only the crater.  Grab frames immediately
    after the click instead.
    """
    focus(hwnd)
    ox, oy = client_origin(hwnd)
    scale = dpi_scale()
    user32.SetCursorPos(ox + round(215 * scale), oy + round(530 * scale))
    time.sleep(0.1)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    out = ROOT / "debug" / "fireburst"
    out.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        img = wc.grab_client_bgr(hwnd)
        cv2.imwrite(str(out / f"{tag}-{i:02d}.png"), img)
        time.sleep(interval)
    print(out / f"{tag}-00.png", count)


def save(tag: str) -> Path:
    img = wc.grab_client_bgr(find_game_window())
    path = ROOT / "debug" / f"{tag}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)
    print(path, img.shape)
    return path


def info() -> None:
    hwnd = find_game_window()
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    ox, oy = client_origin(hwnd)
    img = wc.grab_client_bgr(hwnd)
    print(
        f"hwnd={hwnd} client={rect.right - rect.left}x{rect.bottom - rect.top} "
        f"origin=({ox},{oy}) capture={img.shape[1]}x{img.shape[0]}"
    )


def main(argv: list[str]) -> None:
    if len(argv) < 2:
        raise SystemExit(__doc__)
    cmd = argv[1]
    hwnd = find_game_window()

    if cmd == "info":
        info()
    elif cmd == "shot":
        save(argv[2])
    elif cmd == "click":
        click(hwnd, int(argv[2]), int(argv[3]))
    elif cmd == "cclick":
        click_capture(hwnd, int(argv[2]), int(argv[3]))
    elif cmd == "postclick":
        post_click(hwnd, int(argv[2]), int(argv[3]))
    elif cmd == "type":
        focus(hwnd)
        use_english_layout(hwnd)
        type_text(argv[2])
    elif cmd == "paste":
        paste_text(hwnd, argv[2])
    elif cmd == "fireburst":
        fire_burst(hwnd, argv[2], int(argv[3]) if len(argv) > 3 else 20)
    else:
        raise SystemExit(f"unknown command: {cmd}")


if __name__ == "__main__":
    main(sys.argv)
