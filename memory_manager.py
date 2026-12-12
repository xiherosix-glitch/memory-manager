"""PC 메모리 관리자 — Windows 전용, 외부 패키지 없이 동작 (Python 표준 라이브러리 + Win32 API)."""

import ctypes
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from tkinter import messagebox, ttk

from tray import TrayIcon, signal_existing_instance

# ───────────────────────── Win32 API ─────────────────────────
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
shell32 = ctypes.WinDLL("shell32")

HANDLE = wintypes.HANDLE
SIZE_T = ctypes.c_size_t
INVALID_HANDLE_VALUE = HANDLE(-1).value

TH32CS_SNAPPROCESS = 0x2
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_ADJUST_PRIVILEGES = 0x20
TOKEN_QUERY = 0x8
SE_PRIVILEGE_ENABLED = 0x2

# NtSetSystemInformation(SystemMemoryListInformation, ...) 명령
SYSTEM_MEMORY_LIST_INFORMATION = 80
MEMORY_EMPTY_WORKING_SETS = 2
MEMORY_PURGE_STANDBY_LIST = 4


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", SIZE_T),
        ("WorkingSetSize", SIZE_T),
        ("QuotaPeakPagedPoolUsage", SIZE_T),
        ("QuotaPagedPoolUsage", SIZE_T),
        ("QuotaPeakNonPagedPoolUsage", SIZE_T),
        ("QuotaNonPagedPoolUsage", SIZE_T),
        ("PagefileUsage", SIZE_T),
        ("PeakPagefileUsage", SIZE_T),
        ("PrivateUsage", SIZE_T),
    ]


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]


kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = HANDLE
kernel32.Process32FirstW.argtypes = [HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = HANDLE
kernel32.CloseHandle.argtypes = [HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.K32GetProcessMemoryInfo.argtypes = [HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX), wintypes.DWORD]
kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
kernel32.K32EmptyWorkingSet.argtypes = [HANDLE]
kernel32.K32EmptyWorkingSet.restype = wintypes.BOOL
kernel32.TerminateProcess.argtypes = [HANDLE, wintypes.UINT]
kernel32.TerminateProcess.restype = wintypes.BOOL
kernel32.GetCurrentProcess.restype = HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = HANDLE
advapi32.OpenProcessToken.argtypes = [HANDLE, wintypes.DWORD, ctypes.POINTER(HANDLE)]
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)]
advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
advapi32.AdjustTokenPrivileges.argtypes = [HANDLE, wintypes.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES),
                                           wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL
ntdll.NtSetSystemInformation.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.ULONG]
ntdll.NtSetSystemInformation.restype = ctypes.c_long


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def enable_privilege(name: str) -> bool:
    token = HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, ctypes.byref(token)):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES(1, (LUID_AND_ATTRIBUTES * 1)(LUID_AND_ATTRIBUTES(luid, SE_PRIVILEGE_ENABLED)))
        ctypes.set_last_error(0)
        ok = advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
        return bool(ok) and ctypes.get_last_error() == 0  # 1300 = 권한 없음
    finally:
        kernel32.CloseHandle(token)


def memory_status() -> MEMORYSTATUSEX:
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return st


def list_processes():
    """[(pid, name, working_set, private_bytes)] — 접근 불가 프로세스는 메모리 None."""
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        return []
    result = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            pid = entry.th32ProcessID
            if pid != 0:
                ws = priv = None
                h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if h:
                    pmc = PROCESS_MEMORY_COUNTERS_EX()
                    pmc.cb = ctypes.sizeof(pmc)
                    if kernel32.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                        ws, priv = pmc.WorkingSetSize, pmc.PrivateUsage
                    kernel32.CloseHandle(h)
                result.append((pid, entry.szExeFile, ws, priv))
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return result


def trim_process(pid: int) -> bool:
    h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return False
    try:
        return bool(kernel32.K32EmptyWorkingSet(h))
    finally:
        kernel32.CloseHandle(h)


def kill_process(pid: int) -> bool:
    h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not h:
        return False
    try:
        return bool(kernel32.TerminateProcess(h, 1))
    finally:
        kernel32.CloseHandle(h)


def system_memory_command(cmd: int) -> bool:
    """관리자 전용: 시스템 전체 작업 집합 비우기 / 대기 목록 비우기."""
    enable_privilege("SeProfileSingleProcessPrivilege")
    enable_privilege("SeIncreaseQuotaPrivilege")
    val = ctypes.c_int(cmd)
    return ntdll.NtSetSystemInformation(SYSTEM_MEMORY_LIST_INFORMATION, ctypes.byref(val), ctypes.sizeof(val)) == 0


def fmt_bytes(n) -> str:
    if n is None:
        return "—"
    gb = n / 1024 ** 3
    return f"{gb:.2f} GB" if gb >= 1 else f"{n / 1024 ** 2:,.1f} MB"


# ───────────────────────── 설정 ─────────────────────────
SETTINGS_PATH = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "MemoryManager", "settings.json")
DEFAULT_SETTINGS = {"grouped": True, "alerts": True, "widget": True, "tray_promoted_for": [],
                    "auto_clean": True, "auto_clean_percent": 90}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def group_processes(rows):
    """[(name, [rows...], ws_sum|None, priv_sum|None)] — 같은 실행 파일 이름끼리 묶는다."""
    groups = {}
    for r in rows:
        groups.setdefault(r[1].lower(), []).append(r)
    out = []
    for items in groups.values():
        ws = [r[2] for r in items if r[2] is not None]
        pv = [r[3] for r in items if r[3] is not None]
        out.append((items[0][1], items, sum(ws) if ws else None, sum(pv) if pv else None))
    return out


# ───────────────────────── UI ─────────────────────────
BG = "#16181d"
PANEL = "#1f232a"
FG = "#e6e8eb"
MUTED = "#8b929c"
ACCENT = "#4c9aff"
WARN = "#f5a524"
DANGER = "#f2555a"
OK = "#3ecf8e"
FONT = "Malgun Gothic"
REFRESH_MS = 2000
HISTORY = 90

ALERT_PERCENT = 90          # 이 사용률 이상이
ALERT_SAMPLES = 30          # 연속 30회(= 1분) 이어지면 알림
ALERT_REARM_PERCENT = 85    # 이 아래로 내려가야 다시 알림 가능
ALERT_COOLDOWN_S = 10 * 60  # 알림 사이 최소 간격

AUTO_SAMPLES = 30           # 기준 이상이 1분 이어지면 자동 정리
AUTO_COOLDOWN_S = 15 * 60   # 자동 정리 사이 최소 간격 (악순환 방지)
AUTO_PERCENT_CHOICES = (80, 85, 90, 95)


def foreground_pid():
    pid = wintypes.DWORD()
    hwnd = user32.GetForegroundWindow()
    if hwnd:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def load_color(load):
    return DANGER if load >= 85 else WARN if load >= 70 else OK


def promote_tray_icon():
    """Windows 11: 이 앱의 트레이 아이콘을 ^ 숨김 메뉴가 아닌 작업 표시줄에 항상 보이게 한다."""
    import winreg
    exe = os.path.normcase(os.path.abspath(sys.executable))
    done = 0
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings")
    except OSError:
        return 0
    with root:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                    path, _ = winreg.QueryValueEx(k, "ExecutablePath")
                    if os.path.normcase(path) == exe:
                        winreg.SetValueEx(k, "IsPromoted", 0, winreg.REG_DWORD, 1)
                        done += 1
            except OSError:
                pass
    return done


class MiniWidget(tk.Toplevel):
    """항상 위에 떠 있는 작은 메모리 표시 버튼. 드래그로 이동, 클릭하면 메인 창 열기."""
    KEY = "#010203"  # 투명 처리할 색 (둥근 모서리용)

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.94)
        self.attributes("-transparentcolor", self.KEY)
        self.configure(bg=self.KEY)
        s = app.winfo_fpixels("1i") / 96  # DPI 배율
        self.s = s
        self.W, self.H = int(124 * s), int(42 * s)
        self.canvas = tk.Canvas(self, width=self.W, height=self.H, bg=self.KEY, highlightthickness=0,
                                cursor="hand2")
        self.canvas.pack()

        pos = app.settings.get("widget_pos")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if pos and 0 <= pos[0] < sw - 20 and 0 <= pos[1] < sh - 20:
            x, y = pos
        else:  # 기본: 화면 오른쪽 아래, 작업 표시줄 위
            x, y = sw - self.W - int(16 * s), sh - self.H - int(64 * s)
        self.geometry(f"{self.W}x{self.H}+{x}+{y}")

        self._drag = None
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="창 열기", command=app.show_window)
        menu.add_command(label="⚡ 메모리 정리", command=app.clean_all)
        menu.add_separator()
        menu.add_command(label="미니 위젯 숨기기", command=lambda: app.set_widget(False))
        menu.add_command(label="종료", command=app.quit_app)
        self.canvas.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self.draw(0, "—")

    def _round_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def draw(self, load, detail):
        c, s, W, H = self.canvas, self.s, self.W, self.H
        c.delete("all")
        color = load_color(load) if detail != "—" else MUTED
        self._round_rect(1, 1, W - 1, H - 1, int(12 * s), fill=PANEL, outline="#3a404b")
        pad = int(10 * s)
        c.create_text(pad, int(14 * s), text="메모리", fill=MUTED, anchor="w", font=(FONT, 8))
        c.create_text(W - pad, int(14 * s), text=f"{load}%" if detail != "—" else "—", fill=color,
                      anchor="e", font=(FONT, 11, "bold"))
        # 사용률 막대
        y1, y2 = int(28 * s), int(33 * s)
        c.create_rectangle(pad, y1, W - pad, y2, fill="#2a2f38", outline="")
        c.create_rectangle(pad, y1, pad + (W - 2 * pad) * min(load, 100) / 100, y2, fill=color, outline="")
        self._detail = detail

    def _press(self, e):
        self._drag = (e.x_root, e.y_root, self.winfo_x(), self.winfo_y(), False)

    def _move(self, e):
        if not self._drag:
            return
        sx, sy, wx, wy, moved = self._drag
        dx, dy = e.x_root - sx, e.y_root - sy
        if moved or abs(dx) + abs(dy) > 4:
            self._drag = (sx, sy, wx, wy, True)
            self.geometry(f"+{wx + dx}+{wy + dy}")

    def _release(self, e):
        moved = self._drag and self._drag[4]
        self._drag = None
        if moved:
            self.app.settings["widget_pos"] = [self.winfo_x(), self.winfo_y()]
            save_settings(self.app.settings)
        else:
            self.app.show_window()


class App(tk.Tk):
    def __init__(self, start_hidden=False):
        super().__init__()
        self.admin = is_admin()
        if self.admin:
            enable_privilege("SeDebugPrivilege")  # 더 많은 프로세스 접근
        self.settings = load_settings()
        self.title("메모리 관리자" + ("  (관리자)" if self.admin else ""))
        self.geometry("940x700")
        self.minsize(780, 540)
        self.configure(bg=BG)
        self.history = []
        self.sort_col, self.sort_desc = "ws", True
        self.rows = []
        self.paused = False
        self.total_phys = 1
        self._msg_hold = 0
        self._high_count = 0
        self._alert_armed = True
        self._last_alert = 0.0
        self._auto_count = 0
        self._last_auto = 0.0
        self._auto_job = None
        self._told_about_tray = False
        self._last_icon = None

        self.tray = TrayIcon()
        self.tray.alerts_enabled = self.settings["alerts"]
        self.tray.auto_enabled = self.settings["auto_clean"]
        self.tray.autostart_enabled = is_autostart_enabled()
        self.widget = None
        try:
            self.iconbitmap(default=resource_path("app.ico"))
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray if self.tray.ok else self.quit_app)

        self._style()
        self._build()
        if start_hidden and self.tray.ok:
            self.withdraw()
        if self.settings["widget"]:
            self.set_widget(True, save=False)
        if self.tray.ok and sys.executable not in self.settings["tray_promoted_for"]:
            self.after(3000, self._promote_tray)
        self.refresh()
        self._poll_tray()

    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, font=(FONT, 10))
        s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                    rowheight=24, borderwidth=0)
        s.configure("Treeview.Heading", background="#2a2f38", foreground=FG, relief="flat",
                    font=(FONT, 10, "bold"))
        s.map("Treeview.Heading", background=[("active", "#353b46")])
        s.map("Treeview", background=[("selected", "#2d4f80")])
        s.configure("TButton", background="#2a2f38", foreground=FG, borderwidth=0, padding=(12, 6))
        s.map("TButton", background=[("active", "#353b46"), ("disabled", PANEL)],
              foreground=[("disabled", MUTED)])
        s.configure("Accent.TButton", background=ACCENT, foreground="#0b1220")
        s.map("Accent.TButton", background=[("active", "#6aaeff")])
        s.configure("Danger.TButton", background="#4a2326", foreground="#ffb4b6")
        s.map("Danger.TButton", background=[("active", "#5c2a2e")])
        s.configure("TEntry", fieldbackground=PANEL, foreground=FG, insertcolor=FG, borderwidth=0)
        s.configure("TCheckbutton", background=BG, foreground=FG, indicatorbackground=PANEL,
                    indicatorforeground=FG, focuscolor=BG)
        s.map("TCheckbutton", background=[("active", BG)],
              indicatorbackground=[("selected", ACCENT), ("active", "#2a2f38")])
        s.configure("TCombobox", fieldbackground=PANEL, background="#2a2f38", foreground=FG,
                    arrowcolor=FG, borderwidth=0, padding=(6, 2))
        s.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)],
              selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", FG)])
        self.option_add("*TCombobox*Listbox.background", PANEL)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", "#2d4f80")
        s.configure("Vertical.TScrollbar", background="#2a2f38", troughcolor=PANEL, borderwidth=0)

    def _build(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=16, pady=(16, 8))

        # 요약 카드
        self.stat_vars = {}
        cards = tk.Frame(top, bg=BG)
        cards.pack(fill="x")
        for i, (key, label) in enumerate([("load", "사용률"), ("used", "사용 중"),
                                          ("avail", "사용 가능"), ("total", "전체"),
                                          ("commit", "커밋")]):
            f = tk.Frame(cards, bg=PANEL, padx=14, pady=10)
            f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            cards.columnconfigure(i, weight=1)
            tk.Label(f, text=label, bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(anchor="w")
            v = tk.StringVar(value="—")
            lbl = tk.Label(f, textvariable=v, bg=PANEL, fg=FG,
                           font=(FONT, 12 if key == "commit" else 16, "bold"))
            lbl.pack(anchor="w")
            self.stat_vars[key] = (v, lbl)

        # 사용률 그래프
        self.graph = tk.Canvas(top, height=110, bg=PANEL, highlightthickness=0)
        self.graph.pack(fill="x", pady=(10, 0))
        self.graph.bind("<Configure>", lambda e: self._draw_graph())

        # 옵션 줄
        opts = tk.Frame(self, bg=BG)
        opts.pack(fill="x", padx=16, pady=(4, 0))
        self.grouped_var = tk.BooleanVar(value=self.settings["grouped"])
        self.alerts_var = tk.BooleanVar(value=self.settings["alerts"])
        ttk.Checkbutton(opts, text="앱별로 묶기", variable=self.grouped_var,
                        command=self._on_grouped).pack(side="left")
        self.widget_var = tk.BooleanVar(value=self.settings["widget"])
        ttk.Checkbutton(opts, text="미니 위젯 (항상 위)", variable=self.widget_var,
                        command=lambda: self.set_widget(self.widget_var.get())).pack(side="left", padx=(16, 0))
        ttk.Checkbutton(opts, text="부족 알림", variable=self.alerts_var,
                        command=self._on_alerts).pack(side="left", padx=(16, 0))
        self.auto_var = tk.BooleanVar(value=self.settings["auto_clean"])
        ttk.Checkbutton(opts, text="자동 정리:", variable=self.auto_var,
                        command=self._on_auto).pack(side="left", padx=(16, 0))
        self.auto_pct_var = tk.StringVar(value=f"{self.settings['auto_clean_percent']}%")
        cb = ttk.Combobox(opts, textvariable=self.auto_pct_var, state="readonly", width=5,
                          values=[f"{p}%" for p in AUTO_PERCENT_CHOICES])
        cb.pack(side="left", padx=(4, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._on_auto())
        tk.Label(opts, text="이상 1분 지속 시", bg=BG, fg=MUTED).pack(side="left", padx=(4, 0))
        self.pause_btn = ttk.Button(opts, text="⏸ 일시정지", command=self.toggle_pause)
        self.pause_btn.pack(side="right")

        # 도구 모음
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=8)
        ttk.Button(bar, text="⚡ 메모리 정리", style="Accent.TButton",
                   command=self.clean_all).pack(side="left")
        ttk.Button(bar, text="선택 항목 정리", command=self.trim_selected).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="프로세스 종료", style="Danger.TButton",
                   command=self.kill_selected).pack(side="left", padx=(8, 0))
        if self.admin:
            ttk.Button(bar, text="대기 목록 비우기",
                       command=self.purge_standby).pack(side="left", padx=(8, 0))
        else:
            ttk.Button(bar, text="관리자로 다시 실행",
                       command=self.relaunch_admin).pack(side="left", padx=(8, 0))

        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self._fill_tree())
        ttk.Entry(bar, textvariable=self.search, width=22).pack(side="right")
        tk.Label(bar, text="검색", bg=BG, fg=MUTED).pack(side="right", padx=(0, 6))

        # 프로세스 목록 (#0 열 = 이름, 묶기 모드에서 펼치기 화살표)
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=16)
        cols = ("pid", "ws", "priv", "pct")
        self.tree = ttk.Treeview(body, columns=cols, show="tree headings", selectmode="extended")
        heads = {"#0": ("프로세스", 300, "w"), "pid": ("PID / 개수", 100, "e"),
                 "ws": ("메모리(작업 집합)", 150, "e"), "priv": ("전용 메모리", 130, "e"),
                 "pct": ("비율", 80, "e")}
        for c, (t, w, a) in heads.items():
            key = "name" if c == "#0" else c
            self.tree.heading(c, text=t, command=lambda k=key: self.sort_by(k))
            self.tree.column(c, width=w, anchor=a, stretch=(c == "#0"))
        self.tree.tag_configure("heavy", foreground=WARN)
        self.tree.tag_configure("denied", foreground=MUTED)
        self.tree.tag_configure("group", font=(FONT, 10, "bold"))
        self.tree.tag_configure("group_heavy", font=(FONT, 10, "bold"), foreground=WARN)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Delete>", lambda e: self.kill_selected())

        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="메모리 정리", command=self.trim_selected)
        menu.add_command(label="프로세스 종료", command=self.kill_selected)

        def popup(e):
            iid = self.tree.identify_row(e.y)
            if iid and iid not in self.tree.selection():
                self.tree.selection_set(iid)
            if iid:
                menu.tk_popup(e.x_root, e.y_root)
        self.tree.bind("<Button-3>", popup)

        # 상태 표시줄
        self.status = tk.StringVar(value="준비")
        tk.Label(self, textvariable=self.status, bg=BG, fg=MUTED, anchor="w",
                 font=(FONT, 9)).pack(fill="x", padx=16, pady=(6, 10))

    # ── 트레이 / 창 ──
    def _poll_tray(self):
        while True:
            try:
                ev = self.tray.events.get_nowait()
            except queue.Empty:
                break
            if ev == "show":
                self.show_window()
            elif ev == "clean":
                self.clean_all()
            elif ev == "toggle_widget":
                self.set_widget(self.widget is None)
            elif ev == "toggle_auto":
                self.auto_var.set(not self.auto_var.get())
                self._on_auto()
            elif ev == "toggle_alerts":
                self.alerts_var.set(not self.alerts_var.get())
                self._on_alerts()
            elif ev == "toggle_autostart":
                self.toggle_autostart()
            elif ev == "quit":
                self.quit_app()
                return
        self.after(150, self._poll_tray)

    def is_visible(self):
        return self.state() != "withdrawn"

    def show_window(self):
        was_hidden = not self.is_visible()
        self.deiconify()
        if self.state() == "iconic":
            self.state("normal")
        self.lift()
        self.attributes("-topmost", True)
        self.after(200, lambda: self.attributes("-topmost", False))
        self.focus_force()
        if was_hidden:
            self.rows = list_processes()
            self._fill_tree()

    def hide_to_tray(self):
        self.withdraw()
        if not self._told_about_tray:
            self._told_about_tray = True
            self.tray.balloon("메모리 관리자는 트레이에서 계속 실행 중이에요",
                              "아이콘을 클릭하면 다시 열려요. 완전히 끄려면 오른쪽 클릭 → 종료.")

    def quit_app(self):
        self.tray.close()
        self.destroy()

    def set_widget(self, on, save=True):
        if on and self.widget is None:
            self.widget = MiniWidget(self)
            if self.history:
                self.widget.draw(self.history[-1], "")
        elif not on and self.widget is not None:
            self.widget.destroy()
            self.widget = None
        self.widget_var.set(on)
        self.tray.widget_enabled = on
        if save:
            self.settings["widget"] = on
            save_settings(self.settings)

    def _promote_tray(self):
        if promote_tray_icon():  # 실행 파일마다 한 번만 (사용자가 나중에 숨기면 존중)
            self.settings["tray_promoted_for"].append(sys.executable)
            save_settings(self.settings)

    def _on_grouped(self):
        self.settings["grouped"] = self.grouped_var.get()
        save_settings(self.settings)
        self._fill_tree()

    def _on_auto(self):
        self.settings["auto_clean"] = self.auto_var.get()
        self.settings["auto_clean_percent"] = int(self.auto_pct_var.get().rstrip("%"))
        self.tray.auto_enabled = self.settings["auto_clean"]
        self._auto_count = 0
        save_settings(self.settings)

    def _on_alerts(self):
        self.settings["alerts"] = self.alerts_var.get()
        self.tray.alerts_enabled = self.settings["alerts"]
        save_settings(self.settings)

    # ── 데이터 갱신 ──
    def refresh(self):
        self._update_stats()  # 숨겨져 있어도 트레이 아이콘·알림은 계속
        if not self.paused and self.is_visible():
            self.rows = list_processes()
            self._fill_tree()
        self.after(REFRESH_MS, self.refresh)

    def _update_stats(self):
        st = memory_status()
        used = st.ullTotalPhys - st.ullAvailPhys
        commit_used = st.ullTotalPageFile - st.ullAvailPageFile
        load = st.dwMemoryLoad
        self.total_phys = st.ullTotalPhys or 1

        if self.is_visible() and not self.paused:
            vals = {"load": (f"{load}%", load_color(load)), "used": (fmt_bytes(used), FG),
                    "avail": (fmt_bytes(st.ullAvailPhys), FG), "total": (fmt_bytes(st.ullTotalPhys), FG),
                    "commit": (f"{fmt_bytes(commit_used)} / {fmt_bytes(st.ullTotalPageFile)}", FG)}
            for k, (text, c) in vals.items():
                v, lbl = self.stat_vars[k]
                v.set(text)
                lbl.configure(fg=c)
        self.history.append(load)
        self.history = self.history[-HISTORY:]
        if self.is_visible():
            self._draw_graph()

        # 트레이 아이콘: 값이 바뀔 때만 다시 그림
        tip = f"메모리 관리자 — {load}% 사용 ({fmt_bytes(used)} / {fmt_bytes(st.ullTotalPhys)})"
        if self._last_icon != load:
            c = load_color(load)
            self.tray.update(load, c, "#ffffff" if c == DANGER else "#0b1220", tip)
            self._last_icon = load
        if self.widget is not None:
            self.widget.draw(load, tip)
        self._check_auto(load)
        self._check_alert(load)

    def _check_auto(self, load):
        pct = self.settings["auto_clean_percent"]
        self._auto_count = self._auto_count + 1 if load >= pct else 0
        if (self.auto_var.get() and self._auto_count >= AUTO_SAMPLES and self._auto_job is None
                and time.time() - self._last_auto >= AUTO_COOLDOWN_S):
            self._auto_count = 0
            self.auto_clean(load)

    def auto_clean(self, load):
        """화면 맨 앞 앱(과 같은 이름의 프로세스)은 빼고 뒤에 있는 앱들만 백그라운드 스레드로 정리."""
        self._last_auto = time.time()
        fg = foreground_pid()
        rows = list_processes()
        names = {r[0]: r[1].lower() for r in rows}
        skip_name = names.get(fg)
        me = os.getpid()
        targets = [r[0] for r in rows if r[0] != me and r[1].lower() != skip_name and r[2]]
        before = memory_status().ullAvailPhys
        result = {}

        def work():
            result["ok"] = sum(trim_process(p) for p in targets)

        t = threading.Thread(target=work, daemon=True)
        t.start()
        self._auto_job = (t, before, load, skip_name, result)
        self.after(500, self._auto_finish)

    def _auto_finish(self):
        t, before, load, skip_name, result = self._auto_job
        if t.is_alive():
            self.after(500, self._auto_finish)
            return
        self._auto_job = None
        freed = memory_status().ullAvailPhys - before
        gained = f"+{fmt_bytes(max(freed, 0))}"
        skip = f" · 사용 중인 {skip_name}은(는) 제외" if skip_name else ""
        hint = "" if freed >= 200 * 1024 ** 2 else "\n효과가 작아요 — 많이 쓰는 앱을 닫는 게 더 확실해요."
        self.tray.balloon(f"자동 정리 완료 — {gained} 확보",
                          f"{load}% 상태가 1분 이어져 앱 {result.get('ok', 0)}개를 정리했어요{skip}.{hint}")
        self.flash(f"✔ 자동 정리 ({time.strftime('%H:%M')}) — 사용 가능 메모리 {gained}{skip}")
        self.last_auto_result = (freed, result.get("ok", 0), skip_name)

    def _check_alert(self, load):
        self._high_count = self._high_count + 1 if load >= ALERT_PERCENT else 0
        if load < ALERT_REARM_PERCENT:
            self._alert_armed = True
        # 자동 정리가 켜져 있으면 먼저 정리할 기회를 주고, 그래도 높으면 2분째에 알림
        need = ALERT_SAMPLES * (2 if self.auto_var.get() else 1)
        if (self.alerts_var.get() and self._alert_armed and self._high_count >= need
                and time.time() - self._last_alert >= ALERT_COOLDOWN_S):
            self._alert_armed = False
            self._last_alert = time.time()
            self.send_alert(load)

    def send_alert(self, load):
        groups = [g for g in group_processes(list_processes()) if g[2]]
        groups.sort(key=lambda g: -g[2])
        top = ", ".join(f"{g[0]} {fmt_bytes(g[2])}" for g in groups[:3])
        self.tray.balloon(f"메모리 부족 — {load}% 사용 중",
                          f"많이 쓰는 앱: {top}\n안 쓰는 앱을 닫으면 빨라져요. (클릭하면 열림)", warning=True)

    def _draw_graph(self):
        c = self.graph
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10:
            return
        pad = 8
        for pct in (25, 50, 75):
            y = h - pad - (h - 2 * pad) * pct / 100
            c.create_line(pad, y, w - pad, y, fill="#2a2f38", dash=(2, 4))
            c.create_text(w - pad - 2, y - 7, text=f"{pct}%", fill=MUTED, anchor="e", font=(FONT, 7))
        y = h - pad - (h - 2 * pad) * ALERT_PERCENT / 100
        c.create_line(pad, y, w - pad, y, fill="#5c2a2e", dash=(4, 3))
        if len(self.history) < 2:
            return
        step = (w - 2 * pad) / (HISTORY - 1)
        x0 = w - pad - step * (len(self.history) - 1)
        pts = []
        for i, v in enumerate(self.history):
            pts += [x0 + i * step, h - pad - (h - 2 * pad) * v / 100]
        poly = [x0, h - pad] + pts + [pts[-2], h - pad]
        c.create_polygon(poly, fill="#1d3352", outline="")
        c.create_line(pts, fill=ACCENT, width=2, smooth=True)
        c.create_text(pad + 4, pad + 4, text="메모리 사용률 (최근 3분)", fill=MUTED, anchor="nw", font=(FONT, 8))

    def _sort_key(self, ws, priv, pid, name):
        if self.sort_col == "name":
            return name.lower()
        val = {"pid": pid, "ws": ws, "priv": priv, "pct": ws}[self.sort_col]
        return (val is not None, val or 0)

    def _row_values(self, pid_text, ws, priv):
        pct = f"{ws / self.total_phys * 100:.1f}%" if ws is not None else "—"
        return (pid_text, fmt_bytes(ws), fmt_bytes(priv), pct)

    def _tag(self, ws, group=False):
        if ws is None:
            return "denied"
        heavy = ws > self.total_phys * 0.05
        if group:
            return "group_heavy" if heavy else "group"
        return "heavy" if heavy else ""

    def _fill_tree(self):
        q = self.search.get().strip().lower()
        rows = [r for r in self.rows if q in r[1].lower() or q == str(r[0])] if q else list(self.rows)

        selected = set(self.tree.selection())
        opened = {i for i in self.tree.get_children() if self.tree.item(i, "open")}
        top = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())

        def child_key(r):
            return self._sort_key(r[2], r[3], r[0], r[1])

        if self.grouped_var.get():
            groups = group_processes(rows)
            groups.sort(key=lambda g: self._sort_key(g[2], g[3], len(g[1]), g[0]), reverse=self.sort_desc)
            for name, items, ws, priv in groups:
                if len(items) == 1:
                    pid, _, w, p = items[0]
                    self.tree.insert("", "end", iid=str(pid), text=name,
                                     values=self._row_values(pid, w, p), tags=(self._tag(w),))
                    continue
                gid = "g:" + name.lower()
                self.tree.insert("", "end", iid=gid, text=f"{name}", open=gid in opened,
                                 values=self._row_values(f"{len(items)}개", ws, priv),
                                 tags=(self._tag(ws, group=True),))
                for pid, _, w, p in sorted(items, key=child_key, reverse=self.sort_desc):
                    self.tree.insert(gid, "end", iid=str(pid), text=name,
                                     values=self._row_values(pid, w, p), tags=(self._tag(w),))
        else:
            for pid, name, w, p in sorted(rows, key=child_key, reverse=self.sort_desc):
                self.tree.insert("", "end", iid=str(pid), text=name,
                                 values=self._row_values(pid, w, p), tags=(self._tag(w),))

        keep = [i for i in selected if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
        self.tree.yview_moveto(top)

        accessible = sum(1 for r in self.rows if r[2] is not None)
        apps = len(group_processes(self.rows))
        base = f"프로세스 {len(self.rows)}개 · 앱 {apps}개 (메모리 확인 가능 {accessible}개)" + \
               ("" if self.admin else " · 일부 시스템 프로세스는 관리자 권한이 필요합니다")
        if self._msg_hold:
            self._msg_hold -= 1
        else:
            self.status.set(base)

    def flash(self, msg):
        self.status.set(msg)
        self._msg_hold = 3  # 약 6초간 메시지 유지

    def sort_by(self, col):
        if self.sort_col == col:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col, self.sort_desc = col, col != "name"
        self._fill_tree()

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_btn.configure(text="▶ 다시 시작" if self.paused else "⏸ 일시정지")

    # ── 동작 ──
    def _selected_pids(self):
        pids = []
        for iid in self.tree.selection():
            if iid.startswith("g:"):
                pids += [int(c) for c in self.tree.get_children(iid)]
            else:
                pids.append(int(iid))
        return list(dict.fromkeys(pids))

    def clean_all(self):
        before = memory_status().ullAvailPhys
        self.config(cursor="watch")
        self.update_idletasks()
        trimmed = 0
        if self.admin and system_memory_command(MEMORY_EMPTY_WORKING_SETS):
            trimmed = -1
        else:
            me = os.getpid()
            for pid, *_ in list_processes():
                if pid != me and trim_process(pid):
                    trimmed += 1
        self.config(cursor="")
        freed = memory_status().ullAvailPhys - before
        who = "시스템 전체" if trimmed == -1 else f"프로세스 {trimmed}개"
        sign = "+" if freed >= 0 else "-"
        msg = f"{who} 정리 완료 — 사용 가능 메모리 {sign}{fmt_bytes(abs(freed))}"
        self.flash("✔ " + msg)
        if not self.is_visible():
            self.tray.balloon("메모리 정리 완료", msg)
        self._update_stats()
        if self.is_visible():
            self.rows = list_processes()
            self._fill_tree()

    def trim_selected(self):
        pids = self._selected_pids()
        if not pids:
            self.flash("정리할 프로세스를 먼저 선택하세요")
            return
        ok = sum(trim_process(p) for p in pids)
        self.flash(f"✔ {ok}/{len(pids)}개 프로세스의 작업 집합을 정리했습니다")
        self.rows = list_processes()
        self._fill_tree()

    def kill_selected(self):
        pids = self._selected_pids()
        if not pids:
            self.flash("종료할 프로세스를 먼저 선택하세요")
            return
        names = {r[0]: r[1] for r in self.rows}
        counts = {}
        for p in pids:
            n = names.get(p, "?")
            counts[n] = counts.get(n, 0) + 1
        listing = "\n".join(f"• {n}" + (f"  (프로세스 {c}개)" if c > 1 else "")
                            for n, c in list(counts.items())[:10])
        if len(counts) > 10:
            listing += f"\n… 외 {len(counts) - 10}개 앱"
        if not messagebox.askyesno("프로세스 종료",
                                   f"다음을 강제 종료할까요?\n저장하지 않은 작업은 사라집니다.\n\n{listing}",
                                   icon="warning", parent=self):
            return
        ok = sum(kill_process(p) for p in pids if p != os.getpid())
        self.flash(f"✔ {ok}/{len(pids)}개 프로세스를 종료했습니다" + ("" if ok == len(pids) else " (일부는 권한 부족)"))
        self.rows = list_processes()
        self._fill_tree()

    def purge_standby(self):
        before = memory_status().ullAvailPhys
        if system_memory_command(MEMORY_PURGE_STANDBY_LIST):
            freed = memory_status().ullAvailPhys - before
            self.flash(f"✔ 대기 목록을 비웠습니다 — 사용 가능 메모리 +{fmt_bytes(max(freed, 0))}")
        else:
            self.flash("대기 목록 비우기에 실패했습니다 (권한 부족)")
        self._update_stats()

    def toggle_autostart(self):
        on = not is_autostart_enabled()
        if set_autostart(on):
            self.flash("✔ Windows 시작 시 자동 실행 " + ("켜짐" if on else "꺼짐"))
        else:
            self.flash("자동 실행 설정을 바꾸지 못했습니다")
        self.tray.autostart_enabled = is_autostart_enabled()

    def relaunch_admin(self):
        exe, args = launch_command("--relaunch")
        r = shell32.ShellExecuteW(None, "runas", exe, args, None, 1)
        if r > 32:
            self.quit_app()


# ───────────────────────── 실행 경로 / 자동 실행 ─────────────────────────
FROZEN = getattr(sys, "frozen", False)  # PyInstaller 로 만든 .exe 로 실행 중인지
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "MemoryManager"


def launch_command(extra=""):
    """(실행 파일, 인자) — .exe 면 자기 자신, 파이썬이면 pythonw + 스크립트."""
    if FROZEN:
        return sys.executable, extra
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    return exe, f'"{os.path.abspath(__file__)}" {extra}'.strip()


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def is_autostart_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    """Windows 시작 시 트레이로 숨겨진 채 실행 (현재 사용자 레지스트리 Run 키)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                exe, args = launch_command("--tray")
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{exe}" {args}')
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def acquire_single_instance(wait_for_previous=False):
    """이미 실행 중이면 그 창을 띄우고 None. 아니면 뮤텍스 핸들."""
    deadline = time.time() + (8 if wait_for_previous else 0)
    while True:
        ctypes.set_last_error(0)
        h = kernel32.CreateMutexW(None, False, "Local\\MemoryManagerSingleInstance")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            return h
        kernel32.CloseHandle(h)
        if time.time() >= deadline:
            signal_existing_instance()
            return None
        time.sleep(0.25)  # 관리자 권한으로 다시 실행할 때 이전 창이 닫히길 기다림


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    mutex = acquire_single_instance(wait_for_previous="--relaunch" in sys.argv)
    if mutex is not None:
        App(start_hidden="--tray" in sys.argv).mainloop()
