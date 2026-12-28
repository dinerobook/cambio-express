namespace DineroBook.CheckDesk.OldProgram;

/// <summary>What the look needs from the old program's database: its
/// tables, how they hang together, and their rows one at a time.</summary>
public interface IOldData : IDisposable
{
    IReadOnlyList<OldTable> Tables { get; }
    IReadOnlyList<OldLink> Links { get; }

    /// <summary>Every row, each value null, text, a number, true or
    /// false, a date, or for a picture or other binary its
    /// <see cref="FileKind.HeadBytes"/> first bytes.</summary>
    IEnumerable<IReadOnlyList<object?>> Rows(OldTable table);
}

/// <summary>A table. One that only points at another file
/// (<paramref name="Elsewhere"/>) is named and never opened: that file
/// is not our copy.</summary>
public sealed record OldTable(
    string Name, IReadOnlyList<OldColumn> Columns, IReadOnlyList<string> Key, bool Elsewhere = false);

public sealed record OldColumn(string Name, string Type);

public sealed record OldLink(string Table, string Column, string ToTable, string ToColumn);

/// <summary>The look cannot go on, with words a store can act on.</summary>
public sealed class OldDataException(string message) : Exception(message);
