from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import sys
from tkinter import Event, TclError, Tk


APP_USER_MODEL_ID = 'QzzTools.IcoDownloader'
GA_ROOT = 2
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10
WM_SETICON = 0x80
WM_GETICON = 0x7F
ICON_METRICS = ((0, 49, 50), (1, 11, 12))  # ICON_SMALL, then ICON_BIG


def configure_windows_process() -> None:
    if sys.platform != 'win32':
        return

    # Set the process identity and DPI mode before Tk creates any HWND.
    ctypes.windll.user32.SetProcessDPIAware()
    set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
    set_app_id.argtypes = (wintypes.LPCWSTR,)
    set_app_id.restype = wintypes.LONG
    set_app_id(APP_USER_MODEL_ID)


def set_window_icons(root: Tk, icon_path: Path) -> None:
    if sys.platform != 'win32':
        return

    filename = str(icon_path.resolve())
    try:
        root.iconbitmap(default=filename)
    except TclError:
        # Tk's older ICO reader can fail on assets the Windows loader handles.
        pass

    user32 = ctypes.windll.user32
    get_ancestor = user32.GetAncestor
    get_ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    get_ancestor.restype = wintypes.HWND
    load_image = user32.LoadImageW
    load_image.argtypes = (
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    )
    load_image.restype = wintypes.HICON
    send_message = user32.SendMessageW
    send_message.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    send_message.restype = ctypes.c_ssize_t
    is_window = user32.IsWindow
    is_window.argtypes = (wintypes.HWND,)
    is_window.restype = wintypes.BOOL
    destroy_icon = user32.DestroyIcon
    destroy_icon.argtypes = (wintypes.HICON,)
    destroy_icon.restype = wintypes.BOOL

    get_dpi = getattr(user32, 'GetDpiForWindow', None)
    metric_for_dpi = getattr(user32, 'GetSystemMetricsForDpi', None)
    if get_dpi and metric_for_dpi:
        get_dpi.argtypes = (wintypes.HWND,)
        get_dpi.restype = wintypes.UINT
        metric_for_dpi.argtypes = (ctypes.c_int, wintypes.UINT)
        metric_for_dpi.restype = ctypes.c_int

    owned_icons: dict[int, int] = {}
    window = None

    def install(event: Event | None = None) -> None:
        nonlocal window
        if event is not None and event.widget is not root:
            return
        child = root.winfo_id()
        wrapper = get_ancestor(child, GA_ROOT)
        if not wrapper or wrapper in (child, window):
            return

        window = wrapper
        dpi = get_dpi(window) if get_dpi and metric_for_dpi else 0
        for role, width_metric, height_metric in ICON_METRICS:
            handle = owned_icons.get(role)
            if handle is None:
                if dpi:
                    width = metric_for_dpi(width_metric, dpi)
                    height = metric_for_dpi(height_metric, dpi)
                else:
                    width = user32.GetSystemMetrics(width_metric)
                    height = user32.GetSystemMetrics(height_metric)
                handle = load_image(None, filename, IMAGE_ICON, width, height, LR_LOADFROMFILE)
                if not handle:
                    continue
                owned_icons[role] = handle
            send_message(window, WM_SETICON, role, handle)

    def release(event: Event) -> None:
        if event.widget is not root:
            return
        for role, handle in owned_icons.items():
            if window and is_window(window) and send_message(window, WM_GETICON, role, 0) == handle:
                send_message(window, WM_SETICON, role, 0)
            destroy_icon(handle)
        owned_icons.clear()

    # Set icons on the native outer window after Tk creates its caption.
    root.bind('<Map>', install, add='+')
    root.bind('<Destroy>', release, add='+')
    install()
