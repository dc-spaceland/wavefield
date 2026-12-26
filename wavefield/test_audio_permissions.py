"""Permission checks and pre-renderer dialog tests; never invoke real sudo."""
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

from audio_permissions import (AudioPermission, PermissionSetupDialog,
                               audio_connect_command, snap_audio_permission,
                               startup_audio_choice)


SNAP_ENV = {"SNAP_NAME": "wavefield", "SNAP": "/snap/wavefield/1"}


class PermissionTests(unittest.TestCase):
    def test_native_debian_launch_does_not_use_snapctl(self):
        with patch.dict(os.environ, {}, clear=True), patch("audio_permissions.subprocess.run") as run:
            self.assertEqual(snap_audio_permission(), AudioPermission.NOT_APPLICABLE)
            run.assert_not_called()

    def test_check_uses_snapctl_and_distinguishes_denial_from_errors(self):
        with patch.dict(os.environ, SNAP_ENV, clear=True), patch("audio_permissions.subprocess.run") as run:
            for code, stderr, expected in [
                (0, "", AudioPermission.CONNECTED),
                (1, "", AudioPermission.DISCONNECTED),
                (1, "error: cannot find snap", AudioPermission.UNKNOWN),
                (2, "", AudioPermission.UNKNOWN),
            ]:
                run.return_value = subprocess.CompletedProcess([], code, "", stderr)
                self.assertEqual(snap_audio_permission(), expected)
                run.assert_called_with(["snapctl", "is-connected", "audio-record"],
                                       capture_output=True, text=True, timeout=2, check=False)
            for error in (FileNotFoundError(), subprocess.TimeoutExpired("snapctl", 2)):
                run.side_effect = error
                self.assertEqual(snap_audio_permission(), AudioPermission.UNKNOWN)

    def test_displayed_command_supports_parallel_instance_and_rejects_bad_names(self):
        with patch.dict(os.environ, SNAP_ENV, clear=True):
            self.assertEqual(audio_connect_command(), "sudo snap connect wavefield:audio-record")
            os.environ["SNAP_INSTANCE_NAME"] = "wavefield_test"
            self.assertEqual(audio_connect_command(), "sudo snap connect wavefield_test:audio-record")
            os.environ["SNAP_INSTANCE_NAME"] = "wavefield; something-else"
            self.assertEqual(audio_connect_command(), "sudo snap connect wavefield:audio-record")

    def test_no_prompt_for_native_connected_unknown_or_explicit_demo(self):
        prompt, check = Mock(), Mock()
        self.assertEqual(startup_audio_choice("demo", check=check, prompt=prompt), "normal")
        check.assert_not_called()
        for permission in (AudioPermission.NOT_APPLICABLE, AudioPermission.CONNECTED, AudioPermission.UNKNOWN):
            check.return_value = permission
            self.assertEqual(startup_audio_choice("system", check=check, prompt=prompt), "normal")
        prompt.assert_not_called()

    def test_disconnected_live_inputs_get_setup_choices(self):
        check = Mock(return_value=AudioPermission.DISCONNECTED)
        for mode in ("system", "source"):
            for choice in ("live", "demo", "quit"):
                prompt = Mock(return_value=choice)
                self.assertEqual(startup_audio_choice(mode, check=check, prompt=prompt), choice)
                prompt.assert_called_once_with(check=check)


class PermissionDialogTests(unittest.TestCase):
    """Real Tk widgets under the Debian CI workflow's Xvfb display."""
    def test_copy_check_again_and_continue_in_demo(self):
        import tkinter as tk
        root = tk.Tk()
        self.addCleanup(root.destroy)
        check = Mock(side_effect=[AudioPermission.DISCONNECTED,
                                  AudioPermission.UNKNOWN, AudioPermission.CONNECTED])
        with patch.dict(os.environ, SNAP_ENV, clear=False):
            dialog = PermissionSetupDialog(root, check)
        root.update()
        dialog.copy_command()
        self.assertEqual(root.clipboard_get(), "sudo snap connect wavefield:audio-record")
        self.assertIn("Command copied", dialog.status.get())
        with patch.object(root, "quit") as quit_loop:
            dialog.retry()
            self.assertIn("still disabled", dialog.status.get())
            quit_loop.assert_not_called()
            dialog.retry()
            self.assertIn("Unable to verify", dialog.status.get())
            quit_loop.assert_not_called()
            dialog.retry()
            self.assertEqual(dialog.result, "live")
            quit_loop.assert_called_once()
            dialog.finish("demo")
            self.assertEqual(dialog.result, "demo")
            dialog.finish("quit")
            self.assertEqual(dialog.result, "quit")


if __name__ == "__main__":
    unittest.main()
