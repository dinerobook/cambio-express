"""Developer — a superadmin's tools inside a store (read only, one delete).

The store's Developer tab (owner, 2026-11-20: "developer tab store k
andar … tab hi dikhe jab super admin … impersonate ho k login kare")
lists every Passport file the store's register sent — what the
DineroBook Processor or the site agent uploaded — with why one did
not import, and opens any of them as raw XML. A superadmin debugs a
store from inside it, in the browser, without signing in twice.

Files has a tab for each of Passport's folders (owner, 2026-12-25):
BOOutBox, those files, and BOInBox (``Services/boinbox.py``), what a
back office wrote for the register. BOInBox files book nothing, and
the delete below never touches them.

Who may call it: only an impersonation token (``impersonated_by``)
whose impersonator is still an active superadmin. Never the store's
own people, its owner or an accountant, whatever their permissions.
The store is the token's own (``resolve_store_scope``): no store id
is read from the client. Every route is a GET and writes nothing,
except one (owner, 2026-12-16): ``POST /developer/files/delete``
deletes the store's staged files over a range of booked days — never
a day not booked yet, never the booked data. Only a superadmin may
call it (a staff impersonator's tab stays read only), and it writes
an audit row in the platform log and the store's (invariant 7).
"""
