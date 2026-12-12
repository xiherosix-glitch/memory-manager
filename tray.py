"""작업 표시줄 트레이 아이콘 + 윈도우 알림 — 외부 패키지 없이 Win32 API(ctypes)로 구현."""

import ctypes
import queue
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
shell32 = ctypes.WinDLL("shell32")
kernel32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

CLASS_NAME = "MemoryManagerTrayWindow"
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
WM_TRAY = WM_APP + 1
WM_SHOW_REQUEST = WM_APP + 2  # 다른 실행 인스턴스가 "창 보여줘" 요청할 때
NIN_BALLOONUSERCLICK = 0x0405

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_WARNING = 0x1, 0x2

MF_STRING, MF_CHECKED, MF_SEPARATOR = 0x0, 0x8, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80

CMD_OPEN, CMD_CLEAN, CMD_ALERTS, CMD_WIDGET, CMD_AUTO, CMD_AUTOSTART, CMD_QUIT = 1, 2, 3, 4, 5, 6, 9


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 1)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.LPVOID]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.ChangeWindowMessageFilterEx.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.DWORD, wintypes.LPVOID]
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
gdi32.CreateFontW.restype = wintypes.HFONT
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def _hex_rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def make_percent_icon(value: int, bg: str, fg: str, size: int = 32):
    """둥근 사각형 배경에 숫자를 그린 아이콘(HICON)을 만든다."""
    hdc = gdi32.CreateCompatibleDC(None)
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth, bmi.bmiHeader.biHeight = size, -size  # top-down
    bmi.bmiHeader.biPlanes, bmi.bmiHeader.biBitCount = 1, 32
    bits = ctypes.c_void_p()
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    px = (ctypes.c_uint32 * (size * size)).from_address(bits.value)

    r, g, b = _hex_rgb(bg)
    color = (r << 16) | (g << 8) | b
    rad = size // 5
    inside = []
    for y in range(size):
        for x in range(size):
            cx = min(max(x, rad), size - 1 - rad)
            cy = min(max(y, rad), size - 1 - rad)
            if (x - cx) ** 2 + (y - cy) ** 2 <= rad * rad:
                px[y * size + x] = color
                inside.append(y * size + x)
            else:
                px[y * size + x] = 0

    old_bm = gdi32.SelectObject(hdc, hbm)
    text = str(min(value, 99))
    font = gdi32.CreateFontW(-int(size * (0.72 if len(text) == 1 else 0.66)), 0, 0, 0, 800,
                             0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
    old_font = gdi32.SelectObject(hdc, font)
    gdi32.SetBkMode(hdc, 1)  # TRANSPARENT
    fr, fg_, fb = _hex_rgb(fg)
    gdi32.SetTextColor(hdc, (fb << 16) | (fg_ << 8) | fr)
    rect = wintypes.RECT(0, 0, size, size)
    user32.DrawTextW(hdc, text, -1, ctypes.byref(rect), 0x1 | 0x4 | 0x20)  # CENTER|VCENTER|SINGLELINE
    gdi32.GdiFlush()
    for i in inside:  # GDI 는 알파를 0 으로 남기므로 다시 불투명하게
        px[i] |= 0xFF000000

    gdi32.SelectObject(hdc, old_font)
    gdi32.SelectObject(hdc, old_bm)
    gdi32.DeleteObject(font)
    mask_bits = (ctypes.c_ubyte * (size * size // 8))()
    hmask = gdi32.CreateBitmap(size, size, 1, 1, mask_bits)
    info = ICONINFO(True, 0, 0, hmask, hbm)
    hicon = user32.CreateIconIndirect(ctypes.byref(info))
    gdi32.DeleteObject(hmask)
    gdi32.DeleteObject(hbm)
    gdi32.DeleteDC(hdc)
    return hicon


def signal_existing_instance() -> bool:
    """이미 실행 중인 인스턴스가 있으면 창을 띄우라고 알리고 True."""
    hwnd = user32.FindWindowW(CLASS_NAME, None)
    if hwnd:
        user32.PostMessageW(hwnd, WM_SHOW_REQUEST, 0, 0)
        return True
    return False


class TrayIcon:
    """별도 스레드에서 메시지 루프를 돌린다. UI 스레드로는 events 큐로만 전달한다."""

    def __init__(self, tooltip="메모리 관리자"):
        self.events = queue.Queue()
        self.alerts_enabled = True
        self.widget_enabled = True
        self.auto_enabled = True
        self.autostart_enabled = False
        self.hwnd = None
        self.hicon = None
        self.taskbar_created = 0  # 창 생성 중에도 메시지가 오므로 미리 정의
        self._tip = tooltip
        self._ready = threading.Event()
        self._proc = WNDPROC(self._wndproc)  # GC 방지용으로 참조 유지
        self.ok = False
        threading.Thread(target=self._run, daemon=True).start()
        self._ready.wait(5)

    # ── 스레드 내부 ──
    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = CLASS_NAME
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, CLASS_NAME, "메모리 관리자 트레이", 0, 0, 0, 0, 0,
                                           None, None, hinst, None)
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        if self.hwnd:
            for m in (WM_SHOW_REQUEST, self.taskbar_created):  # 권한이 다른 인스턴스에서도 받도록
                user32.ChangeWindowMessageFilterEx(self.hwnd, m, 1, None)
            self.hicon = make_percent_icon(0, "#4c9aff", "#0b1220")
            self.ok = self._notify(NIM_ADD, NIF_MESSAGE | NIF_ICON | NIF_TIP)
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _nid(self, flags):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd, nid.uID, nid.uFlags = self.hwnd, 1, flags
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = self._tip[:127]
        return nid

    def _notify(self, op, flags):
        return bool(shell32.Shell_NotifyIconW(op, ctypes.byref(self._nid(flags))))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            ev = lparam & 0xFFFF
            if ev in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                self.events.put("show")
            elif ev == WM_RBUTTONUP:
                self._menu()
            return 0
        if msg == WM_SHOW_REQUEST:
            self.events.put("show")
            return 0
        if msg == self.taskbar_created and msg:  # 탐색기 재시작 시 아이콘 다시 등록
            self._notify(NIM_ADD, NIF_MESSAGE | NIF_ICON | NIF_TIP)
            return 0
        if msg == WM_CLOSE:
            self._notify(NIM_DELETE, 0)
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _menu(self):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "창 열기")
        user32.AppendMenuW(menu, MF_STRING, CMD_CLEAN, "⚡ 메모리 정리")
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if self.widget_enabled else 0), CMD_WIDGET,
                           "미니 위젯 (항상 위)")
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if self.auto_enabled else 0), CMD_AUTO, "자동 정리")
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if self.alerts_enabled else 0), CMD_ALERTS,
                           "메모리 부족 알림")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if self.autostart_enabled else 0), CMD_AUTOSTART,
                           "Windows 시작 시 자동 실행")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "종료")
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                                    pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        name = {CMD_OPEN: "show", CMD_CLEAN: "clean", CMD_ALERTS: "toggle_alerts", CMD_WIDGET: "toggle_widget", CMD_AUTO: "toggle_auto", CMD_AUTOSTART: "toggle_autostart", CMD_QUIT: "quit"}.get(cmd)
        if name:
            self.events.put(name)

    # ── UI 스레드에서 호출 ──
    def update(self, percent: int, bg: str, fg: str, tooltip: str):
        if not self.ok:
            return
        new = make_percent_icon(percent, bg, fg)
        old, self.hicon, self._tip = self.hicon, new, tooltip
        self._notify(NIM_MODIFY, NIF_ICON | NIF_TIP)
        if old:
            user32.DestroyIcon(old)

    def balloon(self, title: str, text: str, warning=False):
        if not self.ok:
            return
        nid = self._nid(NIF_INFO)
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        nid.dwInfoFlags = NIIF_WARNING if warning else NIIF_INFO
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def close(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
