import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  updateProfile, useProfile, useSessionStatus, type ProfileResponse,
} from "../api/account";
import { getCurrentIdentity } from "./auth";
import { inDesktopApp } from "./scanner";
import { entriesFor, isNew, NEWEST } from "./whatsNew";

/** The "What's new" list of the signed-in person: their entries, how many
 *  they have not read, and opening it, which marks them read on their
 *  own login (so it follows them to another computer). */
export function useWhatsNew() {
  const queryClient = useQueryClient();
  const profile = useProfile().data;
  const status = useSessionStatus().data;
  const [open, setOpen] = useState(false);
  // What was new when it was opened: the marks stay while it is read.
  const [marked, setMarked] = useState<ReadonlySet<number>>(new Set());

  const entries = entriesFor({
    identity: getCurrentIdentity(),
    features: status?.features,
    deskApp: inDesktopApp(),
  });
  // Signed in AS somebody: their news is not ours to read.
  const unread = profile && status && !status.impersonation
    ? entries.filter((e) => isNew(e, profile)) : [];

  function show() {
    setMarked(new Set(unread.map((e) => e.n)));
    setOpen(true);
    if (unread.length === 0) return;
    queryClient.setQueryData<ProfileResponse>(["account", "profile"],
      (was) => was && { ...was, whats_new_seen: NEWEST });
    // If it is not saved, the mark is back on the next visit.
    void updateProfile({ whats_new_seen: NEWEST }).catch(() => {});
  }

  return { entries, unread: unread.length, marked, open, show, close: () => setOpen(false) };
}
