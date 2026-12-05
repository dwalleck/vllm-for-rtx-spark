using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;

namespace SparkMonitor.Controls;

/// The rows of a card, one under the other, each inset from the card's edges, with a line between
/// each two that show. A row that hides takes its line with it.
public class CardRows : Panel
{
    public static readonly StyledProperty<IBrush?> LineBrushProperty =
        AvaloniaProperty.Register<CardRows, IBrush?>(nameof(LineBrush));
    public static readonly StyledProperty<double> InsetProperty =
        AvaloniaProperty.Register<CardRows, double>(nameof(Inset), 10);
    public static readonly StyledProperty<double> RowPaddingProperty =
        AvaloniaProperty.Register<CardRows, double>(nameof(RowPadding), 10);

    /// The lines, visuals of the panel's own: a panel can't draw them itself (`Panel.Render` is sealed).
    private readonly List<Border> rules = [];

    static CardRows()
    {
        AffectsMeasure<CardRows>(InsetProperty, RowPaddingProperty);
    }

    public IBrush? LineBrush { get => GetValue(LineBrushProperty); set => SetValue(LineBrushProperty, value); }
    /// From the card's edges to its rows' content and lines.
    public double Inset { get => GetValue(InsetProperty); set => SetValue(InsetProperty, value); }
    /// Above and below a row's content.
    public double RowPadding { get => GetValue(RowPaddingProperty); set => SetValue(RowPaddingProperty, value); }

    protected override Size MeasureOverride(Size availableSize)
    {
        double width = Math.Max(0, availableSize.Width - 2 * Inset), height = 0, widest = 0;
        int shown = 0;
        foreach (var child in Children)
        {
            if (!child.IsVisible) continue;
            child.Measure(new Size(width, double.PositiveInfinity));
            height += child.DesiredSize.Height + 2 * RowPadding;
            widest = Math.Max(widest, child.DesiredSize.Width);
            shown++;
        }
        int wanted = Math.Max(0, shown - 1);
        while (rules.Count < wanted)
        {
            var rule = new Border { Height = 1, IsHitTestVisible = false, [!Border.BackgroundProperty] = this[!LineBrushProperty] };
            rules.Add(rule);
            VisualChildren.Add(rule);
        }
        while (rules.Count > wanted)
        {
            VisualChildren.Remove(rules[^1]);
            rules.RemoveAt(rules.Count - 1);
        }
        foreach (var rule in rules) rule.Measure(new Size(width, 1));
        return new Size(widest + 2 * Inset, height + wanted);
    }

    protected override Size ArrangeOverride(Size finalSize)
    {
        double y = 0, width = Math.Max(0, finalSize.Width - 2 * Inset);
        int next = 0;
        foreach (var child in Children)
        {
            if (!child.IsVisible) continue;
            if (y > 0 && next < rules.Count)
            {
                rules[next++].Arrange(new Rect(Inset, y, width, 1));
                y += 1;
            }
            child.Arrange(new Rect(Inset, y + RowPadding, width, child.DesiredSize.Height));
            y += child.DesiredSize.Height + 2 * RowPadding;
        }
        return new Size(finalSize.Width, y);
    }
}
