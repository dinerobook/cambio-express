import { useLocation, useNavigate, useSearchParams } from "react-router-dom";

import styles from "../components/ReceiptPanel.module.css";
import { ApiError } from "./api";

// The receipt opens beside a Transactions list from this width;
// narrower, a row opens the ticket's own page (UI-STANDARDS §7
// "Register receipts").
export const SIDE_PANEL_MIN_WIDTH = 1100;

function roomForPanel(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia(`(min-width: ${SIDE_PANEL_MIN_WIDTH}px)`).matches;
}

/** Which ticket's receipt is open beside a Transactions list
 *  (`<ReceiptSplit>`). It rides in the URL as `transaction`, beside the
 *  list's filters, but choosing one keeps the page the list is on (a
 *  filter change would reset it). */
export function useOpenReceipt() {
  const navigate = useNavigate();
  const [sp, setSP] = useSearchParams();
  const selected = Number(sp.get("transaction")) || null;
  const set = (id: number | null) => {
    const next = new URLSearchParams(sp);
    if (id) next.set("transaction", String(id));
    else next.delete("transaction");
    setSP(next, { replace: true });
  };
  return {
    selected,
    /** Beside the list when the window has room, else its own page. */
    open: (id: number) => (roomForPanel() ? set(id) : navigate(`/transactions/${id}`)),
    close: () => set(null),
    /** The class that marks the rows of the open ticket. */
    rowClass: (id: number) => (id === selected ? styles.selectedRow : undefined),
  };
}

/** A transaction link that finds nothing: its file came again whole and
 *  replaced what a cut off copy had, or its day was booked again before
 *  2026-12-28, when that gave every transaction a new id. */
export function isGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** "Back to transactions" from a ticket's own page: the list as it
 *  was left (its dates, search, tab, page and view) when the person
 *  came from it, else the Receipts list. */
export function useBackToTransactions() {
  const navigate = useNavigate();
  const location = useLocation();
  // "default" is the key of the first page a tab opened (a pasted
  // link): there is nothing of ours to go back to.
  return () => {
    if (location.key !== "default") void navigate(-1);
    else void navigate("/transactions");
  };
}
