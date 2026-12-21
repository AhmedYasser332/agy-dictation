"""Non-activating Windows dictation bar."""
import math
import re
import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk
import win32api
import win32con as wc
import win32gui as gui


TRANSPARENT = '#01fe02'


class FloatingOverlay:
    def __init__(self):
        self._root = tk.Tk()
        self._root.withdraw()
        self._root.overrideredirect(True)
        self._root.attributes('-topmost', True, '-transparentcolor', TRANSPARENT)
        self._root.configure(bg=TRANSPARENT)
        self._root.geometry('364x82+0+0')
        self.canvas = tk.Canvas(self._root, bg=TRANSPARENT, highlightthickness=0, bd=0,
                                takefocus=0, width=1, height=1)
        self.canvas.pack(fill='both', expand=True)
        self._setup_window()
        self.font = tkfont.Font(family='Segoe UI Semibold', size=-17)
        self.small = tkfont.Font(family='Segoe UI Semibold', size=-13)
        self.line = self.font.metrics('linespace')
        self._visible = False
        self._completed_until = None
        self._layout = None
        self._last_frame = 0.0
        self._last_text = None
        self._recording = False
        self.on_stop = None
        self.canvas.tag_bind('stop', '<Button-1>', self._stop_click)

    def _setup_window(self):
        self._root.update_idletasks()
        self._hwnd = gui.GetAncestor(self._root.winfo_id(), wc.GA_ROOT)
        styles = gui.GetWindowLong(self._hwnd, wc.GWL_EXSTYLE)
        styles |= wc.WS_EX_TOOLWINDOW | wc.WS_EX_NOACTIVATE
        gui.SetWindowLong(self._hwnd, wc.GWL_EXSTYLE, styles & ~wc.WS_EX_APPWINDOW)
        self._flags = wc.SWP_NOACTIVATE | wc.SWP_NOOWNERZORDER
        gui.SetWindowPos(self._hwnd, wc.HWND_TOPMOST, 0, 0, 0, 0,
                         self._flags | wc.SWP_FRAMECHANGED | wc.SWP_NOSIZE | wc.SWP_NOMOVE)

    def _place(self):
        monitor = win32api.MonitorFromWindow(gui.GetForegroundWindow(), wc.MONITOR_DEFAULTTONEAREST)
        left, top, right, bottom = win32api.GetMonitorInfo(monitor)['Work']
        x = left + max(0, (right - left - self.width) // 2)
        y = max(top, bottom - 54 - self.height)
        gui.SetWindowPos(self._hwnd, wc.HWND_TOPMOST, x, y, self.width, self.height, self._flags)
        if not self._visible:
            self._root.deiconify()
            gui.ShowWindow(self._hwnd, wc.SW_SHOWNA)
            self._visible = True

    def _stop_click(self, event):
        if self._recording and self.on_stop:
            self.on_stop()

    def show(self, status, text, *, duration=0):
        self._completed_until = time.monotonic() + duration if duration else None
        self._recording = False
        self._draw(status, text)

    def record(self, timer, text):
        self._completed_until = None
        self._recording = True
        self._draw(timer, text or 'اتكلم دلوقتي…')

    def hide(self):
        self._completed_until = None
        self._root.withdraw()
        self._visible = self._recording = False

    def _draw(self, status, text):
        key = (self._recording, text)
        if key != self._last_text:
            self._last_text = key
            self._layout_text(text)
        self.canvas.itemconfigure('status', text=status)
        if not self._visible:
            self._place()

    def _layout_text(self, text):
        left = 106 if self._recording else 60
        right = 73
        text = text[-600:].strip()
        rtl = bool(re.search('[\u0600-\u06ff]', text))
        short = len(text) < 50 and self.font.measure(text) <= 360-left-right
        width = 364 if short else 516
        self.canvas.delete('words')
        words = self.canvas.create_text(0, 0, text=text, width=width-left-right, font=self.font,
                                        fill='#faf9fd', justify='right' if rtl else 'left',
                                        anchor='ne' if rtl else 'nw', tags='words')
        rows = self._trim(words, text)
        height = (60 if self._recording else 82) + (rows-1) * self.line
        layout = width, height, self._recording
        if layout != self._layout:
            self._layout = layout
            self.width, self.height = width, height
            self._paint()
            self._place()
        top = (height - rows*self.line)//2 if self._recording else height - rows*self.line - 14
        if self._recording and rows == 1:
            self.canvas.itemconfigure(words, anchor='n')
            self.canvas.coords(words, (width + left - right)//2, top)
        else:
            self.canvas.coords(words, width-right if rtl else left, top)
        self.canvas.tag_raise(words)

    def _trim(self, words, text):
        # Keep the end of a long draft visible without touching the exported prompt.
        while True:
            _, y1, _, y2 = self.canvas.bbox(words)
            lines = (y2-y1) // self.line
            if lines <= 4:
                return max(1, lines)
            cut = max(1, len(text) * (lines - 4) // lines)
            match = re.search(r'\s', text[cut:cut+14])
            text = text[cut + (match.end() if match else 0):]
            self.canvas.itemconfigure(words, text=text)

    def _paint(self):
        c = self.canvas
        c.delete('art')
        image = Image.new('RGB', (self.width, self.height), TRANSPARENT)
        ImageDraw.Draw(image).rounded_rectangle((0, 0, self.width-1, self.height-1),
                                                30, '#0b0b0d', '#454249')
        self.back = ImageTk.PhotoImage(image)
        c.create_image(0, 0, image=self.back, anchor='nw', tags='art')
        y = self.height//2
        self.bars = []
        for i in range(7):
            x = self.width - 21 - i*6
            bar = c.create_line(x, y-2, x, y+2, fill='#ff614b', width=3,
                                capstyle='round', tags='art')
            self.bars.append((bar, x, y))
        label = (92, y) if self._recording else (self.width-64, 22)
        c.create_text(*label, font=self.small, fill='#ff8774', anchor='e', tags=('art', 'status'))
        if self._recording:
            c.create_oval(13, y-16, 45, y+16, fill='#33211f', outline='', tags=('art', 'stop'))
            c.create_rectangle(24, y-5, 35, y+6, fill='#ff6754', outline='', tags=('art', 'stop'))
            self._animate(time.monotonic())

    def _animate(self, now):
        self._last_frame = now
        for i, (bar, x, y) in enumerate(self.bars):
            level = (3, 6, 10, 5, 12, 8, 4)[i]
            h = level*(.66 + .34*math.sin(now*5+i*1.7))
            self.canvas.coords(bar, x, y-h, x, y+h)

    def _tick(self):
        now = time.monotonic()
        if self._completed_until and now >= self._completed_until:
            self.hide()
        elif self._visible and self._recording and now-self._last_frame >= .035:
            self._animate(now)

    def run(self, tick):
        def refresh():
            tick()
            self._tick()
            self._root.after(20, refresh)

        self._root.after(10, refresh)
        self._root.mainloop()

    def quit(self):
        self._root.quit()

    def close(self):
        self._root.destroy()
