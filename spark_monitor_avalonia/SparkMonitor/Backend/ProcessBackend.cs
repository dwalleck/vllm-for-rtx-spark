using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace SparkMonitor.Backend;

/// What the Monitor's commands are sent to: the Python backend, or its stand-in (`DemoBackend`).
/// Its events come on any thread.
public interface IBackend : IDisposable
{
    /// A line the backend wrote aside from its replies.
    event Action<string>? Diagnostic;
    /// The backend ended, with its exit code.
    event Action<int>? Exited;
    void Start();
    /// The command's result; `BackendException` where the backend refused it, `IOException` where
    /// it is gone.
    Task<JsonElement> SendAsync(string op, string? key = null, object? value = null);
}

/// A command the backend refused, in its words.
public sealed class BackendException(string message) : Exception(message);

/// `python -u -m spark_monitor.backend`: a command a line on its input, a reply a line on its
/// output, each a JSON object, matched by `id`. The same pipe the original Monitor's
/// `DesktopBridge.cs` speaks.
public sealed class ProcessBackend(string python, string root) : IBackend
{
    private readonly ConcurrentDictionary<int, TaskCompletionSource<JsonElement>> pending = new();
    private readonly object writing = new();
    private Process? process;
    private StreamWriter? input;
    private int nextId;
    private volatile bool disposed;

    public event Action<string>? Diagnostic;
    public event Action<int>? Exited;

    public void Start()
    {
        if (!File.Exists(Path.Combine(root, "spark_monitor", "backend.py")))
            throw new IOException($"No spark_monitor backend in {root}. Pass --root with the folder of the vLLM for RTX Spark checkout.");
        if (!File.Exists(python))
            throw new IOException($"No Python at {python}. Run the installer, or pass --python with the environment's python.exe.");
        var start = new ProcessStartInfo(python, "-u -m spark_monitor.backend")
        {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        var started = new Process { StartInfo = start, EnableRaisingEvents = true };
        started.OutputDataReceived += (_, e) => { if (e.Data != null) Parse(e.Data); };
        started.ErrorDataReceived += (_, e) => { if (e.Data != null && !disposed) Diagnostic?.Invoke(e.Data); };
        started.Exited += (_, _) =>
        {
            int code = -1;
            try { code = started.ExitCode; } catch (InvalidOperationException) { }
            Fail(new IOException($"Monitor backend exited ({code})."));
            if (!disposed) Exited?.Invoke(code);
        };
        started.Start();
        process = started;
        input = new StreamWriter(started.StandardInput.BaseStream, new UTF8Encoding(false)) { AutoFlush = true, NewLine = "\n" };
        started.BeginOutputReadLine();
        started.BeginErrorReadLine();
    }

    private void Parse(string line)
    {
        try
        {
            using var document = JsonDocument.Parse(line);
            var message = document.RootElement;
            if (message.ValueKind != JsonValueKind.Object || !message.TryGetProperty("id", out var id)
                || id.ValueKind != JsonValueKind.Number || !pending.TryRemove(id.GetInt32(), out var reply)) return;
            if (message.TryGetProperty("ok", out var ok) && ok.ValueKind == JsonValueKind.True)
                reply.TrySetResult(message.TryGetProperty("result", out var result) ? result.Clone() : default);
            else
                reply.TrySetException(new BackendException(message.TryGetProperty("error", out var error) ? error.ToString() : "The Monitor backend refused the command."));
        }
        catch (JsonException e)
        {
            if (!disposed) Diagnostic?.Invoke("Invalid Monitor reply: " + e.Message);
        }
    }

    public Task<JsonElement> SendAsync(string op, string? key = null, object? value = null)
    {
        var reply = new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        var writer = input;
        if (disposed || writer == null)
        {
            reply.SetException(new IOException("The Monitor backend is not running."));
            return reply.Task;
        }
        int id = Interlocked.Increment(ref nextId);
        var request = new Dictionary<string, object?> { ["id"] = id, ["op"] = op };
        if (key != null) request[key] = value;
        pending[id] = reply;
        try
        {
            lock (writing) writer.WriteLine(JsonSerializer.Serialize(request));
        }
        catch (Exception e) when (e is IOException or ObjectDisposedException)
        {
            pending.TryRemove(id, out _);
            reply.TrySetException(new IOException(e.Message, e));
        }
        return reply.Task;
    }

    private void Fail(Exception error)
    {
        foreach (int id in pending.Keys)
            if (pending.TryRemove(id, out var reply)) reply.TrySetException(error);
    }

    /// Closes the backend's input, at whose end it stops its server and exits.
    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        try { lock (writing) input?.Close(); } catch (IOException) { }
        Fail(new IOException("The Monitor backend was closed."));
        process?.Dispose();
    }
}
