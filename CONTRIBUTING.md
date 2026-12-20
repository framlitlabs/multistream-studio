# Contributing to MultiStream Studio

Bug reports, documentation, tests and code changes are welcome. You can work on the dashboard without a streaming account or a stream key.

1. [Search issues](https://github.com/framlitlabs/multistream-studio/issues) for similar reports. For a large change, describe the workflow you want to improve before starting.
2. Fork the repository, clone your fork and follow the [Windows setup](README.md#run-on-windows).
3. Create a branch with `git switch -c fix/preview-scaling` or another descriptive name.
4. Make a focused change, add a regression test when practical, and run the checks below.
5. Review `git diff --cached` before committing. Push the branch to your fork and open a pull request against `main`.

## Run the checks

From the project root in PowerShell, using the virtual environment from the README, run

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use temporary profiles and sample destinations. They open a Windows desktop window briefly and never send a stream. CI runs them on Python 3.12 and 3.14.

To reload the app as you edit Python modules, run `.\.venv\Scripts\python.exe scripts\dev_runner.py`. Use this mode only for local previews. A reload terminates the running UI.

## Find your way around

| Area | Files |
| --- | --- |
| Launcher and main window | `main.py`, `multistream/app.py` |
| Stream cards and list mode | `multistream/stream_card.py`, `multistream/dashboard_tools.py` |
| FFmpeg arguments, workers and reconnects | `multistream/stream_engine.py` |
| Video, audio and multiview | `multistream/video_preview.py`, `multistream/multiview_window.py` |
| Settings, persistence and shared widgets | `multistream/settings_dialog.py`, `multistream/utils.py` |
| Version and Windows packaging | `multistream/version.py`, `build_exe.bat`, `installer/`, [build guide](docs/build.md) |

Keep UI work on the Tk thread. Cover changes to output settings with command tests and preserve older profiles when changing saved fields.

## Reporting safely

Use a blank profile and the [generated test clip](README.md#try-a-local-preview) for screenshots. Never post exported JSON, real stream keys, full FFmpeg command lines or private video. If a key is exposed, replace it with the streaming provider before continuing.

Contributions are published under the project's [MIT license](LICENSE). Include only work you have permission to contribute.
