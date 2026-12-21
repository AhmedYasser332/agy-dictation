# Antigravity Dictation

Windows tray dictation for English and Egyptian Arabic, with a live preview. F8 or Right Alt starts and stops recording. Esc cancels. Results go to the clipboard and paste only when the original editable field still has focus. Exit from the tray menu.

## Setup

Use Python 3.13 for Windows with Tk, python.exe and pythonw.exe on PATH, and a signed-in Antigravity CLI installed under %LOCALAPPDATA%\agy\bin. Close the existing tray app before updating. Run the following in PowerShell.

```powershell
.\install.ps1
```

Launch Antigravity Dictation from the desktop shortcut. The app lives in %LOCALAPPDATA%\AgyDictation. The CLI receives microphone audio and uses your signed-in account. The app exports a temporary draft via the CLI editor and deletes its temporary directory at session end. Windows clipboard history may retain pasted text.

For development, install requirements.txt into a virtual environment and run python -m unittest. The CLI terminal layout and editor shortcut may change with CLI updates.
