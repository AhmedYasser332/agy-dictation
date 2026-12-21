"""Windows notification area control, dispatched by the existing Tk message loop."""
from pathlib import Path

import win32api
import win32con as wc
import win32gui as gui


class Tray:
    CLASS = 'AgyDictationTray'
    CLICK = wc.WM_APP + 1
    REMIND = wc.WM_APP + 2
    EXIT = 1001

    def __init__(self, app):
        self.app = app
        self.status = app.status
        self.instance = win32api.GetModuleHandle(None)
        self.restart = gui.RegisterWindowMessage('TaskbarCreated')

    def __enter__(self):
        window = gui.WNDCLASS()
        window.hInstance = self.instance
        window.lpszClassName = self.CLASS
        window.lpfnWndProc = self._message
        gui.RegisterClass(window)
        self.hwnd = gui.CreateWindow(self.CLASS, 'Antigravity Dictation', 0,
                                     0, 0, 0, 0, 0, 0, self.instance, None)
        self.icons = [gui.LoadImage(0, str(Path(__file__).with_name(name)), wc.IMAGE_ICON,
                                    24, 24, wc.LR_LOADFROMFILE)
                      for name in ('wave.ico', 'busy.ico')]
        self._publish(gui.NIM_ADD)
        return self

    def __exit__(self, *exc):
        gui.Shell_NotifyIcon(gui.NIM_DELETE, (self.hwnd, 0))
        gui.DestroyWindow(self.hwnd)
        gui.UnregisterClass(self.CLASS, self.instance)
        for icon in self.icons:
            gui.DestroyIcon(icon)

    @classmethod
    def notify_existing(cls):
        hwnd = gui.FindWindow(cls.CLASS, None)
        if hwnd:
            gui.PostMessage(hwnd, cls.REMIND, 0, 0)

    def show_ready(self):
        if not self.app.jobs:
            self.app.overlay.show('Antigravity Dictation · Ready',
                                  'F8 or Right Alt · Right-click tray icon to exit', duration=2)

    def tick(self):
        self.app.tick()
        if self.app.status != self.status:
            self.status = self.app.status
            self._publish(gui.NIM_MODIFY)

    def _publish(self, operation):
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        icon = self.icons[1 if self.app.jobs else 0]
        tip = 'Antigravity Dictation · ' + self.status
        gui.Shell_NotifyIcon(operation, (self.hwnd, 0, flags, self.CLICK, icon, tip))

    def _message(self, hwnd, msg, wparam, lparam):
        if msg == self.restart:
            self._publish(gui.NIM_ADD)
        elif msg == self.REMIND:
            self.show_ready()
        elif msg == self.CLICK and lparam in (wc.WM_RBUTTONUP, wc.WM_LBUTTONUP):
            self._menu()
        elif msg == wc.WM_CLOSE or (msg == wc.WM_COMMAND and wparam == self.EXIT):
            self.app.overlay.quit()
        else:
            return gui.DefWindowProc(hwnd, msg, wparam, lparam)
        return 0

    def _menu(self):
        menu = gui.CreatePopupMenu()
        try:
            gui.AppendMenu(menu, wc.MF_GRAYED, 0, self.status)
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, '')
            gui.AppendMenu(menu, wc.MF_STRING, self.EXIT, 'Exit Antigravity Dictation')
            x, y = gui.GetCursorPos()
            gui.SetForegroundWindow(self.hwnd)
            gui.TrackPopupMenu(menu, wc.TPM_RIGHTBUTTON, x, y, 0, self.hwnd, None)
            gui.PostMessage(self.hwnd, wc.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(menu)
