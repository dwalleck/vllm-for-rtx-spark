using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Text.Json;
using System.Text.Json.Nodes;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using SparkMonitor.Backend;

namespace SparkMonitor.ViewModels;

public enum Section { Server, Requests }
public enum LogPart { Server, Events, Monitor }
public enum Look { Off, Loading, On, Failed }

/// What the window asks of its host: questions, pickers, the clipboard and closing.
public interface IShell
{
    Task<bool> ConfirmAsync(string action, string question);
    Task<string?> PickFolderAsync(string title, string? start);
    Task<string?> PickSaveFileAsync(string suggestedName);
    Task CopyAsync(string text);
    void Close();
}

/// The Monitor's state, read from the backend's `status` about once a second, and its commands.
/// It sends what the original Monitor's window sends, by the same rules of what may be done when
/// (`MonitorWindow.cs`, `SetButtons`).
public sealed partial class MainViewModel : ObservableObject, IDisposable
{
    private const string Hidden = "Request text is hidden. Turn on Show Request Text in the menu to view it.";

    private readonly Func<IBackend> connect;
    private readonly string root;
    private readonly List<string> diagnostics = [];
    private readonly Dictionary<long, RequestItem> items = [];
    private IBackend? backend;
    private Snapshot? snapshot;
    private RequestRow? detail;
    private JsonElement detailJson;
    private string actionError = "", lastYaml = "", catalog = "";
    private bool quitting, awaitingFresh, detailInFlight;
    private int mutations, epoch, statusInFlight;
    private DateTime nextPoll;
    private DispatcherTimer? timer;
    private Func<Task>? primary;

    public MainViewModel(Func<IBackend> connect, string root)
    {
        this.connect = connect;
        this.root = root;
    }

    public IShell? Shell { get; set; }
    /// Whether the window shows: hidden in the tray, it asks for the status less often.
    public bool WindowVisible { get; set; } = true;

    // The window's parts.
    [ObservableProperty, NotifyPropertyChangedFor(nameof(IsServer), nameof(IsRequests))]
    public partial Section Section { get; set; }
    public bool IsServer => Section == Section.Server;
    public bool IsRequests => Section == Section.Requests;
    [ObservableProperty] public partial bool DrawerOpen { get; set; }
    [ObservableProperty] public partial double DrawerHeight { get; set; } = 240;
    [ObservableProperty, NotifyPropertyChangedFor(nameof(IsServerLog), nameof(IsEventLog), nameof(IsMonitorLog), nameof(LogText))]
    public partial LogPart LogPart { get; set; }
    public bool IsServerLog => LogPart == LogPart.Server;
    public bool IsEventLog => LogPart == LogPart.Events;
    public bool IsMonitorLog => LogPart == LogPart.Monitor;
    [ObservableProperty, NotifyPropertyChangedFor(nameof(LogText))] public partial string ServerLog { get; set; } = "";
    [ObservableProperty, NotifyPropertyChangedFor(nameof(LogText))] public partial string EventLog { get; set; } = "";
    [ObservableProperty, NotifyPropertyChangedFor(nameof(LogText))] public partial string MonitorLog { get; set; } = "";
    public string LogText => LogPart switch { LogPart.Server => ServerLog, LogPart.Events => EventLog, _ => MonitorLog };

    // The server, in the toolbar's button and the control bar.
    [ObservableProperty] public partial bool Connected { get; set; }
    [ObservableProperty, NotifyPropertyChangedFor(nameof(LightOn), nameof(LightLoading), nameof(LightFailed))]
    public partial Look Look { get; set; }
    public bool LightOn => Look == Look.On;
    public bool LightLoading => Look == Look.Loading;
    public bool LightFailed => Look == Look.Failed;
    [ObservableProperty] public partial string ServerTitle { get; set; } = "Server";
    [ObservableProperty] public partial string BarTitle { get; set; } = "vLLM Monitor";
    [ObservableProperty] public partial string BarDetail { get; set; } = "Opening Monitor…";
    [ObservableProperty] public partial string Endpoint { get; set; } = "";
    [ObservableProperty] public partial bool CanCopy { get; set; }
    [ObservableProperty] public partial string PrimaryText { get; set; } = "Start";
    [ObservableProperty] public partial bool PrimaryEnabled { get; set; }
    [ObservableProperty] public partial bool ShowPrimary { get; set; } = true;
    [ObservableProperty] public partial bool ShowStop { get; set; }
    [ObservableProperty] public partial bool StopEnabled { get; set; }
    [ObservableProperty] public partial bool ShowRestart { get; set; }
    [ObservableProperty] public partial bool RestartEnabled { get; set; }

    // What needs saying: a problem, a download, a start.
    [ObservableProperty] public partial bool ShowNotices { get; set; }
    [ObservableProperty] public partial bool ShowNotice { get; set; }
    [ObservableProperty] public partial string NoticeTitle { get; set; } = "";
    [ObservableProperty] public partial string NoticeMessage { get; set; } = "";
    [ObservableProperty] public partial bool NoticeDismissable { get; set; }
    [ObservableProperty] public partial bool IsDownloading { get; set; }
    [ObservableProperty] public partial string DownloadTitle { get; set; } = "";
    [ObservableProperty] public partial string DownloadMessage { get; set; } = "";
    [ObservableProperty] public partial double DownloadPercent { get; set; }
    [ObservableProperty] public partial bool DownloadIndeterminate { get; set; }
    [ObservableProperty] public partial bool IsStarting { get; set; }
    [ObservableProperty] public partial string StartingTitle { get; set; } = "";
    [ObservableProperty] public partial string StartingMessage { get; set; } = "";

    // Models, profiles and their files.
    public ObservableCollection<ModelItem> Models { get; } = [];
    public ObservableCollection<ProfileItem> Profiles { get; } = [];
    [ObservableProperty] public partial bool Loaded { get; set; }
    [ObservableProperty] public partial bool CanSelect { get; set; }
    [ObservableProperty] public partial bool CanChangeFiles { get; set; }
    /// Why no other model or profile can be picked, while none can.
    [ObservableProperty, NotifyPropertyChangedFor(nameof(HasSelectHint))] public partial string SelectHint { get; set; } = "";
    public bool HasSelectHint => SelectHint.Length > 0;
    [ObservableProperty] public partial string WeightsText { get; set; } = "";
    [ObservableProperty] public partial string WeightsDetail { get; set; } = "";
    [ObservableProperty] public partial string DownloadText { get; set; } = "Download";
    [ObservableProperty] public partial bool DownloadEnabled { get; set; }
    [ObservableProperty] public partial string StorageText { get; set; } = "";
    [ObservableProperty] public partial string StorageDetail { get; set; } = "";
    [ObservableProperty] public partial string HardwareText { get; set; } = "";
    [ObservableProperty] public partial string YamlPath { get; set; } = "";
    [ObservableProperty] public partial string YamlText { get; set; } = "";
    [ObservableProperty] public partial bool YamlOpen { get; set; }
    [ObservableProperty] public partial bool RunningConfigOpen { get; set; }
    [ObservableProperty] public partial bool HasRunningConfig { get; set; }
    public ObservableCollection<ConfigRow> RunningConfig { get; } = [];

    // What the model that runs has done.
    [ObservableProperty] public partial bool ShowActivity { get; set; }
    public FigureItem Answering { get; } = new("Answering", "Average decode speed of the recent requests, those answering now included");
    public FigureItem Reading { get; } = new("Reading prompts", "Average prefill speed of the recent requests, those answering now included");
    public FigureItem FirstToken { get; } = new("To first token", "Median of the recent requests, those answering now included");
    public FigureItem KvCache { get; } = new("KV cache used", "How much of the KV cache budget is in use now");
    public FigureItem InFlight { get; } = new("Running", "Requests running now, and those waiting for a slot");
    public IReadOnlyList<FigureItem> ActivityFigures => [Answering, Reading, FirstToken, KvCache, InFlight];
    [ObservableProperty] public partial string RequestTotals { get; set; } = "";
    [ObservableProperty] public partial bool RequestsOpen { get; set; } = true;
    [ObservableProperty] public partial bool NoRequests { get; set; } = true;
    /// The server's recent requests, the latest first.
    public ObservableCollection<RequestItem> Requests { get; } = [];

    // The Requests part: those that match, and the one picked.
    public ObservableCollection<RequestItem> Visible { get; } = [];
    [ObservableProperty] public partial string Search { get; set; } = "";
    [ObservableProperty] public partial int StatusFilter { get; set; }
    public string[] StatusFilters { get; } = ["All statuses", "Active", "Completed", "Cancelled", "Failed"];
    [ObservableProperty] public partial string ResultCount { get; set; } = "";
    [ObservableProperty] public partial string EmptyText { get; set; } = "No requests yet.";
    [ObservableProperty] public partial bool NoneVisible { get; set; } = true;
    [ObservableProperty, NotifyPropertyChangedFor(nameof(HasSelection))] public partial RequestItem? Selected { get; set; }
    public bool HasSelection => Selected != null;
    [ObservableProperty] public partial bool ShowContent { get; set; } = true;
    [ObservableProperty, NotifyPropertyChangedFor(nameof(IsContent), nameof(IsJson))] public partial bool JsonTab { get; set; }
    public bool IsContent => !JsonTab;
    public bool IsJson => JsonTab;
    [ObservableProperty] public partial string DetailMeta { get; set; } = "";
    [ObservableProperty] public partial string DetailError { get; set; } = "";
    [ObservableProperty] public partial bool HasDetailError { get; set; }
    [ObservableProperty] public partial string PromptText { get; set; } = "";
    [ObservableProperty] public partial string ResponseText { get; set; } = "";
    [ObservableProperty] public partial string JsonText { get; set; } = "";
    public IReadOnlyList<FigureItem> TimingFigures { get; } =
        [new("In queue"), new("Reading prompt"), new("To first token"), new("Answering"), new("Total")];
    public IReadOnlyList<FigureItem> TokenFigures { get; } =
        [new("Prompt tokens"), new("From cache"), new("Answer tokens"), new("Reading speed"), new("Answering speed")];

    private static void Post(Action action) => Dispatcher.UIThread.Post(action);

    /// Starts the backend and, with `poll`, the timer that asks for its status.
    public void Start(bool poll = true)
    {
        Connect();
        if (!poll) return;
        timer = new DispatcherTimer(TimeSpan.FromMilliseconds(300), DispatcherPriority.Background, (_, _) => Tick());
        timer.Start();
    }

    public void Tick()
    {
        if (quitting || !Connected || statusInFlight > 0 || DateTime.UtcNow < nextPoll) return;
        nextPoll = DateTime.UtcNow.AddSeconds(WindowVisible ? 1 : 5);
        _ = RefreshAsync();
    }

    /// Asks for the status now, as the window does when it shows again.
    public void PollNow() => nextPoll = DateTime.MinValue;

    private void Connect()
    {
        backend?.Dispose();
        actionError = "";
        mutations = statusInFlight = 0;
        awaitingFresh = false;
        epoch++;
        var started = connect();
        backend = started;
        started.Diagnostic += text => Post(() =>
        {
            if (backend != started) return;
            AddDiagnostic(text);
            RenderLogs();
        });
        started.Exited += code => Post(() =>
        {
            if (backend != started) return;
            if (quitting) Shell?.Close();
            else LoseBridge($"Monitor backend exited ({code}). See Logs for details.");
        });
        try
        {
            started.Start();
            Connected = true;
            Render();
            _ = RefreshAsync();
        }
        catch (Exception e) when (e is IOException or Win32Exception or InvalidOperationException)
        {
            LoseBridge(e.Message);
        }
    }

    private void LoseBridge(string message)
    {
        Connected = false;
        mutations = 0;
        awaitingFresh = false;
        ShowError(message);
    }

    private void AddDiagnostic(string message)
    {
        diagnostics.Add(message);
        if (diagnostics.Count > 80) diagnostics.RemoveAt(0);
    }

    private void ShowError(string message)
    {
        actionError = message;
        AddDiagnostic(message);
        RenderLogs();
        Render();
    }

    public async Task RefreshAsync()
    {
        var asked = backend;
        if (asked == null || !Connected) return;
        int at = epoch;
        statusInFlight++;
        try
        {
            var result = await asked.SendAsync("status");
            if (backend != asked || at != epoch) return;
            awaitingFresh = false;
            if (result.Deserialize<Snapshot>(Protocol.Json) is { } data)
            {
                snapshot = data;
                Loaded = true;
                Apply();
            }
        }
        catch (Exception e) when (e is BackendException or JsonException)
        {
            if (backend != asked || at != epoch) return;
            awaitingFresh = false;
            ShowError(e.Message);
        }
        catch (IOException e)
        {
            if (backend == asked && Connected && !quitting) LoseBridge(e.Message);
        }
        finally
        {
            if (backend == asked) statusInFlight = Math.Max(0, statusInFlight - 1);
        }
    }

    /// Sends a command that changes something, then asks for the status it left.
    private async Task RunAsync(string op, string? key = null, object? value = null)
    {
        var asked = backend;
        if (asked == null || !Connected) return;
        actionError = "";
        mutations++;
        Render();
        try
        {
            await asked.SendAsync(op, key, value);
        }
        catch (BackendException e)
        {
            if (backend == asked) ShowError(e.Message);
        }
        catch (IOException e)
        {
            if (backend == asked && Connected && !quitting) LoseBridge(e.Message);
        }
        if (backend != asked || !Connected) return;
        mutations = Math.Max(0, mutations - 1);
        epoch++;
        awaitingFresh = true;
        nextPoll = DateTime.UtcNow.AddSeconds(1);
        Render();
        await RefreshAsync();
    }

    private void Apply()
    {
        UpdateCatalog();
        UpdateRequests();
        UpdateConfig();
        RenderLogs();
        Render();
        if (WindowVisible && Selected != null) _ = ReadDetailAsync();
    }

    private Profile? Picked => snapshot?.Profiles.FirstOrDefault(p => p.Id == snapshot.Profile);
    private Profile? Serving => snapshot?.Server?.Profile is { Length: > 0 } id ? snapshot.Profiles.FirstOrDefault(p => p.Id == id) : null;

    private void UpdateCatalog()
    {
        var data = snapshot!;
        string key = string.Join("\n", data.Profiles.Select(p => p.Id + "\t" + p.Problem));
        var picked = Picked;
        if (key != catalog)
        {
            catalog = key;
            Models.Clear();
            foreach (var group in data.Profiles.GroupBy(p => p.Model ?? ""))
                Models.Add(new ModelItem(group.Key, group.First().Repo ?? ""));
        }
        foreach (var model in Models) model.Selected = model.Name == (picked?.Model ?? "");
        var wanted = data.Profiles.Where(p => (p.Model ?? "") == (picked?.Model ?? "")).ToList();
        if (!wanted.Select(p => p.Id).SequenceEqual(Profiles.Select(p => p.Id)) || Profiles.Zip(wanted).Any(pair => pair.First.Broken != pair.Second.Problem is { Length: > 0 }))
        {
            Profiles.Clear();
            foreach (var profile in wanted) Profiles.Add(new ProfileItem(profile));
        }
        foreach (var profile in Profiles) profile.Selected = profile.Id == data.Profile;
    }

    private void UpdateRequests()
    {
        var rows = snapshot?.Metrics?.Requests ?? [];
        var wanted = new List<RequestItem>(rows.Count);
        foreach (var row in rows)
        {
            if (!items.TryGetValue(row.Key, out var item)) items[row.Key] = item = new RequestItem(row.Key);
            item.Update(row);
            wanted.Add(item);
        }
        var kept = wanted.Select(item => item.Key).ToHashSet();
        foreach (long gone in items.Keys.Where(key => !kept.Contains(key)).ToList()) items.Remove(gone);
        Requests.Sync(wanted);
        NoRequests = wanted.Count == 0;

        // Those answering now too, whose figures move as they go: the page shows the server at work.
        var done = rows.Where(row => row.Status is "completed" or "decode").ToList();
        var decode = done.Where(row => row.DecodeRate != null).Select(row => row.DecodeRate!.Value).ToList();
        var prefill = done.Where(row => row.PrefillRate != null).Select(row => row.PrefillRate!.Value).ToList();
        var first = done.Where(row => row.Ttft != null).Select(row => row.Ttft!.Value).Order().ToList();
        Answering.Set(decode.Count > 0 ? Fmt.Whole(decode.Average()) : null, "tok/s");
        Reading.Set(prefill.Count > 0 ? Fmt.Whole(prefill.Average()) : null, "tok/s");
        if (first.Count > 0)
        {
            var (value, unit) = Fmt.Latency(first.Count % 2 == 1 ? first[first.Count / 2] : (first[first.Count / 2 - 1] + first[first.Count / 2]) / 2);
            FirstToken.Set(value, unit);
        }
        else FirstToken.Set(null);
        var metrics = snapshot?.Metrics;
        KvCache.Set(metrics?.KvUsage is { } usage ? (usage * 100).ToString("0.#") : null, "%");
        InFlight.Set(metrics?.Running is { } running ? Fmt.Whole(running) : null,
                     metrics?.Waiting is > 0 ? $"+{Fmt.Whole(metrics.Waiting.Value)} waiting" : "");

        int active = rows.Count(row => row.Status is "pending" or "decode");
        RequestTotals = rows.Count == 0 ? "" : string.Join(" · ", new[]
        {
            Fmt.Whole(rows.Count),
            Fmt.Count(rows.Sum(row => row.Output ?? 0)) + " tokens out",
            Fmt.Count(rows.Sum(row => row.Input ?? 0)) + " in",
            rows.Sum(row => row.Cached ?? 0) is > 0 and var cached ? Fmt.Count(cached) + " cached" : null,
            active > 0 ? active + " running" : null,
        }.Where(part => part != null));
        FilterRequests();
    }

    private void FilterRequests()
    {
        string query = Search.Trim();
        string filter = StatusFilter <= 0 ? "" : StatusFilters[StatusFilter].ToLowerInvariant();
        var wanted = Requests.Where(item => item.Id.Contains(query, StringComparison.OrdinalIgnoreCase)
            && (filter.Length == 0 || item.Status == filter || (filter == "active" && item.Active))).ToList();
        Visible.Sync(wanted);
        ResultCount = wanted.Count == 1 ? "1 request" : Fmt.Whole(wanted.Count) + " requests";
        EmptyText = query.Length > 0 || StatusFilter > 0 ? "No matching requests." : "No requests yet.";
        NoneVisible = wanted.Count == 0;
    }

    partial void OnSearchChanged(string value) => FilterRequests();
    partial void OnStatusFilterChanged(int value) => FilterRequests();

    private void UpdateConfig()
    {
        var picked = Picked;
        string path = picked?.Yaml is { Length: > 0 } yaml ? yaml : snapshot?.Profile ?? "";
        if (path.Length > 0 && !Path.IsPathRooted(path))
        {
            string relative = path.Replace('/', Path.DirectorySeparatorChar);
            path = Path.Combine(root, relative);
            if (!File.Exists(path)) path = Path.Combine(root, "configs", (snapshot?.Profile ?? "").Replace('/', Path.DirectorySeparatorChar));
        }
        if (lastYaml != path)
        {
            lastYaml = path;
            string text = "";
            try { if (File.Exists(path)) text = File.ReadAllText(path).TrimEnd(); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { text = e.Message; }
            YamlPath = path;
            YamlText = text.Replace("\r\n", "\n");
        }
        var rows = (snapshot?.Metrics?.Config ?? []).Where(row => row.Count == 2)
            .Select(row => new ConfigRow(row[0].ToString(), row[1].ToString())).ToList();
        if (!rows.SequenceEqual(RunningConfig))
        {
            RunningConfig.Clear();
            foreach (var row in rows) RunningConfig.Add(row);
        }
        HasRunningConfig = rows.Count > 0;
    }

    private void RenderLogs()
    {
        ServerLog = string.Join("\n", snapshot?.Logs ?? []);
        EventLog = string.Join("\n", (snapshot?.Metrics?.Events ?? []).AsEnumerable().Reverse()
            .Select(e => $"{Fmt.Clock(e.Created)}   {e.Level,-5}   {e.Message}"));
        MonitorLog = string.Join("\n", diagnostics);
    }

    /// Works out what the window says and which of its buttons can be used.
    private void Render()
    {
        var data = snapshot;
        string server = data?.Server?.State ?? "";
        bool fetching = data?.Download?.State == "downloading";
        bool ready = data?.ModelReady == true;
        bool usable = !quitting && Connected && data != null && !awaitingFresh && mutations == 0;
        bool stopped = server is "stopped" or "failed";
        bool managed = server is "starting" or "running" or "stopping";
        var picked = Picked;
        var serving = Serving;
        var shown = serving ?? picked;

        Look = !Connected ? Look.Off
            : data == null || fetching || server is "starting" or "stopping" ? Look.Loading
            : server is "running" or "external" ? Look.On
            : server == "failed" ? Look.Failed : Look.Off;
        string phrase = quitting ? "Closing Monitor…" : !Connected ? "Monitor disconnected" : data == null ? "Opening Monitor…" : server switch
        {
            "running" => "Running",
            "external" => "External server (read-only)",
            "occupied" => "Port in use",
            "starting" => "Loading model…",
            "stopping" => "Stopping…",
            "failed" => "Failed",
            _ => fetching ? "Downloading weights…" : ready ? "Ready to start" : "Weights required",
        };
        string shownName = shown == null ? "" : shown.Label is { Length: > 0 } label ? label : shown.Name ?? "";
        BarTitle = shown?.Model is { Length: > 0 } model ? model : "vLLM Monitor";
        Endpoint = data?.Server?.ApiUrl ?? "";
        // The port, not the address, which the button beside it copies: the bar stays short.
        if (server is "running" or "external" && Uri.TryCreate(Endpoint, UriKind.Absolute, out var address)) phrase += " · Port " + address.Port;
        BarDetail = shownName.Length > 0 ? shownName + " · " + phrase : phrase;
        CanCopy = Connected && server is "external" or "running" && Endpoint.Length > 0;
        ServerTitle = managed ? serving?.Model ?? "Server"
            : server == "external" ? data?.Metrics?.Model ?? picked?.Model ?? "Server"
            : fetching ? "Downloading…" : !Connected ? "Disconnected" : data == null ? "Opening…" : server == "failed" ? "Failed" : "Not running";

        ShowStop = Connected && server is "starting" or "running";
        StopEnabled = usable && ShowStop;
        ShowRestart = Connected && server == "running";
        RestartEnabled = usable && ready;
        ShowPrimary = !Connected || server is not ("starting" or "stopping");
        if (!Connected)
            (PrimaryText, PrimaryEnabled, primary) = ("Reconnect", !quitting, () => { Connect(); return Task.CompletedTask; });
        else if (server == "running" || (server == "external" && data?.Metrics?.Status != null))
            (PrimaryText, PrimaryEnabled, primary) = ("View Requests", true, () => { Section = Section.Requests; return Task.CompletedTask; });
        else if (fetching)
            (PrimaryText, PrimaryEnabled, primary) = ("Cancel Download", usable, () => RunAsync("cancel"));
        else if (ready)
            (PrimaryText, PrimaryEnabled, primary) = (server == "failed" ? "Try Again" : "Start", usable && stopped, () => RunAsync("start"));
        else
            (PrimaryText, PrimaryEnabled, primary) = ("Download and Start", usable && stopped, () => RunAsync("download", "start", true));

        CanSelect = usable && !fetching && !managed && server != "external";
        CanChangeFiles = usable && !fetching && !managed;
        SelectHint = managed ? "Stop the server to pick another model or profile."
            : Connected && server == "external" ? "A server started outside Monitor is using this profile’s port. Stop it to pick another model or profile." : "";
        DownloadEnabled = usable && (fetching || !ready);
        DownloadText = fetching ? "Cancel" : "Download";
        string phase = server switch { "running" => "Running", "starting" => "Loading…", "stopping" => "Stopping…", _ => "" };
        foreach (var item in Models) item.Phase = serving != null && item.Name == serving.Model ? phase : "";
        foreach (var item in Profiles) item.Phase = serving != null && item.Id == serving.Id ? phase : "";

        var files = data?.Model;
        long remaining = files?.DownloadBytes ?? 0, reserve = files?.PleReserveBytes ?? 0;
        string cache = reserve > 0 ? $"First-start PLE cache: {reserve / 1e9:g} GB in {files?.PlePath}" : "";
        WeightsText = remaining > 0 ? $"{remaining / 1073741824d:N2} GiB to download"
            : data?.ModelSummary is { Length: > 0 } summary ? summary : ready ? "Weights ready" : "Weights required";
        WeightsDetail = data?.ModelDir is { Length: > 0 } directory ? directory : !ready ? cache : "";
        StorageText = data?.StorageDir ?? "";
        StorageDetail = files?.FreeBytes is { } free ? Fmt.GiB(free) + " free" : "";
        HardwareText = string.Join("\n", new[]
        {
            data?.Hardware, cache.Length > 0 ? cache : null,
            data?.Metrics?.Version is { Length: > 0 } version ? "vLLM for RTX Spark v" + version : null,
        }.Where(line => !string.IsNullOrEmpty(line)));

        // One notice: what a command just answered, else a download that failed, else the server's own.
        string alert = data?.Server?.Error ?? "", title = server switch
        {
            "failed" => $"{(shown?.Model is { Length: > 0 } name ? name : "The server")} ran into a problem",
            "occupied" => "This profile's port is in use",
            "external" => "This server is read-only",
            _ => "This profile can’t start",
        };
        if (data?.Download?.State == "failed") (alert, title) = (data.Download.Message ?? "", "The weights couldn’t download");
        if (actionError.Length > 0) (alert, title) = (actionError, Connected ? "Monitor couldn’t do that" : "Monitor disconnected");
        ShowNotice = alert.Length > 0;
        NoticeTitle = title;
        NoticeMessage = alert;
        NoticeDismissable = actionError.Length > 0 && Connected;

        IsDownloading = fetching;
        DownloadTitle = "Downloading " + (picked?.Model ?? "weights");
        DownloadMessage = fetching ? data?.Download?.Message ?? "" : "";
        DownloadIndeterminate = data?.Download?.Progress == null;
        DownloadPercent = Math.Clamp((data?.Download?.Progress ?? 0) * 100, 0, 100);

        IsStarting = Connected && server == "starting";
        StartingTitle = "Loading " + (serving?.Model ?? "the model");
        StartingMessage = data?.Logs?.LastOrDefault(line => !string.IsNullOrWhiteSpace(line)) ?? "";
        ShowNotices = ShowNotice || IsDownloading || IsStarting;
        ShowActivity = Connected && server is "running" or "external" && data?.Metrics?.Status != null;
    }

    // The picked request.
    partial void OnSelectedChanged(RequestItem? value)
    {
        detail = null;
        detailJson = default;
        RenderDetail();
        if (value != null) _ = ReadDetailAsync();
    }

    partial void OnShowContentChanged(bool value) => RenderDetail();

    private async Task ReadDetailAsync()
    {
        var item = Selected;
        var asked = backend;
        if (item == null || asked == null || !Connected || detailInFlight) return;
        detailInFlight = true;
        try
        {
            var result = await asked.SendAsync("detail", "key", item.Key);
            if (Selected?.Key == item.Key && backend == asked && result.Deserialize<RequestRow>(Protocol.Json) is { } row)
            {
                detail = row;
                detailJson = result;
                RenderDetail();
            }
        }
        catch (Exception e) when (e is BackendException or JsonException or IOException)
        {
            // The server no longer keeps it; the row's own figures stay.
        }
        finally
        {
            detailInFlight = false;
        }
        if (Selected != null && Selected.Key != item.Key) _ = ReadDetailAsync();
    }

    private static void Duration(FigureItem figure, double? seconds)
    {
        if (seconds is not { } value) figure.Set(null);
        else if (value < 1) figure.Set(Math.Round(value * 1000).ToString("0"), "ms");
        else figure.Set(value.ToString(value < 100 ? "0.00" : "N0"), "s");
    }

    private void RenderDetail()
    {
        var row = detail ?? Selected?.Row;
        Duration(TimingFigures[0], row?.Queue);
        Duration(TimingFigures[1], row?.Prefill);
        Duration(TimingFigures[2], row?.Ttft);
        Duration(TimingFigures[3], row?.Decode);
        Duration(TimingFigures[4], row?.Total);
        TokenFigures[0].Set(row?.Input is { } input ? Fmt.Whole(input) : null);
        TokenFigures[1].Set(row?.Cached is { } cached ? Fmt.Whole(cached) : null);
        TokenFigures[2].Set(row?.Output is { } output ? Fmt.Whole(output) : null);
        TokenFigures[3].Set(row?.PrefillRate is { } reading ? Fmt.Rate(reading) : null, "tok/s");
        TokenFigures[4].Set(row?.DecodeRate is { } answering ? Fmt.Rate(answering) : null, "tok/s");
        if (row == null)
        {
            DetailMeta = DetailError = PromptText = ResponseText = JsonText = "";
            HasDetailError = false;
            return;
        }
        DetailMeta = string.Join(" · ", new[]
        {
            Fmt.Capitalized(row.Status ?? ""),
            row.Created != null ? "received " + Fmt.Clock(row.Created) : null,
            row.FinishReason is { Length: > 0 } reason ? "finish reason " + reason : null,
        }.Concat((detail?.Sampling ?? []).Where(pair => pair.Value != null).Select(pair => $"{pair.Key} {pair.Value:0.###}"))
         .Where(part => !string.IsNullOrEmpty(part)));
        DetailError = detail?.Error ?? "";
        HasDetailError = DetailError.Length > 0;
        if (detail == null)
        {
            PromptText = ResponseText = JsonText = "";
            return;
        }
        PromptText = ShowContent ? detail.Prompt ?? "" : Hidden;
        ResponseText = ShowContent ? detail.Response ?? "" : Hidden;
        JsonText = Shown(detailJson)?.ToJsonString(Protocol.Pretty) ?? "";
    }

    /// The picked request as the server gave it, without its text while that is hidden.
    private JsonNode? Shown(JsonElement json)
    {
        if (json.ValueKind != JsonValueKind.Object) return null;
        var node = JsonObject.Create(json);
        if (!ShowContent)
        {
            node?.Remove("prompt");
            node?.Remove("response");
        }
        return node;
    }

    // Commands.
    [RelayCommand] private Task Primary() => primary?.Invoke() ?? Task.CompletedTask;

    [RelayCommand]
    private async Task Stop()
    {
        if (Shell == null || await Shell.ConfirmAsync("Stop Server", "Finish active requests and stop this server?")) await RunAsync("stop");
    }

    [RelayCommand]
    private async Task Restart()
    {
        if (Shell == null || await Shell.ConfirmAsync("Restart Server", "Restart the running server with the selected profile?")) await RunAsync("restart");
    }

    [RelayCommand] private Task Download() => RunAsync(snapshot?.Download?.State == "downloading" ? "cancel" : "download");

    [RelayCommand]
    private async Task ChangeStorage()
    {
        if (Shell != null && await Shell.PickFolderAsync("Choose the drive or folder for downloaded models", snapshot?.StorageDir) is { } path)
            await RunAsync("storage", "path", path);
    }

    [RelayCommand]
    private async Task ImportFolder()
    {
        if (Shell != null && await Shell.PickFolderAsync("Choose the folder containing the model weights", snapshot?.StorageDir) is { } path)
            await RunAsync("import", "path", path);
    }

    [RelayCommand]
    private Task SelectModel(ModelItem model)
    {
        // Its first profile, as the original Monitor's Model picker chooses.
        var first = snapshot?.Profiles.FirstOrDefault(p => (p.Model ?? "") == model.Name);
        return first == null || model.Selected || !CanSelect ? Task.CompletedTask : RunAsync("select", "profile", first.Id);
    }

    [RelayCommand]
    private Task SelectProfile(ProfileItem profile) =>
        profile.Selected || !CanSelect ? Task.CompletedTask : RunAsync("select", "profile", profile.Id);

    [RelayCommand] private Task CopyEndpoint() => Shell?.CopyAsync(Endpoint) ?? Task.CompletedTask;
    [RelayCommand] private Task CopyRequestId() => Selected != null && Shell != null ? Shell.CopyAsync(Selected.Id) : Task.CompletedTask;
    [RelayCommand] private void ShowServer() => Section = Section.Server;
    [RelayCommand] private void ShowRequests() => Section = Section.Requests;
    [RelayCommand] private void ToggleDrawer() => DrawerOpen = !DrawerOpen;
    [RelayCommand] private void ShowContentTab() => JsonTab = false;
    [RelayCommand] private void ShowJsonTab() => JsonTab = true;
    [RelayCommand] private void CloseDetail() => Selected = null;

    [RelayCommand]
    private void ShowLog(string part)
    {
        LogPart = Enum.Parse<LogPart>(part);
        DrawerOpen = true;
    }

    [RelayCommand]
    private void DismissNotice()
    {
        actionError = "";
        Render();
    }

    /// Opens a request of the Server's list in the Requests part.
    [RelayCommand]
    private void OpenRequest(RequestItem item)
    {
        Search = "";
        StatusFilter = 0;
        Section = Section.Requests;
        Selected = item;
    }

    [RelayCommand]
    private async Task Export()
    {
        if (Shell == null || await Shell.PickSaveFileAsync("vllm-requests.json") is not { } path) return;
        try
        {
            var export = new JsonObject
            {
                ["requests"] = JsonSerializer.SerializeToNode(Visible.Select(item => item.Row), Protocol.Json),
                ["selected"] = Shown(detailJson),
            };
            await File.WriteAllTextAsync(path, export.ToJsonString(Protocol.Pretty));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            ShowError(e.Message);
        }
    }

    /// Stops the server and any download, once that is agreed to, and closes the Monitor.
    [RelayCommand]
    public async Task Exit()
    {
        if (quitting) return;
        string server = snapshot?.Server?.State ?? "";
        bool busy = Connected && (server is "running" or "starting" or "stopping" || snapshot?.Download?.State == "downloading");
        if (busy && Shell != null && !await Shell.ConfirmAsync("Exit Monitor", "Stop the server and any downloads, then exit Monitor?")) return;
        var asked = backend;
        if (!Connected || asked == null)
        {
            Shell?.Close();
            return;
        }
        quitting = true;
        Render();
        try
        {
            await asked.SendAsync("quit");
        }
        catch (BackendException e)
        {
            quitting = false;
            ShowError(e.Message);
            return;
        }
        catch (IOException)
        {
            // Gone already.
        }
        Shell?.Close();
    }

    public void Dispose()
    {
        timer?.Stop();
        backend?.Dispose();
        backend = null;
    }
}
