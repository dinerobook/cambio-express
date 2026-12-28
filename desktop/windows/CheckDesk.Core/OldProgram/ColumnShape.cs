using System.Globalization;
using System.Text;

namespace DineroBook.CheckDesk.OldProgram;

/// <summary>
/// What a column looks like, worked out from its values without keeping
/// or showing any of them: "9 digits", never the number; the years of
/// its dates, never a date (a birth date is a person's).
/// </summary>
public sealed class ColumnShape
{
    private const int MostDifferent = 50;
    private const int MostShapes = 200;
    private const int Shown = 4;
    /// <summary>Longer text is only "text": its layout could give away
    /// more than its kind.</summary>
    private const int LongestSpelledOut = 20;

    private readonly Dictionary<string, long> _shapes = [];
    private readonly HashSet<string> _different = [];
    private long _filled;
    private long _blank;
    private int _shortest = int.MaxValue;
    private int _longest;
    private int _firstYear = int.MaxValue;
    private int _lastYear;

    public void Add(object? value)
    {
        if (value is null or DBNull || value is string s && string.IsNullOrWhiteSpace(s))
        {
            _blank++;
            return;
        }
        _filled++;
        if (value is string text)
        {
            text = text.Trim();
            _shortest = Math.Min(_shortest, text.Length);
            _longest = Math.Max(_longest, text.Length);
        }
        else if (value is DateTime date)
        {
            _firstYear = Math.Min(_firstYear, date.Year);
            _lastYear = Math.Max(_lastYear, date.Year);
        }
        if (value is not byte[] && _different.Count <= MostDifferent)
        {
            _different.Add(Convert.ToString(value, CultureInfo.InvariantCulture) ?? "");
        }
        var shape = ShapeOf(value);
        if (_shapes.Count >= MostShapes && !_shapes.ContainsKey(shape)) shape = "something else";
        _shapes[shape] = _shapes.GetValueOrDefault(shape) + 1;
    }

    public string Describe()
    {
        if (_filled == 0) return "always blank";
        var parts = new List<string>();
        var top = _shapes.OrderByDescending(p => p.Value).ThenBy(p => p.Key, StringComparer.Ordinal).ToList();
        parts.Add(string.Join(", ", top.Take(Shown).Select(p =>
            top.Count == 1 ? p.Key : $"{p.Key} ({Share(p.Value)})")));
        if (top.Count > Shown) parts.Add($"{top.Count - Shown} other shapes");
        if (_longest > 0) parts.Add(_shortest == _longest ? $"{_longest} long" : $"{_shortest} to {_longest} long");
        if (_lastYear > 0) parts.Add($"years {_firstYear} to {_lastYear}");
        if (_different.Count is > 0 and <= MostDifferent) parts.Add($"{_different.Count} different");
        if (_blank > 0) parts.Add($"{_blank.ToString("N0", CultureInfo.InvariantCulture)} blank");
        return string.Join("; ", parts);
    }

    private string Share(long count)
    {
        var percent = 100.0 * count / _filled;
        return percent < 1 ? "under 1%" : $"{Math.Floor(percent).ToString(CultureInfo.InvariantCulture)}%";
    }

    public static string ShapeOf(object value) => value switch
    {
        string text => TextShape(text.Trim()),
        bool => "yes or no",
        DateTime date => date.TimeOfDay == TimeSpan.Zero ? "date" : "date and time",
        Guid => "computer id",
        byte[] head => FileKind.Of(head),
        decimal or double or float => NumberShape(Convert.ToDouble(value, CultureInfo.InvariantCulture)),
        byte or short or int or long => NumberShape(Convert.ToDouble(value, CultureInfo.InvariantCulture)),
        _ => value.GetType().Name,
    };

    private static string NumberShape(double number)
    {
        if (!double.IsFinite(number)) return "not a number";
        if (number == 0) return "zero";
        var size = Math.Abs(number);
        var digits = size < 1 ? 1 : (int)Math.Floor(Math.Log10(size)) + 1;
        var cents = size < 1e13 && Math.Abs(size - Math.Round(size)) > 1e-9 ? " with decimals" : "";
        return $"{(number < 0 ? "minus, " : "")}{Count(digits, "digit")}{cents}";
    }

    private static string TextShape(string text)
    {
        if (LooksEncoded(text)) return "scrambled text, may be encrypted";
        if (!text.Any(char.IsDigit))
        {
            return text.All(c => char.IsLetter(c) || char.IsWhiteSpace(c)) ? "letters" : "letters and signs";
        }
        if (text.Length > LongestSpelledOut) return "text with digits";
        var shape = new StringBuilder();
        for (var at = 0; at < text.Length;)
        {
            var kind = KindOf(text[at]);
            var from = at;
            while (at < text.Length && KindOf(text[at]) == kind) at++;
            if (shape.Length > 0) shape.Append(' ');
            shape.Append(kind switch
            {
                'd' => Count(at - from, "digit"),
                'a' => Count(at - from, "letter"),
                's' => "space",
                // Only the signs a number is written with are shown.
                _ => "-/.,()#".Contains(text[from]) ? text[from].ToString() : "sign",
            });
        }
        return shape.ToString();
    }

    private static char KindOf(char c) =>
        char.IsDigit(c) ? 'd' : char.IsLetter(c) ? 'a' : char.IsWhiteSpace(c) ? 's' : 'p';

    /// <summary>Base64 or hexadecimal, the ways programs write encrypted
    /// bytes as text.</summary>
    private static bool LooksEncoded(string text)
    {
        if (text.Length < 16 || !text.Any(char.IsDigit) || !text.Any(char.IsLetter)) return false;
        if (text.Length % 2 == 0 && text.All(char.IsAsciiHexDigit)) return true;
        return text.Length % 4 == 0 && text.Any(char.IsAsciiLetterUpper) && text.Any(char.IsAsciiLetterLower)
            && text.TrimEnd('=').All(c => char.IsAsciiLetterOrDigit(c) || c is '+' or '/');
    }

    private static string Count(int count, string what) => $"{count} {what}{(count == 1 ? "" : "s")}";
}
