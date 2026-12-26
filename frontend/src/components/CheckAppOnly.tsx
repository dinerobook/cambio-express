import { useState } from "react";

import { isMemberSession, useMyStores } from "../api/switchStore";
import { tNodes, useT } from "../i18n";
import { GateScreen } from "./GateScreen";
import SwitchStoreModal from "./SwitchStoreModal";
import { Button, Loading } from "./ui";

/** The Check Desk Windows app for someone signed in without check
 *  cashing (it was switched off, or taken from them, while they were
 *  in: a new sign-in is refused before this). Check cashing is all the
 *  app has, so they get this and never the back office's sidebar
 *  (owner, 2026-12-26). */
export function CheckAppOnly({ off, storeName, onSignOut }: {
  /** The store has no check cashing; otherwise this login has none.
   *  Undefined while the answer is on its way. */
  off: boolean | undefined;
  storeName: string;
  onSignOut: () => void;
}) {
  const t = useT();
  const stores = useMyStores(isMemberSession());
  const [switching, setSwitching] = useState(false);
  if (off === undefined) return <Loading />;
  const store = storeName ? <strong>{storeName}</strong> : t("gate.thisStore");
  return (
    <>
      <GateScreen
        mark={<img src="/static/check-desk-logo.svg" alt="" width="44" height="44" />}
        title={off ? t("desk.offTitle") : t("desk.noAccessTitle")}
        actions={(
          <>
            {(stores.data?.stores.length ?? 0) > 0 && (
              <Button type="button" onClick={() => setSwitching(true)}>{t("shell.switchStore")}</Button>
            )}
            <Button type="button" tone="secondary" onClick={onSignOut}>{t("gate.signOut")}</Button>
          </>
        )}
      >
        {tNodes(off ? "desk.offBody" : "desk.noAccessBody", { store })}
      </GateScreen>
      <SwitchStoreModal open={switching} onClose={() => setSwitching(false)} />
    </>
  );
}
