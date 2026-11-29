import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_blog_gui as gui
import publish_blog as publisher


class GuiProcessTests(unittest.TestCase):
    def test_command_flags_and_windowed_interpreter(self):
        source = Path("folder with spaces") / "post & news.md"
        preview = gui.publish_command(source, update=True, preview=True, publish=True)
        self.assertIn("--update", preview)
        self.assertIn("--dry-run", preview)
        self.assertNotIn("--publish", preview)
        self.assertEqual(preview[3], str(source))
        publish = gui.publish_command(source, publish=True)
        self.assertIn("--publish", publish)
        self.assertNotIn("--dry-run", publish)
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / "python.exe"
            executable.touch()
            with patch.object(gui.sys, "executable", str(Path(folder) / "pythonw.exe")):
                self.assertEqual(gui.console_python(), str(executable))

    def test_source_validation_and_quoted_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "a & b.MARKDOWN"
            source.write_text("# A post", encoding="utf-8")
            self.assertEqual(gui.selected_source(f' "{source}" '), source.resolve())
            for value, error in [("", "Choose"), ("missing.md", "does not exist"), ("post.txt", ".md")]:
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, error):
                    gui.selected_source(value)

    def test_worker_streams_unicode_stdout_stderr_and_exit_code(self):
        events = Queue()
        gui.run_process(
            [sys.executable, "-c",
             "import sys; print('caf\\u00e9'); print('problem', file=sys.stderr); sys.exit(7)"],
            ROOT, events,
        )
        collected = []
        while not events.empty():
            collected.append(events.get_nowait())
        self.assertIn("caf\u00e9", "".join(event.text or "" for event in collected))
        self.assertIn("problem", "".join(event.text or "" for event in collected))
        self.assertEqual(collected[-1].returncode, 7)
        self.assertTrue(all(event.returncode is None for event in collected[:-1]))

    def test_worker_reports_process_start_errors(self):
        events = Queue()
        gui.run_process([str(ROOT / "not-a-real-executable")], ROOT, events)
        self.assertIn("Could not run", events.get_nowait().text)
        self.assertEqual(events.get_nowait().returncode, 1)

    def test_windowed_mode_keeps_nested_commands_hidden(self):
        with patch.object(publisher.os, "name", "nt"), patch.dict(
            publisher.os.environ, {"WNW_PUBLISHER_GUI": "1"}
        ), patch.object(
            publisher.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True
        ), patch.object(publisher.subprocess, "run") as run:
            publisher.run_command(["node", "--version"], check=True)
            self.assertEqual(run.call_args.kwargs["creationflags"], 0x08000000)


class GuiWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tcl/Tk is not installed.")
        try:
            self.window = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No desktop display is available: {error}")
        self.window.withdraw()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.site = self.folder / "site"
        self.site.mkdir()
        for name in ("blog", "scripts"):
            shutil.copytree(ROOT / name, self.site / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "rss.xml", self.site / "rss.xml")
        self.source = self.folder / "post & news.md"
        self.source.write_text("# A GUI post\n\nAn introduction.", encoding="utf-8")
        self.app = gui.PublisherApp(self.window, source=str(self.source), root=self.site)
        self.addCleanup(self.close_window)

    def close_window(self):
        self.app.busy = False
        self.app.close()

    def test_real_preview_runs_responsively_without_writing(self):
        before = {path: path.read_bytes() for path in self.site.rglob("*") if path.is_file()}
        self.app.run(preview=True)
        self.assertTrue(self.app.busy)
        self.assertTrue(self.app.generate_button.instate(["disabled"]))
        deadline = time.monotonic() + 15
        while self.app.busy and time.monotonic() < deadline:
            self.window.update()
            time.sleep(0.02)
        self.assertFalse(self.app.busy)
        self.assertIn("Preview complete", self.app.status.get())
        self.assertIn("Would publish: A GUI post", self.app.log.get("1.0", "end"))
        self.assertFalse(self.app.generate_button.instate(["disabled"]))
        after = {path: path.read_bytes() for path in self.site.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_git_publishing_requires_confirmation_and_preview_never_pushes(self):
        self.app.publish.set(True)
        self.app.update.set(True)
        self.assertEqual(self.app.action_text.get(), "Publish to website")
        with patch.object(self.app.dialogs, "askyesno", return_value=False) as confirm, patch.object(
            self.app, "start"
        ) as start, patch.object(gui.shutil, "which", return_value="node"):
            self.app.run()
            confirm.assert_called_once()
            start.assert_not_called()
        with patch.object(self.app.dialogs, "askyesno", return_value=True), patch.object(
            self.app, "start"
        ) as start, patch.object(gui.shutil, "which", return_value="node"):
            self.app.run()
            self.assertIn("--publish", start.call_args.args[0])
            self.assertIn("--update", start.call_args.args[0])
        with patch.object(self.app.dialogs, "askyesno") as confirm, patch.object(self.app, "start") as start:
            self.app.run(preview=True)
            confirm.assert_not_called()
            self.assertIn("--dry-run", start.call_args.args[0])
            self.assertNotIn("--publish", start.call_args.args[0])

    def test_busy_state_blocks_closing_and_errors_restore_controls(self):
        with patch.object(gui, "Thread"):
            self.app.start(["test-command"], "generate")
        with patch.object(self.app.dialogs, "showwarning") as warning:
            self.app.close()
            warning.assert_called_once()
            self.assertTrue(self.window.winfo_exists())
        with patch.object(self.app.dialogs, "showerror") as error:
            self.app.finish(1)
            error.assert_called_once()
        self.assertFalse(self.app.busy)
        self.assertFalse(self.app.generate_button.instate(["disabled"]))
        self.assertIn("failed", self.app.status.get())

    def test_missing_packages_offer_explicit_installation(self):
        with patch.object(gui, "missing_packages", return_value=["markdown"]), patch.object(
            self.app.dialogs, "askyesno", return_value=True
        ), patch.object(self.app, "start") as start:
            self.app.refresh_environment()
            self.assertFalse(self.app.install_button.instate(["disabled"]))
            self.app.install()
            self.assertIn("pip", start.call_args.args[0])
            self.assertIn(str(self.site / "requirements.txt"), start.call_args.args[0])
            self.assertEqual(start.call_args.args[1], "install")
        with patch.object(gui, "missing_packages", return_value=[]), patch.object(self.app, "start") as start:
            self.app.install()
            start.assert_not_called()

    def test_missing_node_blocks_generation_but_not_dry_run(self):
        with patch.object(gui.shutil, "which", return_value=None), patch.object(
            self.app.dialogs, "showerror"
        ) as error, patch.object(self.app, "start") as start:
            self.app.run()
            self.assertIn("Node.js", error.call_args.args[1])
            start.assert_not_called()
            self.app.run(preview=True)
            self.assertIn("--dry-run", start.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
