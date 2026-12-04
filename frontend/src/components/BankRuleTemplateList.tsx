import type { ReactNode } from "react";

import type { BankRuleTemplateRow } from "../api/bankSync";
import { BankRuleSentence } from "./BankRuleSentence";
import { DataTable, type DataColumn } from "./ui";
import { t as translate, useT } from "../i18n";
import styles from "./BankRuleTemplateList.module.css";

/** The platform's bank rule templates as the kit `<DataTable>`: name +
 *  rule sentence, then the row's own control. One list for both pages
 *  that show them — the store's Bank rules ("Use") and the platform's
 *  Rule templates (opens on the row, Delete in the menu). */
export function BankRuleTemplateList({
  rows, action, onRowClick, emptyTitle,
}: {
  rows: BankRuleTemplateRow[];
  action: (t: BankRuleTemplateRow) => ReactNode;
  /** Opens a template (UI-STANDARDS §7 "Opening a row"). */
  onRowClick?: (t: BankRuleTemplateRow) => void;
  emptyTitle: string;
}) {
  useT(); // the column headings follow a language switch
  return (
    <DataTable
      columns={templateColumns(action)}
      rows={rows}
      rowKey={(r) => r.id}
      onRowClick={onRowClick}
      rowLabel={(r) => translate("common.openNamed", { name: r.name })}
      rowClassName={(r) => (r.enabled ? undefined : styles.off)}
      emptyTitle={emptyTitle}
    />
  );
}

function templateColumns(action: (t: BankRuleTemplateRow) => ReactNode): DataColumn<BankRuleTemplateRow>[] {
  const t = translate;
  return [
    {
      key: "template", header: t("rules.colTemplate"),
      render: (r) => (
        <div className={styles.body}>
          <span className={styles.name}>{r.name}</span>
          <BankRuleSentence rule={r} target={r.target_label || r.target_kind} off={!r.enabled} />
        </div>
      ),
    },
    { key: "action", header: "", label: "", align: "right", render: (r) => action(r) },
  ];
}
