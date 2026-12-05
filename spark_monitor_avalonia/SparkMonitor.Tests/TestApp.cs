using Avalonia;
using Avalonia.Headless;
using Avalonia.Markup.Xaml.Styling;
using Avalonia.Styling;
using Avalonia.Themes.Fluent2;

[assembly: AvaloniaTestApplication(typeof(SparkMonitor.Tests.TestApp))]

namespace SparkMonitor.Tests;

/// The Monitor's styles without its tray icon or its backend, drawn off screen by Skia so that a
/// window's frame can be saved as a picture.
public class TestApp : Application
{
    public override void Initialize()
    {
        RequestedThemeVariant = ThemeVariant.Dark;
        Styles.Add(new Fluent2Theme());
        Styles.Add(new StyleInclude(new Uri("avares://SparkMonitor.Tests")) { Source = new Uri("avares://SparkMonitor/Theme/Theme.axaml") });
    }

    public static AppBuilder BuildAvaloniaApp() => AppBuilder.Configure<TestApp>()
        .UseSkia()
        .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false });
}
