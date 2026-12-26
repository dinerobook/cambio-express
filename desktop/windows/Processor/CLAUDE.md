# DineroBook Processor and DineroBook Manager

> Loaded automatically when Claude reads a file in this folder. These
> are the rules the service and its window must keep; the reasons, the
> owner's words and everything else are in [`README.md`](README.md).
> Read it before changing either program.

- BOOutbox is always a network share, the service runs as
  NetworkService, and nobody at the store types an id, a name or a
  password, for Windows or for DineroBook: the computer is connected
  with a one-time code.
- Each file is copied to this computer's own inbox the moment it is
  complete and sent from there. Another back office (Modisoft) may be
  reading the same folder at the same time.
- Nothing is deleted from BOOutbox unless the store turned on "Delete
  files from XMLGateway" (off by default).
- With "Read BOInBox too" on, BOInBox is read as well, and neither
  folder waits on the other. Its files are only shown; they book
  nothing.
- A server value used here (a limit, a path, an answer) goes in
  `ServerContract.cs`, with its check.
- It replaces the Python site agent (`agent/`) for new installs.
