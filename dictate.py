"""Right Alt / F8: dictate with an isolated interactive Antigravity CLI prompt."""
from collections import deque
import json
import os
from pathlib import Path
import queue
import re
import sys
import tempfile
import threading
import time

HOME = Path(__file__).resolve().parent


def export_prompt(filename):
    # agy passes its own draft file to the configured external editor (Ctrl+G).
    prompt = Path(filename)
    target = Path(os.environ['AGY_DICTATION_OUTPUT'])
    staging = target.with_suffix('.part')
    staging.write_bytes(prompt.read_bytes())
    prompt.write_bytes(b'')
    staging.replace(target)


if __name__ == '__main__' and sys.argv[1:2] == ['--editor']:
    export_prompt(sys.argv[2])
    sys.exit(0)

# ConPTY can allocate a visible console when its parent is a GUI process.
# Give the tray worker a windowless console before creating any PTY.
if __name__ == '__main__' and Path(sys.executable).stem.lower().startswith('pythonw'):
    import subprocess
    subprocess.Popen(
        [str(Path(sys.executable).with_name('python.exe')), '-X', 'utf8', str(HOME / 'dictate.py')],
        cwd=HOME, creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sys.exit(0)

sys.path.insert(0, str(HOME / 'deps'))
from comtypes import COMError
import psutil
import sounddevice as sd
import pyte
import pyperclip
import uiautomation as automation
import win32api
import win32con
import win32event
import win32gui
from pynput import keyboard
from winpty import PtyProcess
from microphone import Microphone
from overlay import FloatingOverlay
from transcript import MixedTranscript
from tray import Tray

AGY = Path(os.environ['LOCALAPPDATA']) / 'agy/bin/agy.exe'
F5 = '\x1b[15~'
RECORDING = re.compile(r'^[●○ ]*Recording (\d+:\d+)\s+.*esc to discard', re.M)


def focused_editor():
    try:
        control = automation.GetFocusedControl()
        if not control or control.IsPassword or not control.HasKeyboardFocus:
            return None
        if control.ControlType != automation.ControlType.EditControl:
            return None
        pattern = control.GetValuePattern()
        if pattern and pattern.IsReadOnly:
            return None
        identity = control.GetRuntimeId()
        if identity:
            return win32gui.GetForegroundWindow(), tuple(identity)
    except (OSError, LookupError, COMError):
        # Some editors expose no stable accessibility identity. Copy only.
        return None


def deliver(text, original):
    pyperclip.copy(text)
    if not original or focused_editor() != original or pyperclip.paste() != text:
        return False
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)):
        return False
    keys = keyboard.Controller()
    with keys.pressed(keyboard.Key.ctrl):
        keys.tap(keyboard.KeyCode.from_vk(0x56))
    return True


def preview(lines):
    borders = [i for i, line in enumerate(lines) if line.startswith('──────')]
    if len(borders) < 2:
        return ''
    rows = lines[borders[-2] + 1:borders[-1]]
    if not rows or not rows[0].startswith('>') or rows[0].startswith('> Auto mode:'):
        return ''
    return ' '.join(row[2:].strip() for row in rows).strip()


def clean_environment():
    # A launcher (IDE agent, another CLI) may redirect agy's home or credentials.
    # SSH_* makes agy ignore the Windows credential store. Use the user's profile.
    drop = ('GEMINI_HOME', 'ANTIGRAVITY_', 'AGY_', 'SSH_')
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}


class AgControl:
    def __init__(self, mic_address):
        # Windows can keep the CLI's working directory open beyond its lifetime.
        # Keep it empty and separate from the disposable transcript directory.
        workspace = HOME / 'empty'
        workspace.mkdir(exist_ok=True)
        if any(workspace.iterdir()):
            raise OSError('Dictation workspace is not empty')
        self.folder = tempfile.TemporaryDirectory(prefix='agy-dictate-')
        self.output = Path(self.folder.name) / 'draft.txt'
        settings = {
            # agy runs the editor in HOME/empty. Avoid a console and paths with spaces.
            'editor': 'pythonw.exe -I ../dictate.py --editor',
            'editorMode': 'default', 'altScreenMode': 'always',
            'trustedWorkspaces': [str(workspace)], 'toolPermission': 'strict',
        }
        self.screen = pyte.Screen(110, 32)
        self.stream = pyte.Stream(self.screen)
        self.pending = queue.SimpleQueue()
        self.proc = PtyProcess.spawn(
            [str(AGY), '--settings', json.dumps(settings)], cwd=str(workspace),
            env={**clean_environment(), 'AGY_DICTATION_OUTPUT': str(self.output),
                 'ANTIGRAVITY_MIC': mic_address}, dimensions=(32, 110))
        self.child = win32api.OpenProcess(win32con.SYNCHRONIZE | win32con.PROCESS_TERMINATE,
                                          False, self.proc.pid)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while True:
                self.pending.put(self.proc.read(16384))
        except (EOFError, OSError):
            self.pending.put(None)

    def refresh(self):
        changed = False
        while not self.pending.empty():
            chunk = self.pending.get()
            if chunk is None:
                raise EOFError('Antigravity CLI closed')
            self.stream.feed(chunk)
            changed = True
        return changed

    def close(self):
        # Only the child we created, never a PID from a previous run.
        if win32event.WaitForSingleObject(self.child, 0) == win32event.WAIT_TIMEOUT:
            win32api.TerminateProcess(self.child, 0)
            win32event.WaitForSingleObject(self.child, 1500)
        self.child.Close()
        self.proc.close()
        self.folder.cleanup()


class Recording:
    """One independent audio buffer. Only its worker interacts with agy."""

    def __init__(self):
        self.mic = Microphone()
        self.target = None
        self.cancelled = threading.Event()
        self.draft = ''
        self.transcript = MixedTranscript()
        self.text = ''
        self.error = ''
        self.idle_since = None
        self.worker = threading.Thread(target=self.transcribe)

    def transcribe(self):
        try:
            cli = AgControl(self.mic.address)
            try:
                self._dictate(cli)
            finally:
                cli.close()
        except (OSError, EOFError, psutil.Error, win32api.error) as exc:
            self.error = f'Antigravity failed · {type(exc).__name__}'

    def _wait(self, cli, seconds, ready):
        deadline = time.monotonic() + seconds
        while not self.cancelled.is_set():
            if cli.refresh():
                self.idle_since = None
                lines = cli.screen.display
                if ready(lines, '\n'.join(lines)):
                    return True
            elif self.idle_since is not None and time.monotonic() - self.idle_since >= .06:
                return True
            if time.monotonic() >= deadline:
                raise TimeoutError('Antigravity did not respond')
            self.cancelled.wait(.02)
        return False

    def _dictate(self, cli):
        if not self._wait(cli, 18, lambda lines, screen: '? for shortcuts' in screen
                          and any(s.startswith('>') for s in lines)):
            return
        cli.proc.write(F5)
        if not self._wait(cli, 15, lambda lines, screen: RECORDING.search(screen)):
            return
        if not self._stream(cli):
            return
        cli.proc.write(F5)
        if not self._wait(cli, 15, self._settled):
            return
        cli.proc.write('\x07')
        deadline = time.monotonic() + 8
        while not self.cancelled.wait(.02):
            if cli.output.exists():
                self.text = cli.output.read_text(encoding='utf-8-sig').strip()
                return
            if time.monotonic() >= deadline:
                raise TimeoutError('Prompt export timed out')

    def _preview(self, lines):
        text = preview(lines)
        if text and text != self.draft:
            self.draft = text
            self.transcript.observe(text)

    def _stream(self, cli):
        connect_until = time.monotonic() + 10
        while not self.cancelled.is_set():
            if cli.refresh():
                self._preview(cli.screen.display)
            if self.mic.pump(cli.proc.pid):
                return True
            if self.mic.peer is None and time.monotonic() > connect_until:
                raise TimeoutError('Microphone connection failed')
            self.cancelled.wait(.02)
        return False

    def _settled(self, lines, screen):
        # Never export a partial terminal redraw as the final transcript.
        if 'esc to discard' in screen or 'Finishing up' in screen:
            self._preview(lines)
        elif '──────' in screen and any(s.startswith('>') for s in lines):
            self.idle_since = time.monotonic()
        return False


class Dictation:
    def __init__(self, overlay):
        self.overlay = overlay
        self.commands = queue.SimpleQueue()
        self.jobs = deque()
        self.active = None
        self.uncopied = ''
        self.clipboard_batch = ''
        self.last_status = 'Ready · F8 or Right Alt to start'

    @property
    def status(self):
        if self.active:
            return 'Recording · F8 to stop · Esc to discard'
        if self.jobs:
            return f'Finishing transcription · {len(self.jobs)} pending'
        return self.last_status

    def start(self):
        if self.uncopied:
            self._deliver('', None)
        job = Recording()
        try:
            job.mic.start()
        except (sd.PortAudioError, OSError):
            job.mic.close()
            self.last_status = 'Microphone unavailable'
            self.overlay.show(self.last_status, 'Check your default input device.', duration=3)
            return
        self.active = job
        self.jobs.append(job)
        self.overlay.record('00:00', '')
        job.target = focused_editor()

    def stop(self, *, loading=False):
        if self.active:
            if loading:
                self.overlay.show('Loading\u2026', '\u062c\u0627\u0631\u064a \u062a\u062c\u0647\u064a\u0632 \u0627\u0644\u0646\u0635\u2026')
            else:
                self.overlay.hide()
            self.active.mic.stop()
            self.active = None

    def cancel(self):
        if not self.jobs:
            return
        self.stop()
        if not self.active:
            self.overlay.hide()
        job = self.jobs[-1]
        job.cancelled.set()
        if job.worker.ident is None:
            self.jobs.pop()
            job.mic.close()
        self.last_status = 'Cancelled'

    def close_session(self):
        self.stop()
        for job in self.jobs:
            job.cancelled.set()
            if job.worker.ident is not None:
                job.worker.join()
            job.mic.close()
        self.jobs.clear()

    def _deliver(self, text, target):
        # Keep successive copy-only results together until this burst ends.
        if self.uncopied:
            text = '\n'.join(filter(None, (self.uncopied, text)))
            target = None
        try:
            if self.clipboard_batch and pyperclip.paste() == self.clipboard_batch:
                text = self.clipboard_batch + '\n' + text
                target = None
            pasted = deliver(text, target)
        except pyperclip.PyperclipException:
            self.uncopied = text
            self.clipboard_batch = ''
            self.last_status = 'Clipboard busy · Retry on next recording'
            return
        self.uncopied = ''
        self.clipboard_batch = '' if pasted else text
        self.last_status = 'Paste requested · Also copied' if pasted else 'Copied · Ctrl+V to paste'

    def _complete(self, job):
        if self.active is job:
            self.stop()
        job.mic.close()
        if job.cancelled.is_set():
            self.last_status = 'Cancelled'
        elif job.text:
            self._deliver(job.transcript.restore(job.text), job.target)
        elif job.draft:
            self._deliver(job.transcript.restore(job.draft), None)
            if not self.uncopied:
                self.last_status = 'Partial preview copied · Check text'
        else:
            self.last_status = job.error or 'No speech detected · F8 to start'
        if not self.jobs:
            self.clipboard_batch = ''
            if not self.active:
                self.overlay.hide()

    def _advance(self):
        # Serialize CLI sessions without delaying capture or reordering pastes.
        if not self.jobs:
            return
        first = self.jobs[0]
        if first.worker.ident is None:
            first.worker.start()
        elif not first.worker.is_alive():
            self._complete(self.jobs.popleft())

    def tick(self):
        while not self.commands.empty():
            action = self.commands.get()
            if action == 'toggle' and not self.active:
                self.start()
            elif action in ('toggle', 'stop'):
                self.stop(loading=True)
            elif action == 'cancel':
                self.cancel()
        self._advance()
        if self.active:
            elapsed = int(time.monotonic() - self.active.mic.started)
            if elapsed >= 600:
                self.stop(loading=True)
            else:
                minutes, seconds = divmod(elapsed, 60)
                self.overlay.record(f'{minutes:02}:{seconds:02}', self.active.draft)


class Hotkeys:
    def __init__(self, commands):
        self.commands = commands
        self.candidate = None
        self.f8_down = False

    def press(self, key):
        if key == keyboard.Key.esc:
            self.commands.put('cancel')
        if self.candidate is not None:
            if key != self.candidate:
                self.candidate = False
            return
        if key not in (keyboard.Key.alt_r, keyboard.Key.alt_gr, keyboard.Key.f8):
            return
        # Windows can synthesize Left Ctrl on layouts where Right Alt is AltGr.
        modifiers = (win32con.VK_SHIFT, win32con.VK_RCONTROL, win32con.VK_LMENU,
                     win32con.VK_LWIN, win32con.VK_RWIN)
        if key == keyboard.Key.f8:
            if self.f8_down:
                return
            self.f8_down = True
            modifiers += (win32con.VK_LCONTROL, win32con.VK_RMENU)
        if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in modifiers):
            return
        if key == keyboard.Key.f8:
            self.commands.put('toggle')
        else:
            self.candidate = key

    def release(self, key):
        if key == keyboard.Key.f8:
            self.f8_down = False
        elif key in (keyboard.Key.alt_r, keyboard.Key.alt_gr):
            if key == self.candidate:
                self.commands.put('toggle')
            self.candidate = None


def main():
    mutex = win32event.CreateMutex(None, False, 'Local\\AgyDictationCLI')
    if win32api.GetLastError() == 183:
        Tray.notify_existing()
        return
    overlay = FloatingOverlay()
    app = Dictation(overlay)
    overlay.on_stop = lambda: app.commands.put('stop')
    hotkeys = Hotkeys(app.commands)
    try:
        with Tray(app) as tray, keyboard.Listener(on_press=hotkeys.press, on_release=hotkeys.release):
            tray.show_ready()
            overlay.run(tray.tick)
    finally:
        app.close_session()
        overlay.close()
        mutex.Close()


if __name__ == '__main__':
    main()
