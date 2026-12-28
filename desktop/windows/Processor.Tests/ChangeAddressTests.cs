using System.Runtime.ExceptionServices;
using System.Windows.Forms;
using DineroBook.Manager;
using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>
/// Advanced settings, "Change address": the real controls, without showing
/// them. Owner, 2026-12-28: he picked a folder, chose "Use this address",
/// opened Change address again, and the path was not there.
/// </summary>
public class ChangeAddressTests
{
    private const string Usual = ProcessorSettings.DefaultWatchFolder;

    [Fact]
    public void The_path_chosen_before_is_in_the_box() => OnWindow(() =>
    {
        using var field = new PlaceField("Register", Usual);
        field.Load(Usual);
        Assert.Equal("", BoxOf(field)); // nobody chose one yet

        field.Choose(@"D:\Files", "");

        Assert.Equal(@"D:\Files", field.Address);
        Assert.Equal(@"D:\Files", BoxOf(field));
    });

    [Fact]
    public void It_is_there_too_after_the_settings_are_saved_and_loaded_again() => OnWindow(() =>
    {
        using var field = new PlaceField("Register", Usual);
        field.Load(@"D:\Files");
        Assert.Equal(@"D:\Files", BoxOf(field));
    });

    [Fact]
    public void The_usual_address_chosen_by_hand_is_shown_until_the_settings_are_loaded_again() => OnWindow(() =>
    {
        using var field = new PlaceField("Register", Usual);
        field.Load(Usual);
        field.Choose(Usual, "");
        Assert.Equal(Usual, BoxOf(field));

        field.Load(Usual); // Advanced settings closed: the next person did not choose it

        Assert.Equal("", BoxOf(field));
    });

    [Fact]
    public void No_word_in_the_window_is_the_address_the_program_came_with() => OnWindow(() =>
    {
        using var field = new PlaceField("Register", Usual);
        field.Load(Usual);
        using var window = field.ChangeWindow();
        Assert.DoesNotContain(All(field).Concat(All(window)), c =>
            c.Text.Contains("BOOutBox", StringComparison.OrdinalIgnoreCase) || c.Text.Contains(@"10.5.48.2"));
    });

    [Fact]
    public void There_is_no_button_back_to_the_usual_address() => OnWindow(() =>
    {
        using var window = new AddressForm("Register", @"D:\Files");
        Assert.Equal(["Browse…", "Cancel", "Use this address"], All(window).OfType<Button>().Select(b => b.Text).Order());
    });

    [Theory]
    [InlineData(@"D:\Files\One", "")] // Windows' window opens at D:\Files with "One" in its box
    [InlineData(@"D:\", @"D:\")] // nothing above it: said, or it opens at the last place
    [InlineData(@"\\pc\share", @"\\pc\share")]
    public void Browse_opens_at_the_folder(string start, string firstPlace) => OnWindow(() =>
    {
        using var browse = AddressForm.BrowseWindow(start);
        Assert.Equal(start, browse.SelectedPath);
        Assert.Equal(firstPlace, browse.InitialDirectory);
    });

    [Fact]
    public void With_nowhere_to_start_Browse_opens_on_the_desktop() => OnWindow(() =>
    {
        using var browse = AddressForm.BrowseWindow("");
        Assert.Equal(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), browse.InitialDirectory);
    });

    private static string BoxOf(PlaceField field)
    {
        using var window = field.ChangeWindow();
        return All(window).OfType<TextBox>().Single().Text;
    }

    private static IEnumerable<Control> All(Control parent) =>
        parent.Controls.Cast<Control>().SelectMany(All).Prepend(parent);

    /// <summary>Windows' controls want a thread of their own kind (STA).</summary>
    private static void OnWindow(Action test)
    {
        Exception? failed = null;
        var thread = new Thread(() =>
        {
            try { test(); } catch (Exception ex) { failed = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failed is not null) ExceptionDispatchInfo.Capture(failed).Throw();
    }
}
