#!/usr/bin/env python3
"""Native desktop interface for the Markdown blog publisher."""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import sys
from threading import Thread
import traceback


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("markdown", "pymdownx", "pygments", "yaml", "bs4", "bleach")


@dataclass(frozen=True)
class ProcessEvent:
    text: str | None = None
    returncode: int | None = None


def console_python():
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    if not executable.is_file():
        raise FileNotFoundError(f"Python interpreter not found: {executable}")
    return str(executable)


def missing_packages():
    importlib.invalidate_caches()
    return [name for name in PACKAGES if importlib.util.find_spec(name) is None]


def selected_source(value):
    value = value.strip().strip('"')
    if not value:
        raise ValueError("Choose a Markdown file first.")
    source = Path(value).expanduser().resolve()
    if source.suffix.lower() not in {".md", ".markdown"}:
        raise ValueError("Choose a .md or .markdown file.")
    if not source.is_file():
        raise ValueError(f"The Markdown file does not exist:\n{source}")
    return source


def publish_command(source, *, root=ROOT, update=False, preview=False, publish=False):
    command = [console_python(), "-u", str(root / "scripts" / "publish_blog.py"), str(source)]
    if update:
        command.append("--update")
    if preview:
        command.append("--dry-run")
    elif publish:
        command.append("--publish")
    return command


def run_process(command, root, events):
    environment = os.environ.copy()
    environment.update(
        PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", WNW_PUBLISHER_GUI="1",
    )
    try:
        with subprocess.Popen(
            command, cwd=root, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        ) as process:
            for line in process.stdout:
                events.put(ProcessEvent(text=line))
            returncode = process.wait()
    except OSError as error:
        events.put(ProcessEvent(text=f"Could not run the command: {error}\n"))
        returncode = 1
    events.put(ProcessEvent(returncode=returncode))


class PublisherApp:
    def __init__(self, window, source="", root=ROOT):
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
        from tkinter.scrolledtext import ScrolledText

        self.window = window
        self.root = root.resolve()
        self.tk = tk
        self.dialogs = messagebox
        self.file_dialog = filedialog
        self.events = Queue()
        self.busy = False
        self.operation = ""
        self.source = tk.StringVar(value=source)
        self.update = tk.BooleanVar(value=False)
        self.publish = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Choose a Markdown file to get started.")
        self.environment = tk.StringVar()
        self.action_text = tk.StringVar(value="Generate post locally")

        window.title("WinNewsWire Blog Publisher")
        window.geometry("860x650")
        window.minsize(720, 540)
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.report_callback_exception = self.report_error
        icon = self.root / "assets" / "favicon.ico"
        if os.name == "nt" and icon.is_file():
            window.iconbitmap(default=str(icon))
        style = ttk.Style(window)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 18, "bold"))
        style.configure("Hint.TLabel", font=("Segoe UI", 9))

        frame = ttk.Frame(window, padding=22)
        frame.grid(sticky="nsew")
        window.rowconfigure(0, weight=1)
        window.columnconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(5, weight=1)
        ttk.Label(frame, text="Publish a blog post", style="Title.TLabel").grid(sticky="w")
        ttk.Label(
            frame, text="Choose Markdown. Images, formatting, the blog index, and RSS are handled for you.",
            wraplength=780,
        ).grid(row=1, sticky="w", pady=(5, 18))

        file_frame = ttk.LabelFrame(frame, text="Markdown source", padding=12)
        file_frame.grid(row=2, sticky="ew")
        file_frame.columnconfigure(0, weight=1)
        self.source_entry = ttk.Entry(file_frame, textvariable=self.source)
        self.source_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.browse_button = ttk.Button(file_frame, text="Browse...", command=self.browse)
        self.browse_button.grid(row=0, column=1)
        ttk.Label(
            file_frame, text="Optional YAML metadata stays in the file; local image paths are relative to it.",
            style="Hint.TLabel", wraplength=720,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        options = ttk.Frame(frame)
        options.grid(row=3, sticky="ew", pady=(14, 8))
        self.update_check = ttk.Checkbutton(
            options, text="Update an existing post (keep its RSS identity)", variable=self.update,
        )
        self.update_check.grid(sticky="w")
        self.publish_check = ttk.Checkbutton(
            options, text="Also commit and push to main to deploy to Azure", variable=self.publish,
        )
        self.publish_check.grid(row=1, sticky="w", pady=(6, 0))
        self.publish.trace_add("write", self.update_action)

        actions = ttk.Frame(frame)
        actions.grid(row=4, sticky="ew", pady=(6, 12))
        self.preview_button = ttk.Button(
            actions, text="Preview changes (no writes)", command=lambda: self.run(preview=True),
        )
        self.preview_button.pack(side="left")
        self.generate_button = ttk.Button(actions, textvariable=self.action_text, command=self.run)
        self.generate_button.pack(side="left", padx=10)
        self.install_button = ttk.Button(actions, text="Install dependencies", command=self.install)
        self.install_button.pack(side="right")

        log_frame = ttk.LabelFrame(frame, text="Progress and results", padding=8)
        log_frame.grid(row=5, sticky="nsew")
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log = ScrolledText(
            log_frame, wrap="word", height=12, state="disabled", font=("Consolas", 10),
        )
        self.log.grid(sticky="nsew")
        self.progress = ttk.Progressbar(frame, mode="indeterminate")
        self.progress.grid(row=6, sticky="ew", pady=(12, 6))
        ttk.Label(frame, textvariable=self.status, wraplength=780).grid(row=7, sticky="w")
        ttk.Label(
            frame, textvariable=self.environment, style="Hint.TLabel", wraplength=780,
        ).grid(row=8, sticky="w", pady=(8, 0))
        self.controls = (
            self.source_entry, self.browse_button, self.update_check, self.publish_check,
            self.preview_button, self.generate_button, self.install_button,
        )
        self.refresh_environment()
        self.source_entry.focus_set()
        self.poll_id = window.after(100, self.poll)

    def update_action(self, *_):
        self.action_text.set("Publish to website" if self.publish.get() else "Generate post locally")

    def refresh_environment(self):
        self.missing = missing_packages()
        packages = "Packages missing: " + ", ".join(self.missing) if self.missing else "Publishing packages ready"
        node = "Node.js found" if shutil.which("node") else "Node.js missing (required to generate/publish)"
        self.environment.set(f"Python {sys.version.split()[0]}  |  {node}  |  {packages}")
        self.install_button.state(["!disabled"] if self.missing and not self.busy else ["disabled"])
        if self.missing and not self.busy:
            self.status.set("Install the missing publishing dependencies before previewing or generating.")

    def browse(self):
        chosen = self.file_dialog.askopenfilename(
            parent=self.window, title="Choose a Markdown post",
            filetypes=[("Markdown files", "*.md *.markdown"), ("All files", "*.*")],
        )
        if chosen:
            self.source.set(chosen)

    def append_log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def run(self, preview=False):
        if self.busy:
            return
        try:
            source = selected_source(self.source.get())
            self.refresh_environment()
            if self.missing:
                raise ValueError("Click 'Install dependencies' to install the missing publishing packages.")
            if not preview and not shutil.which("node"):
                raise ValueError("Install Node.js 22 or newer, then reopen the publisher. Preview changes does not require Node.js.")
            publish = self.publish.get() and not preview
            if publish and not self.dialogs.askyesno(
                "Publish to the website?",
                "This will generate the post, run checks, commit generated files, and push main to Azure.\n\n"
                "Your staging area and generated output paths must be clean. Commit the initial blog feature first.\n\n"
                "Continue?",
                parent=self.window, default="no",
            ):
                return
            command = publish_command(
                source, root=self.root, update=self.update.get(), preview=preview, publish=publish,
            )
        except (OSError, ValueError) as error:
            self.dialogs.showerror("Cannot publish", str(error), parent=self.window)
            return
        self.start(command, "preview" if preview else "publish" if publish else "generate")

    def install(self):
        if self.busy:
            return
        self.refresh_environment()
        if not self.missing:
            self.status.set("Publishing dependencies are already installed.")
            return
        if not self.dialogs.askyesno(
            "Install publishing dependencies?",
            "Install the packages listed in requirements.txt into this Python installation?\n\n"
            "This requires an internet connection. No website files will be changed.",
            parent=self.window, default="no",
        ):
            return
        try:
            command = [
                console_python(), "-u", "-m", "pip", "install", "--disable-pip-version-check",
                "--progress-bar", "off", "-r", str(self.root / "requirements.txt"),
            ]
        except OSError as error:
            self.dialogs.showerror("Cannot install dependencies", str(error), parent=self.window)
            return
        self.start(command, "install")

    def start(self, command, operation):
        self.busy = True
        self.operation = operation
        for control in self.controls:
            control.state(["disabled"])
        self.progress.start(12)
        self.status.set({
            "preview": "Checking Markdown and planning changes. No files will be written...",
            "generate": "Generating the post and running site checks...",
            "publish": "Generating, checking, committing, and pushing...",
            "install": "Installing publishing dependencies...",
        }[operation])
        self.append_log(f"\n--- {operation.upper()} ---\n{subprocess.list2cmdline(command)}\n\n")
        Thread(target=run_process, args=(command, self.root, self.events), daemon=True).start()

    def poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event.text is not None:
                    self.append_log(event.text)
                elif event.returncode is not None:
                    self.finish(event.returncode)
        except Empty:
            pass
        self.poll_id = self.window.after(100, self.poll)

    def finish(self, returncode):
        self.busy = False
        self.progress.stop()
        for control in self.controls:
            control.state(["!disabled"])
        self.refresh_environment()
        if self.operation == "install" and returncode == 0 and self.missing:
            self.append_log("Installation finished, but packages are still unavailable: " + ", ".join(self.missing) + "\n")
            returncode = 1
        if returncode == 0:
            self.status.set({
                "preview": "Preview complete. No website files were changed.",
                "generate": "Post generated locally and checks passed. Review the files, then commit and push.",
                "publish": "Committed and pushed. Azure will deploy after its checks pass.",
                "install": "Dependencies installed. Choose a Markdown file to continue.",
            }[self.operation])
        else:
            self.status.set(f"Operation failed (exit code {returncode}). See the log for details.")
            self.dialogs.showerror(
                "Operation failed",
                "The operation failed. See the progress log for the error and any recovery instructions.",
                parent=self.window,
            )

    def close(self):
        if self.busy:
            self.dialogs.showwarning(
                "Operation in progress",
                "Wait for the current operation to finish before closing. Interrupting a publish could leave incomplete changes.",
                parent=self.window,
            )
            return
        self.window.after_cancel(self.poll_id)
        self.window.destroy()

    def report_error(self, exception, value, trace):
        detail = "".join(traceback.format_exception(exception, value, trace))
        self.append_log(f"\nUnexpected interface error:\n{detail}")
        self.dialogs.showerror("Interface error", str(value), parent=self.window)


def startup_error(message):
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "WinNewsWire Blog Publisher", 0x10)
    else:
        print(message, file=sys.stderr)


def main(argv=None):
    if sys.version_info < (3, 10):
        startup_error("Python 3.10 or newer is required.")
        return 1
    try:
        import tkinter as tk
    except ImportError:
        startup_error("Python's Tcl/Tk component is missing. Repair your Python installation and enable Tcl/Tk.")
        return 1
    try:
        window = tk.Tk()
    except tk.TclError as error:
        startup_error(f"Could not start the desktop interface:\n{error}")
        return 1
    arguments = sys.argv[1:] if argv is None else argv
    PublisherApp(window, source=arguments[0] if arguments else "")
    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
