using System.Collections.Concurrent;

namespace DineroBook.CheckDesk;

/// <summary>
/// One thread that does its jobs in order. The scanner's library lives
/// on it: MagTek's programs load it and make every call from one
/// thread, and a call that never comes back holds up this thread and
/// nothing else. It never keeps the program running.
/// </summary>
internal sealed class WorkThread
{
    private readonly BlockingCollection<Action> _jobs = [];

    public WorkThread(string name)
    {
        var thread = new Thread(() =>
        {
            foreach (var job in _jobs.GetConsumingEnumerable()) job();
        })
        {
            IsBackground = true,
            Name = name,
        };
        // The library sets itself up for this kind of thread (MSXML).
        if (OperatingSystem.IsWindows()) thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
    }

    public Task<T> Run<T>(Func<T> job)
    {
        var done = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
        _jobs.Add(() =>
        {
            try
            {
                done.SetResult(job());
            }
            catch (Exception e)
            {
                done.SetException(e);
            }
        });
        return done.Task;
    }
}
