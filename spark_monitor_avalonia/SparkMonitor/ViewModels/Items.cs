using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.Json;
using CommunityToolkit.Mvvm.ComponentModel;
using SparkMonitor.Backend;

namespace SparkMonitor.ViewModels;

public static class Fmt
{
    public static string Whole(double value) => value.ToString("N0");
    public static string Whole(long value) => value.ToString("N0");
    public static string Rate(double value) => value.ToString("N1");
    public static string GiB(double bytes) => (bytes / 1073741824d).ToString("N1") + " GiB";

    /// A count in a few figures: 950, 12K, 3.4M.
    public static string Count(long value)
    {
        if (value < 1000) return value.ToString();
        double scaled = value < 1_000_000 ? value / 1e3 : value / 1e6;
        return scaled.ToString(scaled >= 100 ? "0" : "0.#") + (value < 1_000_000 ? "K" : "M");
    }

    /// A time to first token, and its unit: 136 ms, or 1.4 s.
    public static (string Value, string Unit) Latency(double seconds)
    {
        double milliseconds = Math.Round(seconds * 1000);
        return milliseconds < 1000 ? (milliseconds.ToString("0"), "ms") : ((milliseconds / 1000).ToString("N1"), "s");
    }

    public static string Seconds(double seconds) => seconds < 10 ? seconds.ToString("0.00") + " s" : seconds.ToString("N1") + " s";

    public static string Clock(double? unixSeconds) => unixSeconds is not { } at ? ""
        : DateTimeOffset.FromUnixTimeMilliseconds((long)(at * 1000)).LocalDateTime.ToString("T");

    public static string Capitalized(string text) => text.Length == 0 ? text : char.ToUpper(text[0], CultureInfo.CurrentCulture) + text[1..];

    public static string Text(JsonElement? value) => value is not { } element ? "" : element.ValueKind switch
    {
        JsonValueKind.Number when element.TryGetInt64(out long whole) => Whole(whole),
        JsonValueKind.Null or JsonValueKind.Undefined => "",
        _ => element.ToString(),
    };
}

/// A figure: its value large, its unit beside it, what it is under it; a dash before there is one.
public sealed partial class FigureItem(string caption, string help = "") : ObservableObject
{
    public string Caption { get; } = caption;
    public string Help { get; } = help;
    [ObservableProperty] public partial string Value { get; set; } = "–";
    [ObservableProperty] public partial string Unit { get; set; } = "";
    [ObservableProperty] public partial bool Empty { get; set; } = true;

    public void Set(string? value, string unit = "")
    {
        Empty = value == null;
        Value = value ?? "–";
        Unit = value == null ? "" : unit;
    }
}

public sealed partial class ModelItem(string name, string detail) : ObservableObject
{
    public string Name { get; } = name;
    public string Detail { get; } = detail;
    [ObservableProperty] public partial bool Selected { get; set; }
    [ObservableProperty] public partial string Phase { get; set; } = "";
}

public sealed partial class ProfileItem(Profile profile) : ObservableObject
{
    public string Id { get; } = profile.Id;
    public string Model { get; } = profile.Model ?? "";
    public string Name { get; } = profile.Label is { Length: > 0 } label ? label : profile.Name ?? profile.Id;
    public string Detail { get; } = profile.Problem is { Length: > 0 } problem ? problem : string.Join(" · ", new[]
    {
        Fmt.Text(profile.Context) is { Length: > 0 } context ? "Context " + context : null,
        Fmt.Text(profile.Slots) is { Length: > 0 } slots ? slots + " slots" : null,
        profile.Port is { } port ? "Port " + port : null,
    }.Where(part => part != null));
    public bool Broken { get; } = profile.Problem is { Length: > 0 };
    [ObservableProperty] public partial bool Selected { get; set; }
    [ObservableProperty] public partial string Phase { get; set; } = "";
}

/// A request as a line: when it came, how far it has got, and what it took.
public sealed partial class RequestItem(long key) : ObservableObject
{
    public long Key { get; } = key;
    public RequestRow Row { get; private set; } = new();
    [ObservableProperty] public partial string Id { get; set; } = "";
    [ObservableProperty] public partial string ShortId { get; set; } = "";
    [ObservableProperty] public partial string Time { get; set; } = "";
    [ObservableProperty] public partial string Status { get; set; } = "";
    /// What it does or did: so many tokens, Reading prompt, Cancelled.
    [ObservableProperty] public partial string Headline { get; set; } = "";
    /// The facts after it: how fast, how soon, from how much prompt.
    [ObservableProperty] public partial string Facts { get; set; } = "";
    [ObservableProperty] public partial bool Active { get; set; }
    [ObservableProperty] public partial bool Failed { get; set; }

    public void Update(RequestRow row)
    {
        Row = row;
        Id = row.Id ?? "";
        ShortId = Id.StartsWith("chatcmpl-", StringComparison.Ordinal) ? Id[9..] : Id;
        Time = Fmt.Clock(row.Created);
        Status = row.Status ?? "";
        Active = Status is "pending" or "decode";
        Failed = Status == "failed";
        string input = row.Input is { } read ? Fmt.Whole(read) + " in" : "";
        string tokens = row.Output is { } written ? Fmt.Whole(written) + (written == 1 ? " token" : " tokens") : "";
        string?[] facts;
        switch (Status)
        {
            case "pending":
                Headline = row.Prefill == null && row.Queue == null ? "Waiting" : "Reading prompt";
                facts = [input];
                break;
            case "decode":
                Headline = tokens;
                facts = ["Answering", row.DecodeRate is { } speed ? Fmt.Rate(speed) + " tok/s" : null, input];
                break;
            case "cancelled":
                Headline = "Cancelled";
                facts = [tokens, input];
                break;
            case "failed":
                Headline = "Failed";
                facts = [tokens, input];
                break;
            default:
                Headline = tokens.Length > 0 ? tokens : Fmt.Capitalized(Status);
                facts =
                [
                    row.DecodeRate is { } rate ? Fmt.Rate(rate) + " tok/s" : null,
                    row.Ttft is { } first ? "first " + Fmt.Seconds(first) : null,
                    input,
                    row.Cached is > 0 ? Fmt.Whole(row.Cached.Value) + " cached" : null,
                ];
                break;
        }
        Facts = string.Join(" · ", facts.Where(part => !string.IsNullOrEmpty(part)));
    }
}

public sealed record ConfigRow(string Name, string Value);

public static class Collections
{
    /// Makes `target` hold `wanted`, in its order, moving and keeping the items both hold, so that
    /// what is selected stays selected.
    public static void Sync<T>(this ObservableCollection<T> target, IReadOnlyList<T> wanted) where T : class
    {
        var keep = new HashSet<T>(wanted);
        for (int i = target.Count - 1; i >= 0; i--)
            if (!keep.Contains(target[i])) target.RemoveAt(i);
        for (int i = 0; i < wanted.Count; i++)
        {
            if (i < target.Count && ReferenceEquals(target[i], wanted[i])) continue;
            int at = target.IndexOf(wanted[i]);
            if (at >= 0) target.Move(at, i);
            else target.Insert(i, wanted[i]);
        }
    }
}
