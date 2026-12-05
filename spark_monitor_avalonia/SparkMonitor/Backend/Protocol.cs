using System.Text.Json;
using System.Text.Json.Serialization;

namespace SparkMonitor.Backend;

/// The replies of `spark_monitor.backend`, as its `status` and `detail` commands shape them.
public static class Protocol
{
    public static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    public static readonly JsonSerializerOptions Pretty = new(Json) { WriteIndented = true };
}

public sealed class Snapshot
{
    public List<Profile> Profiles { get; set; } = [];
    public string Profile { get; set; } = "";
    public bool ModelReady { get; set; }
    public string? ModelDir { get; set; }
    public string? ModelSummary { get; set; }
    public string? StorageDir { get; set; }
    public ModelFiles? Model { get; set; }
    public ServerInfo? Server { get; set; }
    public Metrics? Metrics { get; set; }
    public List<string>? Logs { get; set; }
    public Download? Download { get; set; }
    public string? Hardware { get; set; }
}

public sealed class Profile
{
    public string Id { get; set; } = "";
    public string? Model { get; set; }
    public string? Repo { get; set; }
    public string? Name { get; set; }
    public string? Label { get; set; }
    public string? Yaml { get; set; }
    /// As the YAML gives them: a number, or text.
    public JsonElement? Context { get; set; }
    public JsonElement? Slots { get; set; }
    public JsonElement? Port { get; set; }
    public string? Problem { get; set; }
}

public sealed class ModelFiles
{
    public string? Status { get; set; }
    public string? Root { get; set; }
    public long? FreeBytes { get; set; }
    public long? DownloadBytes { get; set; }
    public long? PleReserveBytes { get; set; }
    public string? PlePath { get; set; }
}

public sealed class ServerInfo
{
    public string? State { get; set; }
    public string? ApiUrl { get; set; }
    public string? Error { get; set; }
    public string? Profile { get; set; }
}

public sealed class Download
{
    public string? State { get; set; }
    public string? Message { get; set; }
    public double? Progress { get; set; }
}

public sealed class Metrics
{
    public string? Status { get; set; }
    public string? Version { get; set; }
    public string? Model { get; set; }
    public double? KvUsage { get; set; }
    public double? Running { get; set; }
    public double? Waiting { get; set; }
    /// Pairs of a name and a value of any type.
    public List<List<JsonElement>>? Config { get; set; }
    public List<RequestRow>? Requests { get; set; }
    public List<MonitorEvent>? Events { get; set; }
}

public sealed class MonitorEvent
{
    public double? Created { get; set; }
    public string? Level { get; set; }
    public string? Message { get; set; }
}

public sealed class RequestRow
{
    public long Key { get; set; }
    public string? Id { get; set; }
    public double? Created { get; set; }
    public string? Status { get; set; }
    public long? Input { get; set; }
    public long? Output { get; set; }
    public long? Cached { get; set; }
    public double? Queue { get; set; }
    public double? Prefill { get; set; }
    public double? Decode { get; set; }
    public double? Ttft { get; set; }
    public double? Total { get; set; }
    public double? PrefillRate { get; set; }
    public double? DecodeRate { get; set; }
    public double? GenRate { get; set; }
    public string? FinishReason { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public string? Error { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public string? Prompt { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public string? Response { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public Dictionary<string, double?>? Sampling { get; set; }
}
