using System.Security.Principal;
using Avalonia;
using Avalonia.Controls;

namespace SparkMonitor;

/// How the Monitor was started: `--demo` for a made-up server, `--root` and `--python` for a
/// checkout and an environment other than the ones found.
public sealed record AppOptions(bool Demo, string Root, string Python)
{
    public static AppOptions Parse(string[] args)
    {
        string? root = null, python = null;
        bool demo = false;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--demo") demo = true;
            else if (args[i] == "--root" && i + 1 < args.Length) root = args[++i];
            else if (args[i] == "--python" && i + 1 < args.Length) python = args[++i];
        }
        root = Path.GetFullPath(root ?? FindRoot(AppContext.BaseDirectory) ?? FindRoot(Environment.CurrentDirectory) ?? Environment.CurrentDirectory);
        return new AppOptions(demo, root, python ?? Path.Combine(root, ".venv", "Scripts", "python.exe"));
    }

    /// The nearest folder at or above `start` that holds the Monitor's Python backend.
    private static string? FindRoot(string start)
    {
        for (var folder = new DirectoryInfo(start); folder != null; folder = folder.Parent)
            if (File.Exists(Path.Combine(folder.FullName, "spark_monitor", "backend.py"))) return folder.FullName;
        return null;
    }
}

internal static class Program
{
    public static AppOptions Options { get; private set; } = new(false, "", "");
    /// Set by a second start of the Monitor, which then leaves: the first one shows its window.
    public static EventWaitHandle? Wake { get; private set; }

    [STAThread]
    public static int Main(string[] args)
    {
        Options = AppOptions.Parse(args);
        Mutex? mutex = null;
        if (OperatingSystem.IsWindows())
        {
            string name = @"Local\vLLM-RTX-Spark-Monitor-Avalonia-" + WindowsIdentity.GetCurrent().User?.Value;
            Wake = new EventWaitHandle(false, EventResetMode.AutoReset, name + "-Open");
            mutex = new Mutex(true, name, out bool first);
            if (!first)
            {
                Wake.Set();
                return 0;
            }
        }
        try
        {
            return BuildAvaloniaApp().StartWithClassicDesktopLifetime(args, ShutdownMode.OnExplicitShutdown);
        }
        finally
        {
            mutex?.ReleaseMutex();
        }
    }

    public static AppBuilder BuildAvaloniaApp() => AppBuilder.Configure<App>().UsePlatformDetect().LogToTrace();
}
