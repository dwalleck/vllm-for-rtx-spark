using System.Collections.ObjectModel;
using System.Text.Json;
using Avalonia;
using Avalonia.Headless;
using Avalonia.Headless.XUnit;
using Avalonia.Styling;
using Avalonia.Threading;
using SparkMonitor.Backend;
using SparkMonitor.ViewModels;
using SparkMonitor.Views;
using Xunit;

namespace SparkMonitor.Tests;

public class MonitorTests
{
    private sealed class FakeShell : IShell
    {
        public List<string> Asked { get; } = [];
        public bool Answer { get; set; } = true;
        public bool Closed { get; private set; }
        public string? Copied { get; private set; }

        public Task<bool> ConfirmAsync(string action, string question)
        {
            Asked.Add(action);
            return Task.FromResult(Answer);
        }

        public Task<string?> PickFolderAsync(string title, string? start) => Task.FromResult<string?>(@"E:\weights");
        public Task<string?> PickSaveFileAsync(string suggestedName) => Task.FromResult<string?>(null);
        public Task CopyAsync(string text) { Copied = text; return Task.CompletedTask; }
        public void Close() => Closed = true;
    }

    private sealed class Clock
    {
        public double Now = 1000;
    }

    private static string Root
    {
        get
        {
            for (var folder = new DirectoryInfo(AppContext.BaseDirectory); folder != null; folder = folder.Parent)
                if (File.Exists(Path.Combine(folder.FullName, "spark_monitor", "backend.py"))) return folder.FullName;
            throw new DirectoryNotFoundException("The repository's root was not found.");
        }
    }

    private static async Task<(MainViewModel Model, FakeShell Shell, Clock Clock)> Open(bool running)
    {
        var clock = new Clock();
        var shell = new FakeShell();
        var model = new MainViewModel(() => new DemoBackend(running, () => clock.Now), Root) { Shell = shell };
        model.Start(poll: false);
        await model.RefreshAsync();
        return (model, shell, clock);
    }

    [AvaloniaFact]
    public async Task A_stopped_server_with_its_weights_offers_Start()
    {
        var (model, _, _) = await Open(running: false);
        Assert.True(model.Loaded);
        Assert.Equal("Start", model.PrimaryText);
        Assert.True(model.PrimaryEnabled);
        Assert.False(model.ShowStop);
        Assert.False(model.ShowActivity);
        Assert.Equal(2, model.Models.Count);
        Assert.Equal(3, model.Profiles.Count);
        Assert.Single(model.Profiles, profile => profile.Selected);
        Assert.Contains("Ready to start", model.BarDetail);
        Assert.Contains("max-model-len", model.YamlText);
    }

    [AvaloniaFact]
    public async Task Starting_shows_the_load_then_the_activity()
    {
        var (model, _, clock) = await Open(running: false);
        await model.PrimaryCommand.ExecuteAsync(null);
        Assert.True(model.IsStarting);
        Assert.True(model.LightLoading);
        Assert.False(model.ShowPrimary);
        Assert.True(model.StopEnabled);
        Assert.False(model.CanSelect);
        clock.Now += 4;
        await model.RefreshAsync();
        Assert.False(model.IsStarting);
        Assert.True(model.ShowActivity);
        Assert.Equal("View Requests", model.PrimaryText);
        Assert.Contains("Running · Port 8000", model.BarDetail);
        Assert.True(model.CanCopy);
        Assert.Equal("Qwen3.8-Flash-Next FP4", model.ServerTitle);
    }

    [AvaloniaFact]
    public async Task A_model_without_weights_downloads_them_then_starts()
    {
        var (model, _, clock) = await Open(running: false);
        await model.SelectModelCommand.ExecuteAsync(model.Models[1]);
        Assert.True(model.Models[1].Selected);
        Assert.Single(model.Profiles);
        Assert.Equal("Download and Start", model.PrimaryText);
        Assert.Contains("GiB to download", model.WeightsText);
        await model.PrimaryCommand.ExecuteAsync(null);
        Assert.True(model.IsDownloading);
        Assert.Equal("Cancel Download", model.PrimaryText);
        Assert.False(model.CanChangeFiles);
        clock.Now += 9;
        await model.RefreshAsync();
        Assert.False(model.IsDownloading);
        Assert.True(model.IsStarting);
    }

    [AvaloniaFact]
    public async Task The_figures_move_while_a_request_answers()
    {
        var (model, _, clock) = await Open(running: false);
        await model.PrimaryCommand.ExecuteAsync(null);
        RequestItem? answering = null;
        for (int second = 0; second < 300 && answering == null; second++)
        {
            clock.Now += 1;
            await model.RefreshAsync();
            answering = model.Requests.FirstOrDefault(item => item.Status == "decode");
        }
        Assert.NotNull(answering);
        Assert.DoesNotContain(model.Requests, item => item.Status == "completed");
        Assert.False(model.Answering.Empty);
        Assert.False(model.Reading.Empty);
        Assert.False(model.FirstToken.Empty);
        Assert.Contains("tok/s", answering.Facts);
        string before = answering.Headline;
        clock.Now += 1;
        await model.RefreshAsync();
        Assert.Equal("decode", answering.Status);
        Assert.NotEqual(before, answering.Headline);
    }

    [AvaloniaFact]
    public async Task A_running_server_lists_its_requests_and_reads_the_picked_one()
    {
        var (model, _, _) = await Open(running: true);
        Assert.True(model.ShowActivity);
        Assert.Equal(9, model.Requests.Count);
        Assert.False(model.Answering.Empty);
        Assert.Contains("9 · ", model.RequestTotals);
        model.StatusFilter = 1;
        Assert.All(model.Visible, item => Assert.True(item.Active));
        model.StatusFilter = 0;
        model.Search = model.Requests[4].ShortId;
        Assert.Single(model.Visible);
        model.OpenRequestCommand.Execute(model.Requests[4]);
        Assert.True(model.IsRequests);
        Assert.Equal(9, model.Visible.Count);
        Assert.Contains("<|im_start|>system", model.PromptText);
        Assert.Contains("\"prompt\"", model.JsonText);
        Assert.False(model.TimingFigures[2].Empty);
        model.ShowContent = false;
        Assert.DoesNotContain("im_start", model.PromptText);
        Assert.DoesNotContain("\"prompt\"", model.JsonText);
    }

    [AvaloniaFact]
    public async Task Stop_asks_first()
    {
        var (model, shell, clock) = await Open(running: true);
        shell.Answer = false;
        await model.StopCommand.ExecuteAsync(null);
        Assert.Equal(["Stop Server"], shell.Asked);
        Assert.True(model.ShowActivity);
        shell.Answer = true;
        await model.StopCommand.ExecuteAsync(null);
        Assert.Contains("Stopping…", model.BarDetail);
        clock.Now += 2;
        await model.RefreshAsync();
        Assert.Equal("Start", model.PrimaryText);
        Assert.True(model.CanSelect);
    }

    [AvaloniaFact]
    public async Task Exit_stops_a_running_server_only_once_agreed()
    {
        var (model, shell, _) = await Open(running: true);
        shell.Answer = false;
        await model.Exit();
        Assert.False(shell.Closed);
        shell.Answer = true;
        await model.Exit();
        Assert.True(shell.Closed);
    }

    [AvaloniaFact]
    public void A_backend_that_cannot_start_offers_Reconnect()
    {
        var model = new MainViewModel(() => new ProcessBackend(@"C:\nowhere\python.exe", Root), Root);
        model.Start(poll: false);
        Assert.False(model.Connected);
        Assert.Equal("Reconnect", model.PrimaryText);
        Assert.True(model.PrimaryEnabled);
        Assert.True(model.ShowNotice);
        Assert.Contains("No Python", model.NoticeMessage);
        Assert.Contains("No Python", model.MonitorLog);
    }

    [Fact]
    public void Sync_keeps_the_items_both_hold()
    {
        var target = new ObservableCollection<string> { "a", "b", "c", "d" };
        int resets = 0;
        target.CollectionChanged += (_, e) => resets += e.Action == System.Collections.Specialized.NotifyCollectionChangedAction.Reset ? 1 : 0;
        target.Sync(["e", "d", "b", "a"]);
        Assert.Equal(["e", "d", "b", "a"], target);
        Assert.Equal(0, resets);
    }

    /// The real backend, where SPARK_MONITOR_PYTHON names a Python with PyYAML: its status reads as
    /// the Monitor expects, and a profile can be picked. No server is started.
    [Fact]
    public async Task The_Python_backend_answers_status_and_select()
    {
        string? python = Environment.GetEnvironmentVariable("SPARK_MONITOR_PYTHON");
        Assert.SkipWhen(string.IsNullOrEmpty(python), "Set SPARK_MONITOR_PYTHON to run against the Python backend.");
        var limit = TimeSpan.FromSeconds(30);
        var cancel = TestContext.Current.CancellationToken;
        using var backend = new ProcessBackend(python!, Root);
        backend.Start();
        var status = (await backend.SendAsync("status").WaitAsync(limit, cancel)).Deserialize<Snapshot>(Protocol.Json)!;
        Assert.NotEmpty(status.Profiles);
        Assert.Contains(status.Profiles, profile => profile.Id == status.Profile);
        Assert.NotNull(status.Server?.State);
        Assert.NotNull(status.Model);
        var other = status.Profiles.First(profile => profile.Id != status.Profile);
        if (status.Server!.State is "stopped" or "failed" or "occupied")
        {
            await backend.SendAsync("select", "profile", other.Id).WaitAsync(limit, cancel);
            var after = (await backend.SendAsync("status").WaitAsync(limit, cancel)).Deserialize<Snapshot>(Protocol.Json)!;
            Assert.Equal(other.Id, after.Profile);
            var unknown = await Assert.ThrowsAsync<BackendException>(() => backend.SendAsync("select", "profile", "no-such-profile"));
            Assert.Equal("Unknown profile.", unknown.Message);
        }
        else
        {
            // A server is up on this profile's port, as one the original Monitor started: the
            // backend refuses the change, in words the window shows.
            var refused = await Assert.ThrowsAsync<BackendException>(() => backend.SendAsync("select", "profile", other.Id));
            Assert.Equal("Stop the server before changing the model or profile.", refused.Message);
        }
        await backend.SendAsync("quit").WaitAsync(limit, cancel);
    }

    /// Pictures of the window, to look at: artifacts/screenshots.
    [AvaloniaTheory]
    [InlineData("dark")]
    [InlineData("light")]
    public async Task The_window_draws(string theme)
    {
        Application.Current!.RequestedThemeVariant = theme == "dark" ? ThemeVariant.Dark : ThemeVariant.Light;
        string folder = Path.Combine(Root, "spark_monitor_avalonia", "artifacts", "screenshots");
        Directory.CreateDirectory(folder);

        var (model, _, _) = await Open(running: true);
        var window = new MainWindow { DataContext = model, Width = 1010, Height = 730 };
        window.Show();
        Save(window, Path.Combine(folder, $"server-{theme}.png"));

        model.YamlOpen = model.RunningConfigOpen = true;
        model.RequestsOpen = false;
        model.DrawerOpen = true;
        Save(window, Path.Combine(folder, $"server-logs-{theme}.png"));

        model.DrawerOpen = false;
        model.OpenRequestCommand.Execute(model.Requests[3]);
        Save(window, Path.Combine(folder, $"requests-{theme}.png"));

        var (stopped, _, later) = await Open(running: false);
        await stopped.SelectModelCommand.ExecuteAsync(stopped.Models[1]);
        await stopped.DownloadCommand.ExecuteAsync(null);
        later.Now += 3;
        await stopped.RefreshAsync();
        window.DataContext = stopped;
        Save(window, Path.Combine(folder, $"download-{theme}.png"));
        ((IShell)window).Close();
    }

    private static void Save(MainWindow window, string path)
    {
        Dispatcher.UIThread.RunJobs();
        using var frame = window.CaptureRenderedFrame();
        Assert.NotNull(frame);
        frame!.Save(path, new Avalonia.Media.Imaging.PngBitmapEncoderOptions());
        Assert.True(new FileInfo(path).Length > 10_000);
    }
}
