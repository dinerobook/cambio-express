import { useState } from "react";

import {
  takeStarterLines, useStarterLines, type StoreBookAccounts,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { LINE_COLUMNS, STARTER_LEVELS, waitingDepartments } from "../lib/storeBookLines";
import {
  InfoTip,
  Alert, Button, Checkbox, Empty, ErrorState, Loading, Modal, ModalActions,
  useToast,
} from "./ui";
import { tn, useT } from "../i18n";
import styles from "./StarterLinesModal.module.css";

// "Add ready-made lines" on Chart of accounts → Lines (owner,
// 2026-12-22): the superadmin prepares the lines, basic to advanced;
// the store ticks the ones it needs and they become its own, to
// rename, switch off or delete. Nothing is ticked beforehand: a line
// is always one a person asked for. A line that a department without
// one is waiting for says which: its type puts it there once added.

export default function StarterLinesModal({
  open, data, onClose, onAdded,
}: {
  open: boolean;
  data: StoreBookAccounts;
  onClose: () => void;
  onAdded: (next: StoreBookAccounts) => void;
}) {
  const t = useT();
  return (
    <Modal open={open} onClose={onClose} title={t("readyLines.title")}>
      {open && <PickLines data={data} onClose={onClose} onAdded={onAdded} />}
    </Modal>
  );
}

function PickLines({
  data, onClose, onAdded,
}: {
  data: StoreBookAccounts;
  onClose: () => void;
  onAdded: (next: StoreBookAccounts) => void;
}) {
  const t = useT();
  const toast = useToast();
  const list = useStarterLines();
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (list.isLoading) return <Loading />;
  if (list.isError || !list.data) {
    return (
      <ErrorState
        message={apiErrorMessage(list.error, t("readyLines.loadFailed"))}
        onRetry={() => { void list.refetch(); }}
      />
    );
  }
  const rows = list.data.rows;
  if (rows.length === 0) return <Empty>{t("readyLines.none")}</Empty>;

  function toggle(id: number, on: boolean) {
    setError(null);
    setPicked((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  async function onAdd() {
    setBusy(true);
    setError(null);
    try {
      onAdded(await takeStarterLines([...picked]));
      toast({
        message: tn("readyLines.added", picked.size, fmtNumber), tone: "success",
      });
      onClose();
    } catch (err) {
      setError(apiErrorMessage(err, t("readyLines.failed")));
    } finally {
      setBusy(false);
    }
  }

  const waiting = waitingDepartments(data);
  const waitingFor = (type: string | null) => (type == null ? [] : waiting
    .filter((d) => d.department_type === type).map((d) => d.name));
  const columnName = (key: string) => {
    const c = LINE_COLUMNS.find((x) => x.key === key);
    return c ? t(c.label) : key;
  };

  return (
    <div className={styles.body}>
      <p className={styles.intro}>
        {t("readyLines.intro")}
        <InfoTip text={t("readyLines.tip")} />
      </p>
      {STARTER_LEVELS.map((level) => {
        const lines = rows.filter((r) => r.level === level.key);
        if (lines.length === 0) return null;
        return (
          <section key={level.key} className={styles.level}>
            <h3 className={styles.levelTitle}>{t(level.label)}</h3>
            <p className={styles.levelHint}>{t(level.hint)}</p>
            <ul className={styles.lines}>
              {lines.map((r) => {
                const names = r.have ? [] : waitingFor(r.type_key);
                return (
                <li key={r.id} className={styles.line}>
                  <Checkbox
                    checked={r.have || picked.has(r.id)}
                    disabled={r.have || busy}
                    onChange={(on) => toggle(r.id, on)}
                  >
                    <span className={styles.lineText}>
                      <span className={styles.name}>{r.name}</span>
                      <span className={styles.note}>
                        {r.have
                          ? t("readyLines.have")
                          : [columnName(r.column), r.note].filter(Boolean).join(" · ")}
                      </span>
                      {names.length > 0 && (
                        <span className={styles.needed}>
                          {t("readyLines.neededBy", { names: names.join(", ") })}
                        </span>
                      )}
                    </span>
                  </Checkbox>
                </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      {error && <Alert tone="error">{error}</Alert>}
      <ModalActions>
        <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button
          type="button" busy={busy} disabled={busy || picked.size === 0}
          onClick={() => { void onAdd(); }}
        >
          {picked.size === 0
            ? t("readyLines.add") : tn("readyLines.addCount", picked.size, fmtNumber)}
        </Button>
      </ModalActions>
    </div>
  );
}
