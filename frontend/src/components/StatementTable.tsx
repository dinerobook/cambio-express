import type { ReactNode } from "react";

import {
  Empty, Pill, Table, tdStyle, tdStyleRight, thStyle, thStyleRight, type PillTone,
} from "./ui";
import { fmtMoney2 } from "../lib/formatters";
import { useT } from "../i18n";
import styles from "./StatementTable.module.css";

/** One part of a profit and loss, read like a receipt: every line with
 *  its amount and a pill saying where the figure comes from, then the
 *  part's total. Shared by the Monthly P&L and the Retail P&L, so both
 *  statements read the same. */
export interface StatementRow {
  key: string;
  name: ReactNode;
  /** A sentence under the name ("Less $4.00 the company charges"). */
  note?: ReactNode;
  /** No line of the part has one: the "From" column goes. */
  source?: { label: string; tone: PillTone };
  /** In dollars, signed as it counts in the total. */
  amount: number;
  /** A button for this line, in a column of its own. */
  action?: ReactNode;
  /** A sum inside the part ("Cost of goods"), not a line. */
  strong?: boolean;
}

export function StatementTable({ rows, empty, total, totalLabel }: {
  rows: StatementRow[];
  empty: string;
  total: number;
  totalLabel: string;
}) {
  const t = useT();
  if (rows.length === 0) return <Empty>{empty}</Empty>;
  const actions = rows.some((row) => row.action != null);
  const sources = rows.some((row) => row.source != null);
  // Three or four columns do not fit a narrow place: there each line
  // stacks, its pill under its name.
  const stacks = actions || sources;
  const stack = (cell: string) => (stacks ? cell : "");
  const table = (
    <Table>
      <thead className={stack(styles.stackHead)}>
        <tr>
          <th style={thStyle}>{t("pl.colLine")}</th>
          {sources && <th style={thStyle} className={stack(styles.from)}>{t("pl.colFrom")}</th>}
          <th style={thStyleRight}>{t("pl.colAmount")}</th>
          {actions && <th style={thStyleRight} aria-label={t("common.actions")} />}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key} className={stack(styles.stackRow)}>
            <td style={tdStyle} className={row.strong ? styles.strong : undefined}>
              <span className={styles.name}>{row.name}</span>
              {row.note && <span className={styles.note}>{row.note}</span>}
            </td>
            {sources && (
              <td style={tdStyle} className={stack(styles.stackFrom)}>
                {row.source && <Pill tone={row.source.tone}>{row.source.label}</Pill>}
              </td>
            )}
            <td
              style={tdStyleRight}
              className={`${styles.amount} ${row.strong ? styles.strong : ""}`}
            >
              {fmtMoney2(row.amount)}
            </td>
            {actions && (
              <td style={tdStyleRight} className={styles.stackAction}>{row.action}</td>
            )}
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr className={stack(styles.stackRow)}>
          <td style={tdStyle} className={styles.strong} colSpan={sources ? 2 : 1}>{totalLabel}</td>
          <td style={tdStyleRight} className={`${styles.amount} ${styles.strong}`}>
            {fmtMoney2(total)}
          </td>
          {actions && <td />}
        </tr>
      </tfoot>
    </Table>
  );
  if (!stacks) return table;
  return <div className={actions ? styles.fit : styles.fitPhone}>{table}</div>;
}
