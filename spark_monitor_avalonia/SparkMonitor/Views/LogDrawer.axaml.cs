using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Threading;
using SparkMonitor.ViewModels;

namespace SparkMonitor.Views;

public partial class LogDrawer : UserControl
{
    private double? dragFrom, heightFrom;

    public LogDrawer()
    {
        InitializeComponent();
        Grip.PointerPressed += (_, e) =>
        {
            if (DataContext is not MainViewModel model || TopLevel.GetTopLevel(this) is not { } top) return;
            dragFrom = e.GetPosition(top).Y;
            heightFrom = model.DrawerHeight;
            e.Pointer.Capture(Grip);
        };
        Grip.PointerMoved += (_, e) =>
        {
            if (dragFrom is not { } from || heightFrom is not { } height || DataContext is not MainViewModel model
                || TopLevel.GetTopLevel(this) is not { } top) return;
            model.DrawerHeight = Math.Clamp(height + from - e.GetPosition(top).Y, 120, Math.Max(120, top.Bounds.Height - 220));
        };
        Grip.PointerReleased += (_, e) =>
        {
            dragFrom = null;
            e.Pointer.Capture(null);
        };
        // The log follows its end while it shows it, and stays put once scrolled up.
        Log.PropertyChanged += (_, e) =>
        {
            if (e.Property != TextBlock.TextProperty) return;
            bool following = Scroll.Offset.Y >= Scroll.Extent.Height - Scroll.Viewport.Height - 24;
            if (following) Dispatcher.UIThread.Post(Scroll.ScrollToEnd, DispatcherPriority.Background);
        };
    }
}
