using Avalonia.Controls;

namespace SparkMonitor.Views;

/// A question before something that stops work: Cancel, which Return and Escape choose, or the
/// action by its name.
public partial class ConfirmDialog : Window
{
    public ConfirmDialog() : this("", "") { }

    public ConfirmDialog(string action, string question)
    {
        InitializeComponent();
        Title = action;
        Question.Text = question;
        Confirm.Content = action;
        Cancel.Click += (_, _) => Close(false);
        Confirm.Click += (_, _) => Close(true);
    }
}
