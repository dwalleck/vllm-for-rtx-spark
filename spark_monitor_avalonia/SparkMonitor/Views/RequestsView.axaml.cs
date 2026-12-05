using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;

namespace SparkMonitor.Views;

public partial class RequestsView : UserControl
{
    public RequestsView() => InitializeComponent();

    /// Ctrl+F goes to the search field.
    protected override void OnAttachedToVisualTree(Avalonia.VisualTreeAttachmentEventArgs e)
    {
        base.OnAttachedToVisualTree(e);
        if (TopLevel.GetTopLevel(this) is { } top) top.AddHandler(KeyDownEvent, Find, RoutingStrategies.Tunnel);
    }

    protected override void OnDetachedFromVisualTree(Avalonia.VisualTreeAttachmentEventArgs e)
    {
        if (TopLevel.GetTopLevel(this) is { } top) top.RemoveHandler(KeyDownEvent, Find);
        base.OnDetachedFromVisualTree(e);
    }

    private void Find(object? sender, KeyEventArgs e)
    {
        if (e.Key != Key.F || e.KeyModifiers != KeyModifiers.Control || DataContext is not ViewModels.MainViewModel model) return;
        model.Section = ViewModels.Section.Requests;
        SearchBox.Focus();
        e.Handled = true;
    }
}
