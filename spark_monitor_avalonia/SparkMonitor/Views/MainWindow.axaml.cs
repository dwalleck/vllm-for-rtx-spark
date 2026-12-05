using Avalonia.Controls;
using Avalonia.Input.Platform;
using Avalonia.Platform.Storage;
using SparkMonitor.ViewModels;

namespace SparkMonitor.Views;

public partial class MainWindow : Window, IShell
{
    private bool closing;

    public MainWindow() => InitializeComponent();

    /// The Monitor is done: its window closed for good, not hidden.
    public event Action? Exited;

    private MainViewModel? Model => DataContext as MainViewModel;

    /// Closing the window keeps the Monitor, and its server, in the system tray.
    protected override void OnClosing(WindowClosingEventArgs e)
    {
        if (!closing && e.CloseReason == WindowCloseReason.WindowClosing)
        {
            e.Cancel = true;
            Hide();
            if (Model is { } model) model.WindowVisible = false;
        }
        base.OnClosing(e);
    }

    public void Restore()
    {
        Show();
        if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal;
        Activate();
        if (Model is { } model)
        {
            model.WindowVisible = true;
            model.PollNow();
        }
    }

    void IShell.Close()
    {
        if (closing) return;
        closing = true;
        Close();
        Exited?.Invoke();
    }

    public async Task<bool> ConfirmAsync(string action, string question)
    {
        if (!IsVisible) Restore();
        return await new ConfirmDialog(action, question).ShowDialog<bool>(this);
    }

    public async Task<string?> PickFolderAsync(string title, string? start)
    {
        var options = new FolderPickerOpenOptions { Title = title, AllowMultiple = false };
        if (!string.IsNullOrEmpty(start)) options.SuggestedStartLocation = await StorageProvider.TryGetFolderFromPathAsync(start);
        var picked = await StorageProvider.OpenFolderPickerAsync(options);
        return picked.Count > 0 ? picked[0].TryGetLocalPath() : null;
    }

    public async Task<string?> PickSaveFileAsync(string suggestedName)
    {
        var file = await StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions
        {
            SuggestedFileName = suggestedName, DefaultExtension = "json",
            FileTypeChoices = [new FilePickerFileType("JSON file") { Patterns = ["*.json"] }],
        });
        return file?.TryGetLocalPath();
    }

    public async Task CopyAsync(string text)
    {
        if (Clipboard is { } clipboard) await clipboard.SetTextAsync(text);
    }
}
