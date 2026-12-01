import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addFuelGrade, deleteFuelGrade, updateFuelGrade, useFuelGrades,
  type FuelGrade, type FuelGradeKind, type FuelGrades as FuelGradesData,
} from "../api/fuel";
import {
  Alert, Button, Card, ConfirmDialog, EmptyState, ErrorState, Field,
  InfoTip, Input, Loading, Modal, ModalActions, PageHeader, PageShell, Pill,
  RowActions, SegmentedControl, useToast, SectionTitle,
} from "../components/ui";
import { FuelTabs } from "../components/FuelTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import { canDo } from "../lib/access";
import { ApiError, apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { formatDate } from "../lib/datetime";
import { fmtQuantity } from "../lib/formatters";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./FuelGrades.module.css";

// /app/fuel/grades — the grades the store sells.
//
// Each grade carries the register's grade number ("001"), so the
// register's fuel report finds it. A grade has a tank (Regular,
// Super, Diesel: it is stuck every day) or is a blend mixed at the
// pump from grades with a tank (Plus = 66% Regular + 34% Super): a
// blend's gallons come out of those tanks.

export default function FuelGrades() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, isError, error, refetch, isFetching } = useFuelGrades();
  const canEdit = canDo("day_close.update");
  const [editing, setEditing] = useState<FuelGrade | null>(null);
  const [deleting, setDeleting] = useState<FuelGrade | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  function replace(next: FuelGradesData) {
    qc.setQueryData(["fuel", "grades", getCurrentIdentity()?.store_id], next);
    // The day pages list the grades too.
    void qc.invalidateQueries({ queryKey: ["fuel", "day"] });
  }

  const title = (
    <>
      {navWord("Fuel")}
      <InfoTip text={t("fuel.grades.tip")} />
    </>
  );
  const head = (
    <>
      <PageCrumbs under="/fuel" current={t("fuel.tab.grades")} />
      <PageHeader title={title} subtitle={t("fuel.grades.subtitle")} />
      <FuelTabs />
    </>
  );

  if (isLoading) {
    return <PageShell>{head}<Loading /></PageShell>;
  }
  if (isError || !data) {
    const off = error instanceof ApiError && error.status === 404;
    return (
      <PageShell>
        {head}
        {off ? (
          <Card>
            <EmptyState title={t("fuel.off.title")} body={t("fuel.off.body")} />
          </Card>
        ) : (
          <ErrorState
            message={apiErrorMessage(error, t("fuel.grades.loadFailed"))}
            onRetry={() => { void refetch(); }}
            busy={isFetching}
          />
        )}
      </PageShell>
    );
  }

  async function onDelete() {
    if (!deleting) return;
    setBusy(true);
    setDeleteError(null);
    try {
      replace(await deleteFuelGrade(deleting.id));
      toast({ message: t("fuel.grades.deleted", { name: deleting.name }), tone: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleteError(apiErrorMessage(err, t("fuel.grades.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell>
      {head}

      {canEdit && (
        <AddGrade
          registerCodes={data.register_codes}
          onAdded={(next, name) => {
            replace(next);
            toast({ message: t("fuel.grades.added", { name }), tone: "success" });
          }}
        />
      )}

      <Card padding="0">
        {data.grades.length === 0 ? (
          <EmptyState title={t("fuel.grades.none")} body={t("fuel.grades.noneBody")} />
        ) : (
          <ul className={styles.list}>
            {data.grades.map((g) => (
              <li key={g.id} className={styles.item}>
                <div className={styles.itemMain}>
                  <span className={styles.itemName}>{g.name}</span>
                  <span className={styles.itemMeta}>
                    <span className={styles.code}>
                      {t("fuel.gradeNumber", { code: g.code })}
                    </span>
                    <Pill tone={g.kind === "tank" ? "neutral" : "info"}>
                      {g.kind === "tank" ? t("fuel.kind.tank") : t("fuel.kind.blend")}
                    </Pill>
                  </span>
                  {g.kind === "blend" && (
                    <span className={g.blend.length ? styles.mix : `${styles.mix} ${styles.warn}`}>
                      {g.blend.length
                        ? g.blend.map((p) => t("fuel.mixPart", {
                          percent: fmtQuantity(p.percent), grade: p.source_name,
                        })).join(" · ")
                        : t("fuel.mixNotSet")}
                    </span>
                  )}
                </div>
                <RowActions
                  title={g.name}
                  actions={[
                    {
                      label: t("fuel.grades.edit"),
                      perm: "day_close.update",
                      onClick: () => setEditing(g),
                    },
                    {
                      label: t("fuel.grades.delete"),
                      perm: "day_close.update",
                      tone: "danger",
                      hidden: g.in_use,
                      onClick: () => { setDeleteError(null); setDeleting(g); },
                    },
                  ]}
                />
              </li>
            ))}
          </ul>
        )}
      </Card>

      {editing && (
        <EditGrade
          grade={editing}
          grades={data.grades}
          onClose={() => setEditing(null)}
          onSaved={(next) => {
            replace(next);
            setEditing(null);
            toast({ message: t("fuel.grades.saved"), tone: "success" });
          }}
        />
      )}

      <ConfirmDialog
        open={deleting != null}
        title={t("fuel.grades.deleteTitle")}
        message={t("fuel.grades.deleteMessage", { name: deleting?.name ?? "" })}
        confirmLabel={t("fuel.grades.delete")}
        confirmTone="danger"
        busy={busy}
        error={deleteError}
        onConfirm={() => { void onDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}


function AddGrade({
  registerCodes, onAdded,
}: {
  registerCodes: FuelGradesData["register_codes"];
  onAdded: (next: FuelGradesData, name: string) => void;
}) {
  const t = useT();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<FuelGradeKind>("tank");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!code.trim() || !name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const next = await addFuelGrade(code.trim(), name.trim(), kind);
      onAdded(next, name.trim());
      setCode("");
      setName("");
      setKind("tank");
    } catch (err) {
      setError(apiErrorMessage(err, t("fuel.grades.addFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <form className={styles.addForm} onSubmit={(e) => { void onSubmit(e); }}>
        <SectionTitle>{t("fuel.grades.addTitle")}</SectionTitle>
        {error && <Alert tone="error">{error}</Alert>}
        <div className={styles.addFields}>
          <Field label={t("fuel.grades.code")} hint={t("fuel.grades.codeHint")} required>
            <Input
              value={code}
              maxLength={10}
              inputMode="numeric"
              onChange={(e) => setCode(e.target.value)}
            />
          </Field>
          <Field label={t("fuel.grades.name")} required>
            <Input
              value={name}
              maxLength={40}
              placeholder={t("fuel.grades.namePlaceholder")}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field label={t("fuel.grades.kind")}>
            <SegmentedControl
              aria-label={t("fuel.grades.kind")}
              value={kind}
              onChange={setKind}
              options={[
                { value: "tank", label: t("fuel.kind.tank") },
                { value: "blend", label: t("fuel.kind.blend") },
              ]}
            />
          </Field>
          <div className={styles.addButton}>
            <Button type="submit" busy={busy} disabled={!code.trim() || !name.trim()}>
              {t("fuel.grades.add")}
            </Button>
          </div>
        </div>
        {registerCodes.length > 0 && (
          <div className={styles.seen}>
            <span>{t("fuel.grades.seen")}</span>
            {registerCodes.map((c) => (
              <button
                key={c.code}
                type="button"
                className={styles.seenCode}
                title={t("fuel.grades.seenLast", { date: formatDate(c.last_day) })}
                onClick={() => setCode(c.code)}
              >
                {c.code}
              </button>
            ))}
          </div>
        )}
      </form>
    </Card>
  );
}


/** Rename a grade, make it a tank or a blend, and set a blend's mix:
 *  a share for each grade with a tank, adding up to 100%. */
function EditGrade({
  grade, grades, onClose, onSaved,
}: {
  grade: FuelGrade;
  grades: FuelGrade[];
  onClose: () => void;
  onSaved: (next: FuelGradesData) => void;
}) {
  const t = useT();
  const tanks = grades.filter((g) => g.kind === "tank" && g.id !== grade.id);
  const [name, setName] = useState(grade.name);
  const [kind, setKind] = useState<FuelGradeKind>(grade.kind);
  const [shares, setShares] = useState<Record<number, string>>(() =>
    Object.fromEntries(grade.blend.map((p) => [p.source_grade_id, String(p.percent)])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const parts = tanks
    .map((g) => ({ source_grade_id: g.id, percent: Number(shares[g.id] || 0) }))
    .filter((p) => p.percent > 0);
  const total = parts.reduce((sum, p) => sum + p.percent, 0);
  const mixOk = kind !== "blend" || parts.length === 0 || Math.abs(total - 100) < 0.01;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!mixOk || !name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await updateFuelGrade(grade.id, {
        name: name.trim(),
        kind,
        ...(kind === "blend" ? { blend: parts } : {}),
      }));
    } catch (err) {
      setError(apiErrorMessage(err, t("fuel.grades.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={t("fuel.grades.editTitle", { name: grade.name })} disabled={busy}>
      <form className={styles.editForm} onSubmit={(e) => { void onSubmit(e); }}>
        {error && <Alert tone="error">{error}</Alert>}
        <Field label={t("fuel.grades.name")} required>
          <Input value={name} maxLength={40} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("fuel.grades.kind")} hint={t("fuel.grades.kindHint")}>
          <SegmentedControl
            aria-label={t("fuel.grades.kind")}
            value={kind}
            onChange={setKind}
            fullWidth
            options={[
              { value: "tank", label: t("fuel.kind.tank") },
              { value: "blend", label: t("fuel.kind.blend") },
            ]}
          />
        </Field>
        {kind === "blend" && (
          <fieldset className={styles.mixSet}>
            <legend className={styles.mixLegend}>{t("fuel.grades.mix")}</legend>
            {tanks.length === 0 ? (
              <p className={styles.mixNote}>{t("fuel.grades.mixNoTanks")}</p>
            ) : tanks.map((g) => (
              <label key={g.id} className={styles.mixRow}>
                <span>{g.name}</span>
                <span className={styles.mixInput}>
                  <Input
                    type="number" inputMode="decimal" min="0" max="100" step="0.01"
                    aria-label={t("fuel.grades.shareOf", { name: g.name })}
                    value={shares[g.id] ?? ""}
                    onChange={(e) => setShares((s) => ({ ...s, [g.id]: e.target.value }))}
                  />
                  <span aria-hidden="true">%</span>
                </span>
              </label>
            ))}
            <p className={mixOk ? styles.mixNote : `${styles.mixNote} ${styles.warn}`} role="status">
              {t("fuel.grades.mixTotal", { total: fmtQuantity(total) })}
            </p>
          </fieldset>
        )}
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={!mixOk || !name.trim()}>
            {t("fuel.grades.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
