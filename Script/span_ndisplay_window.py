#!/usr/bin/env python3
"""Aplica _NET_WM_FULLSCREEN_MONITORS (EWMH) para estender a janela do nDisplay por múltiplas TVs no GNOME/Mutter."""

import ctypes
import os
import sys
import time

CLIENT_MESSAGE = 33
SUBSTRUCTURE_REDIRECT_MASK = 1 << 20
SUBSTRUCTURE_NOTIFY_MASK = 1 << 19
EWMH_MASK = SUBSTRUCTURE_REDIRECT_MASK | SUBSTRUCTURE_NOTIFY_MASK
ANY_PROPERTY_TYPE = 0


class XineramaScreenInfo(ctypes.Structure):
    _fields_ = [
        ("screen_number", ctypes.c_int),
        ("x_org", ctypes.c_short),
        ("y_org", ctypes.c_short),
        ("width", ctypes.c_short),
        ("height", ctypes.c_short),
    ]


class XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


class XEvent(ctypes.Union):
    _fields_ = [
        ("xclient", XClientMessageEvent),
        ("pad", ctypes.c_long * 24),
    ]


def setup_x11():
    x11 = ctypes.CDLL("libX11.so.6")
    xin = ctypes.CDLL("libXinerama.so.1")

    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XGetWindowProperty.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_long,
        ctypes.c_long,
        ctypes.c_int,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    x11.XGetWindowProperty.restype = ctypes.c_int
    x11.XFree.argtypes = [ctypes.c_void_p]
    x11.XSendEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_long,
        ctypes.POINTER(XEvent),
    ]
    x11.XSendEvent.restype = ctypes.c_int
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XGetGeometry.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
    ]
    x11.XGetGeometry.restype = ctypes.c_int
    x11.XTranslateCoordinates.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong),
    ]
    x11.XTranslateCoordinates.restype = ctypes.c_int

    xin.XineramaQueryScreens.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    xin.XineramaQueryScreens.restype = ctypes.POINTER(XineramaScreenInfo)
    return x11, xin


def get_ulong_property(x11, display, window, atom, max_items=1024):
    actual_type = ctypes.c_ulong()
    actual_format = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.c_void_p()
    status = x11.XGetWindowProperty(
        display,
        window,
        atom,
        0,
        max_items,
        0,
        ANY_PROPERTY_TYPE,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(nitems),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if status != 0 or not prop.value or actual_format.value != 32:
        if prop.value:
            x11.XFree(prop)
        return []
    arr = ctypes.cast(prop.value, ctypes.POINTER(ctypes.c_ulong))
    values = [arr[i] for i in range(nitems.value)]
    x11.XFree(prop)
    return values


def send_client_message(x11, display, root, window, msg_type, data):
    ev = XEvent()
    ev.xclient.type = CLIENT_MESSAGE
    ev.xclient.serial = 0
    ev.xclient.send_event = 1
    ev.xclient.display = display
    ev.xclient.window = window
    ev.xclient.message_type = msg_type
    ev.xclient.format = 32
    for i, val in enumerate(data[:5]):
        ev.xclient.data[i] = val
    x11.XSendEvent(display, root, 0, EWMH_MASK, ctypes.byref(ev))


def get_window_geometry(x11, display, root, window):
    r_win = ctypes.c_ulong()
    x = ctypes.c_int()
    y = ctypes.c_int()
    w = ctypes.c_uint()
    h = ctypes.c_uint()
    bw = ctypes.c_uint()
    depth = ctypes.c_uint()
    if not x11.XGetGeometry(
        display,
        window,
        ctypes.byref(r_win),
        ctypes.byref(x),
        ctypes.byref(y),
        ctypes.byref(w),
        ctypes.byref(h),
        ctypes.byref(bw),
        ctypes.byref(depth),
    ):
        return None
    rx = ctypes.c_int()
    ry = ctypes.c_int()
    child = ctypes.c_ulong()
    x11.XTranslateCoordinates(display, window, root, 0, 0, ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child))
    return (rx.value, ry.value, w.value, h.value)


def find_overlapping_monitors(x11, xin, display, win_x, win_y, res_x, res_y):
    n = ctypes.c_int(0)
    screens = xin.XineramaQueryScreens(display, ctypes.byref(n))
    if not screens or n.value <= 0:
        return None
    target_x2 = win_x + res_x
    target_y2 = win_y + res_y
    covered = []
    for i in range(n.value):
        s = screens[i]
        sx2 = s.x_org + s.width
        sy2 = s.y_org + s.height
        if s.x_org < target_x2 and sx2 > win_x and s.y_org < target_y2 and sy2 > win_y:
            covered.append((i, s.x_org, s.y_org, sx2, sy2))
    x11.XFree(screens)
    if len(covered) < 2:
        return None
    top_idx = min(covered, key=lambda m: m[2])[0]
    bottom_idx = max(covered, key=lambda m: m[4])[0]
    left_idx = min(covered, key=lambda m: m[1])[0]
    right_idx = max(covered, key=lambda m: m[3])[0]
    return (top_idx, bottom_idx, left_idx, right_idx)


def find_pid_window(x11, display, root, atom_client_list, atom_pid, target_pid):
    for wid in get_ulong_property(x11, display, root, atom_client_list):
        pids = get_ulong_property(x11, display, wid, atom_pid, max_items=4)
        if pids and int(pids[0]) == target_pid:
            return wid
    return None


def apply_span(x11, display, root, window, atoms, monitors):
    top_idx, bottom_idx, left_idx, right_idx = monitors
    send_client_message(
        x11,
        display,
        root,
        window,
        atoms["wm_state"],
        [0, atoms["max_horz"], atoms["max_vert"], 1, 0],
    )
    send_client_message(
        x11,
        display,
        root,
        window,
        atoms["fs_monitors"],
        [top_idx, bottom_idx, left_idx, right_idx, 1],
    )
    send_client_message(
        x11,
        display,
        root,
        window,
        atoms["wm_state"],
        [1, atoms["fullscreen"], 0, 1, 0],
    )
    x11.XFlush(display)


def main():
    if len(sys.argv) != 6:
        print("Uso: span_ndisplay_window.py <pid> <win_x> <win_y> <res_x> <res_y>", file=sys.stderr)
        return 1

    target_pid = int(sys.argv[1])
    win_x, win_y, res_x, res_y = (int(v) for v in sys.argv[2:6])

    x11, xin = setup_x11()
    display = x11.XOpenDisplay(None)
    if not display:
        print("[span_ndisplay_window] Falha ao abrir DISPLAY X11.", file=sys.stderr)
        return 1

    try:
        monitors = find_overlapping_monitors(x11, xin, display, win_x, win_y, res_x, res_y)
        if monitors is None:
            return 0

        root = x11.XDefaultRootWindow(display)
        atoms = {
            "client_list": x11.XInternAtom(display, b"_NET_CLIENT_LIST", 0),
            "pid": x11.XInternAtom(display, b"_NET_WM_PID", 0),
            "wm_state": x11.XInternAtom(display, b"_NET_WM_STATE", 0),
            "max_horz": x11.XInternAtom(display, b"_NET_WM_STATE_MAXIMIZED_HORZ", 0),
            "max_vert": x11.XInternAtom(display, b"_NET_WM_STATE_MAXIMIZED_VERT", 0),
            "fullscreen": x11.XInternAtom(display, b"_NET_WM_STATE_FULLSCREEN", 0),
            "fs_monitors": x11.XInternAtom(display, b"_NET_WM_FULLSCREEN_MONITORS", 0),
        }

        window = None
        deadline = time.monotonic() + 180.0
        while time.monotonic() < deadline:
            if not os.path.exists(f"/proc/{target_pid}"):
                return 0
            window = find_pid_window(x11, display, root, atoms["client_list"], atoms["pid"], target_pid)
            if window:
                break
            time.sleep(0.5)

        if not window:
            print(f"[span_ndisplay_window] Janela do PID {target_pid} não encontrada em 180s.", file=sys.stderr)
            return 0

        apply_span(x11, display, root, window, atoms, monitors)
        enforce_until = time.monotonic() + 15.0
        while time.monotonic() < enforce_until:
            if not os.path.exists(f"/proc/{target_pid}"):
                return 0
            time.sleep(1.0)
            geom = get_window_geometry(x11, display, root, window)
            if geom != (win_x, win_y, res_x, res_y):
                apply_span(x11, display, root, window, atoms, monitors)

        final_geom = get_window_geometry(x11, display, root, window)
        print(
            f"[span_ndisplay_window] Janela 0x{window:x} monitores(T,B,L,R)={monitors} geometria={final_geom}",
            flush=True,
        )
        return 0
    finally:
        x11.XCloseDisplay(display)


if __name__ == "__main__":
    sys.exit(main())
