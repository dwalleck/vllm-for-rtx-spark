using Avalonia;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Markup.Xaml;
using Avalonia.Threading;
using SparkMonitor.Backend;
using SparkMonitor.ViewModels;
using SparkMonitor.Views;

namespace SparkMonitor;

public partial class App : Application
{
    private MainWindow? window;
    private MainViewModel? model;
    private RegisteredWaitHandle? waking;

    public override void Initialize() => AvaloniaXamlLoader.Load(this);

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
        {
            var options = Program.Options;
            model = new MainViewModel(() => options.Demo ? new DemoBackend() : new ProcessBackend(options.Python, options.Root), options.Root);
            window = new MainWindow { DataContext = model };
            window.Exited += () =>
            {
                model.Dispose();
                desktop.Shutdown();
            };
            model.Shell = window;
            desktop.MainWindow = window;
            model.Start();
            if (Program.Wake is { } wake)
                waking = ThreadPool.RegisterWaitForSingleObject(wake, (_, _) => Dispatcher.UIThread.Post(() => window.Restore()), null, -1, false);
            desktop.Exit += (_, _) => waking?.Unregister(null);
        }
        base.OnFrameworkInitializationCompleted();
    }

    private void OpenClicked(object? sender, EventArgs e) => window?.Restore();

    private void ExitClicked(object? sender, EventArgs e) => _ = model?.Exit();
}
