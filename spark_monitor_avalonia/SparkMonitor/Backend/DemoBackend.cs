using System.Text.Json;

namespace SparkMonitor.Backend;

/// A stand-in for the Python backend, for `--demo` and the tests: it answers the same commands
/// from a made-up server, so the window can be worked on with no GPU, weights or environment.
public sealed class DemoBackend : IBackend
{
    private sealed class Entry
    {
        public long Key;
        public string Id = "";
        public double Created, Start;
        public long Input, Cached, Target;
        public double PrefillRate, DecodeRate, Queue;
        public bool Cancelled, Failed;
    }

    private static readonly (string Id, string Model, string Repo, string Name, int Context, int Slots, int Port)[] Catalog =
    [
        ("qwen3.8-flash-next/gpu-96gb-dflash2-mtp.yaml", "Qwen3.8-Flash-Next FP4", "Qwen/Qwen3.8-Flash-Next-FP4", "DFlash2 + MTP", 262144, 16, 8000),
        ("qwen3.8-flash-next/gpu-96gb-dflash2-mtp-performance.yaml", "Qwen3.8-Flash-Next FP4", "Qwen/Qwen3.8-Flash-Next-FP4", "DFlash2 + MTP (performance)", 262144, 16, 8000),
        ("qwen3.8-flash-next/gpu-96gb-fast-mtp.yaml", "Qwen3.8-Flash-Next FP4", "Qwen/Qwen3.8-Flash-Next-FP4", "Fast MTP", 131072, 8, 8000),
        ("gemma4-12b-fp8/text.yaml", "Gemma 4 12B FP8", "google/gemma-4-12B-it-FP8-Dynamic", "Text", 131072, 8, 8001),
    ];

    private readonly Func<double> clock;
    private readonly Random random = new(7);
    private readonly List<Entry> entries = [];
    private readonly List<string> logs = [];
    private readonly HashSet<string> ready = ["Qwen/Qwen3.8-Flash-Next-FP4"];
    private string selected = Catalog[1].Id, state = "stopped", storage = @"D:\models";
    private string? active;
    private double changed, downloadStart = -1, nextArrival;
    private bool startAfterDownload;
    private long nextKey;

    public event Action<string>? Diagnostic { add { } remove { } }
    public event Action<int>? Exited;

    /// `running`: with a server up and requests behind it, as a busy Monitor looks; otherwise stopped.
    public DemoBackend(bool running = true, Func<double>? clock = null)
    {
        this.clock = clock ?? (() => Environment.TickCount64 / 1000.0);
        if (!running) return;
        Launch();
        state = "running";
        changed = Now - 600;
        (long, long, long, double, double, double)[] past =
        [
            (500, 0, 91, 131.6, 7.5, 3.82), (29590, 0, 2225, 2262.0, 104.3, 13.48), (31829, 29590, 384, 1709.3, 67.6, 1.39),
            (32231, 31829, 2236, 676.8, 109.6, 0.69), (34507, 32231, 2139, 1638.8, 74.1, 1.46), (37046, 0, 282, 1788.5, 24.8, 20.82),
        ];
        double at = Now - 400;
        foreach (var (input, cached, output, prefill, decode, ttft) in past)
        {
            entries.Add(new Entry { Key = ++nextKey, Id = NewId(), Created = Wall - (Now - at), Start = at, Input = input, Cached = cached,
                Target = output, PrefillRate = prefill, DecodeRate = decode, Queue = Math.Max(0.01, ttft - (input - cached) / prefill) });
            at += 55;
        }
        entries[2].Cancelled = true;
        entries[0].Failed = true;
        for (int i = 0; i < 3; i++) Arrive(Now - 30 + i * 4);
    }

    private double Now => clock();
    private static double Wall => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;
    private string NewId() => "chatcmpl-" + Convert.ToHexString(BitConverter.GetBytes(random.NextInt64())).ToLowerInvariant();
    private (string Id, string Model, string Repo, string Name, int Context, int Slots, int Port) Selected => Catalog.First(p => p.Id == selected);

    public void Start() { }

    public void Dispose() { }

    private void Launch()
    {
        active = selected;
        state = "starting";
        changed = Now;
        entries.Clear();
        logs.Clear();
        logs.AddRange([
            $"INFO  vLLM for RTX Spark 0.2.1 · profile {selected}",
            $"INFO  Loading {Selected.Repo}",
            "INFO  Loading safetensors checkpoint shards: 100% | 14/14",
            "INFO  Model loading took 71.4 GiB and 38.2 seconds",
            "INFO  Compiling decode graphs (PIECEWISE)",
        ]);
        nextArrival = Now + 4;
    }

    private void Arrive(double at)
    {
        long input = random.Next(400, 38000);
        entries.Add(new Entry { Key = ++nextKey, Id = NewId(), Created = Wall - (Now - at), Start = at, Input = input,
            Cached = random.Next(3) == 0 ? 0 : (long)(input * random.Next(60, 97) / 100.0), Target = random.Next(120, 2400),
            PrefillRate = random.Next(500, 2300), DecodeRate = random.Next(25, 110), Queue = random.NextDouble() * 0.2 });
        while (entries.Count > 100) entries.RemoveAt(0);
    }

    private void Advance()
    {
        double now = Now;
        if (state == "starting" && now - changed > 3)
        {
            state = "running";
            changed = now;
            logs.Add($"INFO  Application startup complete. Serving on http://127.0.0.1:{Catalog.First(p => p.Id == active).Port}");
        }
        if (state == "stopping" && now - changed > 1.5)
        {
            state = "stopped";
            active = null;
            logs.Add("INFO  Server stopped.");
        }
        if (state == "running" && now >= nextArrival)
        {
            Arrive(now);
            nextArrival = now + 2 + random.NextDouble() * 9;
        }
        if (downloadStart >= 0 && now - downloadStart > 8)
        {
            downloadStart = -1;
            ready.Add(Selected.Repo);
            if (startAfterDownload && state == "stopped") Launch();
        }
    }

    private Dictionary<string, object?> Row(Entry e, bool detail)
    {
        double elapsed = Now - e.Start;
        double prefill = (e.Input - e.Cached) / e.PrefillRate;
        double ttft = e.Queue + prefill;
        double decoding = Math.Max(0, elapsed - ttft);
        long output = elapsed < ttft ? 0 : Math.Min(e.Target, 1 + (long)(decoding * e.DecodeRate));
        bool done = output >= e.Target;
        double decode = done ? (e.Target - 1) / e.DecodeRate : decoding;
        double total = done ? ttft + decode : elapsed;
        string status = e.Failed ? "failed" : e.Cancelled && done ? "cancelled" : done ? "completed" : output > 0 ? "decode" : "pending";
        var row = new Dictionary<string, object?>
        {
            ["key"] = e.Key, ["id"] = e.Id, ["created"] = e.Created, ["status"] = status,
            ["input"] = e.Input, ["output"] = output > 0 ? output : null, ["cached"] = e.Cached,
            ["queue"] = e.Queue, ["prefill"] = output > 0 ? prefill : null, ["decode"] = output > 0 ? decode : null,
            ["ttft"] = output > 0 ? ttft : null, ["total"] = total,
            ["prefill_rate"] = output > 0 ? e.PrefillRate : null, ["decode_rate"] = output > 1 ? e.DecodeRate : null,
            ["gen_rate"] = output > 0 ? output / total : null,
            ["finish_reason"] = done && !e.Cancelled ? "stop" : null, ["single_sequence"] = true,
        };
        if (detail)
        {
            row["prompt"] = "<|im_start|>system\nReasoning effort is set to high. Think through the task, validate key assumptions and answer plainly.\n\n# Tools\n\nYou have access to the following functions:\n\n"
                + "{\"name\": \"read_file\", \"parameters\": {\"path\": \"string\"}}\n<|im_end|>\n<|im_start|>user\nSummarize what changed in the scheduler between these two revisions, and say which change is most likely to affect time to first token.\n<|im_end|>\n<|im_start|>assistant\n";
            string answer = "The scheduler now admits requests by remaining KV budget rather than by slot count, so a long prompt no longer blocks short ones behind it. "
                + "Prefix-cache hits are resolved before admission, which is the change most likely to move time to first token: a cached prefix skips its prefill entirely. "
                + "The draft model's depth is also chosen per step from the acceptance rate of the last window.";
            row["response"] = done ? answer : answer[..(int)Math.Min(answer.Length, output / 2)];
            row["sampling"] = new Dictionary<string, object?> { ["n"] = 1, ["temperature"] = 0.7, ["top_p"] = 0.95, ["max_tokens"] = 4096 };
            row["error"] = e.Failed ? "RuntimeError: CUDA out of memory" : null;
        }
        return row;
    }

    private object Status()
    {
        Advance();
        var profile = Selected;
        bool isReady = ready.Contains(profile.Repo);
        bool up = state == "running";
        var rows = entries.AsEnumerable().Reverse().Select(e => Row(e, false)).ToList();
        object metrics = !up ? new { } : new
        {
            status = "ready", version = "0.2.1", model = Catalog.First(p => p.Id == active).Repo, profile = "configs/" + active,
            kv_budget_bytes = 21474836480L, kv_usage = Math.Min(0.92, 0.06 + rows.Count(r => (string)r["status"]! is "decode" or "pending") * 0.027),
            running = rows.Count(r => (string)r["status"]! is "decode" or "pending"), waiting = 0,
            config = new object[][]
            {
                ["Model", Catalog.First(p => p.Id == active).Repo], ["Address", "127.0.0.1:" + Catalog.First(p => p.Id == active).Port],
                ["Context length", Catalog.First(p => p.Id == active).Context], ["Dtype", "torch.bfloat16"], ["Target KV", "fp8"],
                ["Prefix cache", true], ["Draft Model", "Qwen/Qwen3.8-Flash-Next-DFlash2"], ["Max draft tokens", 8],
                ["Decode graph", "CUDAGraphMode.PIECEWISE"], ["MoE backend", "b12x"],
            },
            requests = rows,
            events = entries.AsEnumerable().Reverse().Take(20).Select(e => new { created = e.Created, level = "INFO", message = $"{e.Id} · {Row(e, false)["status"]}", key = e.Key }),
        };
        double fraction = downloadStart < 0 ? 0 : Math.Min(1, (Now - downloadStart) / 8);
        return new
        {
            profiles = Catalog.Select(p => new { id = p.Id, model = p.Model, repo = p.Repo, name = p.Name, label = p.Name, yaml = "configs/" + p.Id,
                context = p.Context, slots = p.Slots, host = "127.0.0.1", port = p.Port, problem = (string?)null }),
            profile = selected, model_ready = isReady, model_dir = isReady ? Path.Combine(storage, profile.Repo.Split('/')[1]) : null,
            model_summary = isReady ? "Weights ready" : "Weights required", storage_dir = storage,
            model = new { ready = isReady, status = isReady ? "Weights ready" : "Weights required", root = storage, free_bytes = 412316860416L,
                download_bytes = isReady ? 0 : 13958643712L, ple_reserve_bytes = 0, ple_path = Path.Combine(storage, "ple") },
            server = new { state, api_url = $"http://127.0.0.1:{profile.Port}/v1", error = "", profile = active },
            metrics, logs,
            download = new { state = downloadStart >= 0 ? "downloading" : "idle",
                message = downloadStart >= 0 ? $"{profile.Repo} · model-00003-of-00006.safetensors · {fraction * 13:0.0} GiB / 13.0 GiB" : "",
                progress = downloadStart >= 0 ? fraction : (double?)null },
            hardware = "NVIDIA RTX Spark · driver 612.14 · 96 GiB dedicated · Page file 128 GiB allocated",
        };
    }

    public Task<JsonElement> SendAsync(string op, string? key = null, object? value = null)
    {
        try
        {
            return Task.FromResult(JsonSerializer.SerializeToElement(Handle(op, value)));
        }
        catch (BackendException e)
        {
            return Task.FromException<JsonElement>(e);
        }
    }

    private object Handle(string op, object? value)
    {
        Advance();
        switch (op)
        {
            case "status":
                return Status();
            case "detail":
                var entry = entries.FirstOrDefault(e => e.Key == Convert.ToInt64(value)) ?? throw new BackendException("Monitor requests/0: HTTP 404");
                return Row(entry, true);
            case "select":
                if (state != "stopped") throw new BackendException("Stop the server before changing the model or profile.");
                selected = Catalog.FirstOrDefault(p => p.Id == value as string).Id ?? throw new BackendException("Unknown profile.");
                break;
            case "storage":
                storage = value as string ?? throw new BackendException("Choose a directory.");
                break;
            case "import":
                ready.Add(Selected.Repo);
                break;
            case "download":
                downloadStart = Now;
                startAfterDownload = value is true;
                break;
            case "cancel":
                downloadStart = -1;
                break;
            case "start":
                if (!ready.Contains(Selected.Repo)) throw new BackendException("Download the model weights before starting the server.");
                Launch();
                break;
            case "stop":
                if (active == null) throw new BackendException("There is no server launched by this Monitor to stop.");
                state = "stopping";
                changed = Now;
                break;
            case "restart":
                Launch();
                break;
            case "quit":
                Exited?.Invoke(0);
                break;
            default:
                throw new BackendException("Unknown Monitor command.");
        }
        return new { };
    }
}
