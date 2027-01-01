import { isValidElement, type ReactNode } from "react";

import type { DataColumn } from "./DataTable";

// Search over a list the browser holds whole. <DataTable> does it for
// every list that is not paged; a page that pages its own list
// (`pageOf`) calls `searchRows` first.

/** A list this short is read at a glance: no search box over it. */
export const SHORT_LIST = 5;

/** The words a cell shows: the text inside what it draws. What a
 *  component writes by itself (a date, a total) is not seen from here:
 *  such a column says its words with `csv` or `words`. */
function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map((n) => textOf(n as ReactNode)).join(" ");
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children);
  return "";
}

/** Lower case, without accents: "jose" finds "José". */
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

function rowText<T>(row: T, columns: readonly DataColumn<T>[]): string {
  return columns.map((c) => (
    // The column of buttons has no heading, and nothing to find.
    c.header === "" ? "" : [textOf(c.render(row)), c.csv?.(row), c.words?.(row)]
      .filter((v) => v != null).join(" ")
  )).join("\n");
}

/** The rows that contain every word typed, in any column, in the
 *  order they came. Nothing typed: the same list. */
export function searchRows<T>(
  rows: T[], columns: readonly DataColumn<T>[], typed: string,
): T[] {
  const words = plain(typed).split(/\s+/).filter(Boolean);
  if (words.length === 0) return rows;
  return rows.filter((row) => {
    const text = plain(rowText(row, columns));
    return words.every((w) => text.includes(w));
  });
}
