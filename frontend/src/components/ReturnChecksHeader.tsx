import type { ReactNode } from "react";

import { Button, ButtonLink, PageHeader, TabsBar, TabsLink } from "./ui";
import { PageCrumbs } from "./PageCrumbs";
import { ReturnCheckFormModal } from "./ReturnCheckFormModal";
import { useAddPopup } from "../lib/useAddPopup";
import { useT } from "../i18n";
import styles from "./ReturnChecksHeader.module.css";

/** The top of every Returned checks view: one title (the sidebar's
 *  "Returned checks"), the two ways to add (one check, in a popup; or
 *  a batch the bank sent back together, on its own page because it has
 *  a row per check), and the four views — Checks, Batches, By company,
 *  By customer. Each tab is its own URL so a filtered view can be
 *  shared and Back returns to it. */
export function ReturnChecksHeader({ subtitle }: { subtitle?: ReactNode }) {
  const t = useT();
  // Add check is a popup (owner, 2026-12-04); an old
  // /return-checks/new link lands here with ?add=1 and opens it.
  const add = useAddPopup("return_checks.create");
  return (
    <>
      <PageCrumbs />
      <PageHeader
        title={t("returnCheck.listTitle")}
        subtitle={subtitle}
        actions={(
          <div className={styles.actions}>
            <ButtonLink to="/return-checks/batches/new" tone="secondary" size="sm">
              {t("returnCheck.newBatchButton")}
            </ButtonLink>
            <Button
              tone="primary" size="sm" perm="return_checks.create"
              onClick={add.show}
            >
              {t("returnCheck.newButton")}
            </Button>
          </div>
        )}
      />
      {add.open && <ReturnCheckFormModal onClose={add.close} />}
      <TabsBar>
        <TabsLink to="/return-checks" end>{t("returnCheck.tabChecks")}</TabsLink>
        <TabsLink to="/return-checks/batches" end>{t("returnCheck.tabBatches")}</TabsLink>
        <TabsLink to="/return-checks/companies">{t("returnCheck.tabCompanies")}</TabsLink>
        <TabsLink to="/return-checks/customers">{t("returnCheck.tabCustomers")}</TabsLink>
      </TabsBar>
    </>
  );
}
