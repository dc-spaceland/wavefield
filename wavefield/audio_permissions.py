"""Snap audio permission detection and the pre-renderer setup dialog.

Never acquire privileges or enable an audio input implicitly. This module
needs only the standard library; Tk is imported only for the graphical dialog.
"""
from __future__ import annotations

from enum import Enum
import os
import re
import subprocess
import sys

from app_identity import APP_WM_CLASS, icon_path


class AudioPermission(str, Enum):
    NOT_APPLICABLE = "not-applicable"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    UNKNOWN = "unknown"


def audio_connect_command():
    """The command is displayed/copied, never executed by Wavefield."""
    instance = os.environ.get("SNAP_INSTANCE_NAME", "wavefield")
    if not re.fullmatch(r"wavefield(?:_[a-z0-9]{1,10})?", instance):
        instance = "wavefield"
    return f"sudo snap connect {instance}:audio-record"


def snap_audio_permission():
    """Check only when running as the Wavefield Snap, using snapd's own tool."""
    if os.environ.get("SNAP_NAME") != "wavefield" or not os.environ.get("SNAP"):
        return AudioPermission.NOT_APPLICABLE
    try:
        result = subprocess.run(
            ["snapctl", "is-connected", "audio-record"],
            capture_output=True, text=True, timeout=2, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return AudioPermission.UNKNOWN
    if result.returncode == 0:
        return AudioPermission.CONNECTED
    # snapctl returns 1, silently, when the named interface is disconnected.
    # An error message or another exit status is not evidence of denial.
    if result.returncode == 1 and not result.stderr.strip():
        return AudioPermission.DISCONNECTED
    return AudioPermission.UNKNOWN


def startup_audio_choice(mode, *, check=None, prompt=None):
    """Return live, demo (temporary), quit, or normal (no setup necessary)."""
    if mode == "demo":
        return "normal"
    check = check or snap_audio_permission
    if check() != AudioPermission.DISCONNECTED:
        return "normal"
    prompt = prompt or show_permission_setup
    return prompt(check=check)


class PermissionSetupDialog:
    """A small native dialog; Retry is a read-only permission check."""
    def __init__(self, root, check):
        import tkinter as tk
        self.root = root
        self.check = check
        self.result = "quit"
        self.command = audio_connect_command()
        bg, fg, muted, accent, panel = "#101821", "#eaf2f9", "#9dafbe", "#70d8ed", "#1b2935"
        root.title("Wavefield — Audio setup")
        root.configure(bg=bg)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", lambda: self.finish("quit"))
        root.bind("<Escape>", lambda _: self.finish("quit"))
        try:
            path = icon_path(128)
            if path is not None:
                self.icon = tk.PhotoImage(master=root, file=str(path))
                root.iconphoto(True, self.icon)
        except (tk.TclError, OSError):
            pass

        content = tk.Frame(root, bg=bg, padx=24, pady=22)
        content.pack(fill="both", expand=True)
        tk.Label(content, text="Enable live audio", bg=bg, fg=fg,
                 font=("Sans", 20, "bold"), anchor="w").pack(fill="x")
        tk.Label(content, text=(
            "Wavefield needs permission to listen to system audio or a selected "
            "input. The Snap is installed, but audio recording access is not enabled."
        ), bg=bg, fg=fg, justify="left", wraplength=490, anchor="w",
            font=("Sans", 11)).pack(fill="x", pady=(12, 10))
        tk.Label(content, text="Open Terminal and run:", bg=bg, fg=accent,
                 font=("Sans", 10, "bold"), anchor="w").pack(fill="x", pady=(5, 5))
        command_row = tk.Frame(content, bg=panel, padx=8, pady=8)
        command_row.pack(fill="x")
        self.command_var = tk.StringVar(master=root, value=self.command)
        entry = tk.Entry(command_row, textvariable=self.command_var, state="readonly",
                         readonlybackground=panel, fg=fg, font=("Monospace", 10),
                         bd=0, highlightthickness=0, width=40)
        entry.pack(side="left", fill="x", expand=True, padx=(3, 7))

        def button(parent, text, action, primary=False):
            return tk.Button(parent, text=text, command=action,
                             bg="#226c80" if primary else panel, fg=fg,
                             activebackground="#33879c" if primary else "#2a4050",
                             activeforeground=fg, relief="flat", bd=0,
                             highlightthickness=1, highlightbackground="#263746",
                             highlightcolor=accent, padx=12, pady=9,
                             font=("Sans", 10), takefocus=True)

        button(command_row, "Copy", self.copy_command).pack(side="right")
        tk.Label(content, text="Audio is analyzed in memory; it is not saved or sent.",
                 bg=bg, fg=muted, justify="left", wraplength=490, anchor="w",
                 font=("Sans", 9)).pack(fill="x", pady=(12, 6))
        self.status = tk.StringVar(master=root, value="After granting permission, select Check again.")
        tk.Label(content, textvariable=self.status, bg=bg, fg=accent, justify="left",
                 wraplength=490, anchor="w", font=("Sans", 10)).pack(fill="x", pady=(2, 15))
        actions = tk.Frame(content, bg=bg)
        actions.pack(fill="x")
        button(actions, "Exit", lambda: self.finish("quit")).pack(side="left")
        self.retry_button = button(actions, "Check again", self.retry, primary=True)
        self.retry_button.pack(side="right")
        button(actions, "Continue in demo", lambda: self.finish("demo")).pack(side="right", padx=8)
        root.update_idletasks()
        width, height = root.winfo_reqwidth(), root.winfo_reqheight()
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2)
        root.geometry(f"{width}x{height}+{x}+{y}")
        self.retry_button.focus_set()

    def copy_command(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.command)
        self.status.set("Command copied. Run it in Terminal, then select Check again.")

    def retry(self):
        self.status.set("Checking audio permission…")
        self.root.update_idletasks()
        permission = self.check()
        if permission == AudioPermission.CONNECTED:
            self.finish("live")
        elif permission == AudioPermission.DISCONNECTED:
            self.status.set("Audio permission is still disabled. Run the command and try again.")
        else:
            self.status.set("Unable to verify permission. Try again or continue in demo mode.")

    def finish(self, result):
        self.result = result
        self.root.quit()


def show_permission_setup(*, check=None):
    import tkinter as tk
    try:
        root = tk.Tk(className=APP_WM_CLASS)
    except tk.TclError as exc:
        # Do not fail startup when Tk is inaccessible; the regular input
        # controller will safely show permission instructions without recording.
        print(f"Wavefield audio setup unavailable: {exc}. Run {audio_connect_command()}",
              file=sys.stderr, flush=True)
        return "normal"
    try:
        dialog = PermissionSetupDialog(root, check or snap_audio_permission)
        root.mainloop()
        return dialog.result
    finally:
        root.destroy()
