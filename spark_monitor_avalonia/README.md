# vLLM Monitor, Avalonia UI

An alternate window for vLLM Monitor, built with [Avalonia](https://avaloniaui.net). It sits beside the original WinForms Monitor in `spark_monitor/` and does not replace it: the installer, the Start menu shortcut and the release package still use the original.

It talks to the same Python backend (`python -u -m spark_monitor.backend`) over the same JSON-lines pipe, so models, profiles, downloads and the server behave exactly as they do in the original.

## Run

Needs the .NET 10 SDK.

```powershell
# Against this checkout's backend and its .venv
dotnet run --project spark_monitor_avalonia/SparkMonitor

# Against an installed Monitor's backend and environment
dotnet run --project spark_monitor_avalonia/SparkMonitor -- --root "$env:LOCALAPPDATA\Programs\vLLM for RTX Spark\0.2.1"

# With a made-up server: no GPU, weights or Python needed
dotnet run --project spark_monitor_avalonia/SparkMonitor -- --demo
```

| Option | Meaning |
| --- | --- |
| `--demo` | Use a built-in stand-in for the backend. |
| `--root <folder>` | The checkout that holds `spark_monitor/backend.py`. Found by walking up from the app by default. |
| `--python <python.exe>` | The Python to run the backend with. Defaults to `<root>\.venv\Scripts\python.exe`. |

Closing the window keeps Monitor, and any server it started, in the system tray. Exit from the tray icon or the `···` menu.

Both Monitors can be open at once, but a server belongs to the one that started it: the other shows it as external and read-only.

## Layout

- **Server** (opens first): activity figures and recent requests, any problem or download, the models and profiles to pick from, model files, and configuration, in one column of cards. The bar at the bottom names what runs and holds Start, Stop and Restart.
- **Requests**: the recent requests in a sidebar with search and a status filter; beside it the picked request's timings, token counts, prompt, response and JSON.
- **Logs** (`Ctrl+J`): a drawer with the server's log, the Monitor's events, and the Monitor's own diagnostics.

## Test

```powershell
dotnet test spark_monitor_avalonia/SparkMonitor.Tests
```

The tests drive the view model against the demo backend and render the window off screen to `spark_monitor_avalonia/artifacts/screenshots/` in light and dark.

One test talks to the real Python backend (status and profile selection only; it never starts a server). It is skipped unless `SPARK_MONITOR_PYTHON` names a Python that has the backend's dependencies:

```powershell
$env:SPARK_MONITOR_PYTHON = "$PWD\.venv\Scripts\python.exe"
dotnet test spark_monitor_avalonia/SparkMonitor.Tests
```
