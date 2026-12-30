import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addFuelGrade, deleteFuelGrade, readAgainWhenOpened, updateFuelGrade,
  useFuelGrades,
  type FuelGrade, type FuelGradeKind, type FuelGrades as FuelGradesData,
} from "../api/fuel";
import {
  Alert, Button, Card, ConfirmDelete, DataTable, EmptyState, ErrorState, Field,
  InfoTip, Input, Loading, Modal, ModalActions, PageHeader, PageShell, Pill,
  RowActions, SegmentedControl, useToast, type DataColumn,
} from "../components/ui";
import { FuelTabs } from "../components/FuelTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import { canDo } from "../lib/access";
import { ApiError, apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { formatDate } from "../lib/datetime";
import { fmtQuantity } from "../lib/formatters";
import { t as translate, useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./FuelGrades.module.css";

// /app/fuel/grades — the grades the store sells.
//
// Each grade carries the register's grade number ("001"), so the
// register's fuel report finds it. A grade has a tank (Regular,
// Super, Diesel: it is stuck every day) or is a blend mixed at the
// pump from grades with a tank (Plus = 66% Regular + 34% Super): a
// blend's gallons come out of those tanks.
//
// Every store starts with Regular, Plus and Super (owner, 2026-12-29:
// ready like the payment types; Edit for whoever may, Delete only with
// its box). They get ids of their own with the store's first save.

export default function FuelGrades() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, isError, error, refetch, isFetching } = useFuelGrades();
  const canEdit = canDo("fuel_setup.update");
  const [editing, setEditing] = useState<FuelGrade | null>(null);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<FuelGrade | null>(null);

  function replace(next: FuelGradesData) {
    qc.setQueryData(["fuel", "grades", getCurrentIdentity()?.store_id], next);
    // The day pages and the invoices list the grades too, and the
    // fuel's cost on the P&L is worked out from the tanks.
    void qc.invalidateQueries({ queryKey: ["fuel", "day"] });
    void qc.invalidateQueries({ queryKey: ["fuel", "invoices"] });
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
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
      <PageHeader
        title={title}
        actions={canEdit ? (
          <Button onClick={() => setAdding(true)}>{t("fuel.grades.add")}</Button>
        ) : undefined}
      />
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

  return (
    <PageShell>
      {head}

      {adding && (
        <AddGrade
          grades={data.grades}
          registerCodes={data.register_codes}
          onClose={() => setAdding(false)}
          onAdded={(next, name) => {
            replace(next);
            setAdding(false);
            toast({ message: t("fuel.grades.added", { name }), tone: "success" });
          }}
        />
      )}

      {canEdit && data.grades.length > 0 && data.register_codes.length > 0 && (
        <Alert tone="warning">
          {t("fuel.grades.unset", {
            codes: data.register_codes.map((c) => c.code).join(", "),
          })}
        </Alert>
      )}

      <Card>
        <DataTable
          columns={gradeColumns(data.grades, setDeleting)}
          rows={data.grades}
          rowKey={(g) => g.id}
          // The row opens the grade (UI-STANDARDS §7 "Opening a row").
          onRowClick={canEdit ? (g) => setEditing(g) : undefined}
          rowLabel={(g) => t("common.openNamed", { name: g.name })}
          emptyTitle={t("fuel.grades.none")}
          emptyBody={canEdit ? t("fuel.grades.noneBody") : undefined}
        />
      </Card>

      {editing && (
        <EditGrade
          grade={editing}
          grades={data.grades}
          registerCodes={data.register_codes}
          onClose={() => setEditing(null)}
          onSaved={(next) => {
            replace(next);
            setEditing(null);
            toast({ message: t("fuel.grades.saved"), tone: "success" });
          }}
        />
      )}

      <ConfirmDelete
        item={deleting}
        title={() => t("fuel.grades.deleteTitle")}
        message={(g) => t("fuel.grades.deleteMessage", { name: g.name })}
        run={async (g) => {
          try {
            replace(await deleteFuelGrade(g.id));
          } catch (err) {
            readAgainWhenOpened(qc);
            throw err;
          }
        }}
        done={(g) => t("fuel.grades.deleted", { name: g.name })}
        failed={t("fuel.grades.deleteFailed")}
        onClose={() => setDeleting(null)}
      />
    </PageShell>
  );
}


/** Why a grade has no Delete: its figures, which stay whatever is
 *  done, before a mix, which can be changed. */
function whyItStays(grade: FuelGrade, grades: FuelGrade[]): string {
  if (grade.has_figures) return translate("fuel.grades.staysFigures");
  const blends = grades.filter((b) => (
    b.blend.some((p) => p.source_grade_id === grade.id)
  ));
  return translate("fuel.grades.staysInMix", {
    blends: blends.map((b) => b.name).join(", "),
  });
}

function gradeColumns(
  grades: FuelGrade[], onDelete: (g: FuelGrade) => void,
): DataColumn<FuelGrade>[] {
  const t = translate;
  return [
    { key: "name", header: t("fuel.grades.name"), render: (g) => <strong>{g.name}</strong> },
    {
      key: "code", header: t("fuel.grades.colNumber"),
      render: (g) => <span className={styles.code}>{t("fuel.gradeNumber", { code: g.code })}</span>,
    },
    {
      key: "kind", header: t("fuel.grades.kind"),
      render: (g) => (
        <Pill tone={g.kind === "tank" ? "neutral" : "info"}>
          {g.kind === "tank" ? t("fuel.kind.tank") : t("fuel.kind.blend")}
        </Pill>
      ),
    },
    {
      key: "mix", header: t("fuel.grades.colMix"),
      render: (g) => (g.kind !== "blend" ? "—" : (
        <span className={g.blend.length ? styles.mix : `${styles.mix} ${styles.warn}`}>
          {g.blend.length
            ? g.blend.map((p) => t("fuel.mixPart", {
              percent: fmtQuantity(p.percent), grade: p.source_name,
            })).join(" · ")
            : t("fuel.mixNotSet")}
        </span>
      )),
    },
    {
      key: "actions", header: "", label: "",
      render: (g) => (g.in_use ? (canDo("fuel_setup.delete") && (
        <span className={styles.stays}>{whyItStays(g, grades)}</span>
      )) : (
        <RowActions
          title={g.name}
          actions={[{
            label: t("common.delete"),
            perm: "fuel_setup.delete",
            tone: "danger",
            onClick: () => onDelete(g),
          }]}
        />
      )),
    },
  ];
}


/** Add a grade: a popup the page header opens (UI-STANDARDS §2
 *  "Popup or page"). */
function AddGrade({
  grades, registerCodes, onAdded, onClose,
}: {
  grades: FuelGrade[];
  registerCodes: FuelGradesData["register_codes"];
  onAdded: (next: FuelGradesData, name: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<FuelGradeKind>("tank");
  // Choosing Blend shows the mix right here (owner, 2026-12-17).
  const mix = useBlendMix(grades.filter((g) => g.kind === "tank"), []);
  const mixOk = kind !== "blend" || mix.ok;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!code.trim() || !name.trim() || !mixOk) return;
    setBusy(true);
    setError(null);
    try {
      const next = await addFuelGrade(
        code.trim(), name.trim(), kind,
        kind === "blend" && mix.parts.length ? mix.parts : undefined,
      );
      onAdded(next, name.trim());
    } catch (err) {
      readAgainWhenOpened(qc);
      setError(apiErrorMessage(err, t("fuel.grades.addFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={t("fuel.grades.addTitle")} disabled={busy}>
      <form className="ds-form" onSubmit={(e) => { void onSubmit(e); }}>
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
          <Field group label={t("fuel.grades.kind")}>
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
        </div>
        {kind === "blend" && <BlendMix mix={mix} />}
        <RegisterCodes codes={registerCodes} onPick={setCode} />
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit" busy={busy}
            disabled={!code.trim() || !name.trim() || !mixOk}
          >
            {t("fuel.grades.add")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}


/** The numbers the register sold that no grade has: a press on one
 *  fills it in. Shared by the Add and the Edit popups. */
function RegisterCodes({ codes, onPick }: {
  codes: FuelGradesData["register_codes"];
  onPick: (code: string) => void;
}) {
  const t = useT();
  if (codes.length === 0) return null;
  return (
    <div className={styles.seen}>
      <span>{t("fuel.grades.seen")}</span>
      {codes.map((c) => (
        <button
          key={c.code}
          type="button"
          className={styles.seenCode}
          title={t("fuel.grades.seenLast", { date: formatDate(c.last_day) })}
          onClick={() => onPick(c.code)}
        >
          {c.code}
        </button>
      ))}
    </div>
  );
}


/** Rename a grade, make it a tank or a blend, and set a blend's mix:
 *  a share for each grade with a tank, adding up to 100%. */
function EditGrade({
  grade, grades, registerCodes, onClose, onSaved,
}: {
  grade: FuelGrade;
  grades: FuelGrade[];
  registerCodes: FuelGradesData["register_codes"];
  onClose: () => void;
  onSaved: (next: FuelGradesData) => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [name, setName] = useState(grade.name);
  const [code, setCode] = useState(grade.code);
  const [kind, setKind] = useState<FuelGradeKind>(grade.kind);
  const mix = useBlendMix(
    grades.filter((g) => g.kind === "tank" && g.id !== grade.id), grade.blend,
  );
  const mixOk = kind !== "blend" || mix.ok;
  const mixText = (parts: { source_grade_id: number; percent: number }[]) =>
    parts.map((p) => `${p.source_grade_id}:${p.percent}`).sort().join(" ");
  // The past days are worked out with the same mix (a wrong one is put
  // right everywhere): say so before it is saved.
  const changesPast = (grade.has_figures && (
    kind !== grade.kind || code.trim() !== grade.code
    || (kind === "blend" && mixText(mix.parts) !== mixText(grade.blend))))
    // The days the register sold that number are this grade's then.
    || registerCodes.some((c) => c.code === code.trim());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!mixOk || !name.trim() || !code.trim()) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await updateFuelGrade(grade.id, {
        name: name.trim(),
        ...(code.trim() !== grade.code ? { code: code.trim() } : {}),
        kind,
        ...(kind === "blend" ? { blend: mix.parts } : {}),
      }));
    } catch (err) {
      readAgainWhenOpened(qc);
      setError(apiErrorMessage(err, t("fuel.grades.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={t("fuel.grades.editTitle", { name: grade.name })} disabled={busy}>
      <form className={styles.editForm} onSubmit={(e) => { void onSubmit(e); }}>
        {error && <Alert tone="error">{error}</Alert>}
        <div className={styles.addFields}>
          <Field label={t("fuel.grades.code")} hint={t("fuel.grades.codeHint")} required>
            <Input
              value={code} maxLength={10} inputMode="numeric"
              onChange={(e) => setCode(e.target.value)}
            />
          </Field>
          <Field label={t("fuel.grades.name")} required>
            <Input value={name} maxLength={40} onChange={(e) => setName(e.target.value)} />
          </Field>
        </div>
        <RegisterCodes codes={registerCodes} onPick={setCode} />
        <Field group label={t("fuel.grades.kind")} hint={t("fuel.grades.kindHint")}>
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
        {kind === "blend" && <BlendMix mix={mix} />}
        {changesPast && <Alert tone="warning">{t("fuel.grades.changesPast")}</Alert>}
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={!mixOk || !name.trim() || !code.trim()}>
            {t("fuel.grades.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}


type BlendPart = { source_grade_id: number; percent: number };

/** A blend's mix as typed: a share for each grade with a tank. No
 *  share at all is fine (the mix is set later); otherwise the shares
 *  add up to 100%. Shared by the Add and the Edit popups. */
function useBlendMix(
  offered: FuelGrade[], initial: FuelGrade["blend"],
) {
  // The grades as the popup opened: a list read again behind it can
  // carry other ids, and the shares typed would be on none of them.
  const [tanks] = useState(offered);
  const [shares, setShares] = useState<Record<number, string>>(() =>
    Object.fromEntries(initial.map((p) => [p.source_grade_id, String(p.percent)])));
  const parts: BlendPart[] = tanks
    .map((g) => ({ source_grade_id: g.id, percent: Number(shares[g.id] || 0) }))
    .filter((p) => p.percent > 0);
  const total = parts.reduce((sum, p) => sum + p.percent, 0);
  const ok = parts.length === 0 || Math.abs(total - 100) < 0.01;
  function setShare(id: number, value: string) {
    setShares((s) => ({ ...s, [id]: value }));
  }
  return { tanks, shares, setShare, parts, total, ok };
}


function BlendMix({ mix }: { mix: ReturnType<typeof useBlendMix> }) {
  const t = useT();
  return (
    <fieldset className={styles.mixSet}>
      <legend className={styles.mixLegend}>{t("fuel.grades.mix")}</legend>
      {mix.tanks.length === 0 ? (
        <p className={styles.mixNote}>{t("fuel.grades.mixNoTanks")}</p>
      ) : (
        <>
          {mix.tanks.map((g) => (
            <label key={g.id} className={styles.mixRow}>
              <span>{g.name}</span>
              <span className={styles.mixInput}>
                <Input
                  type="number" inputMode="decimal" min="0" max="100" step="0.01"
                  aria-label={t("fuel.grades.shareOf", { name: g.name })}
                  value={mix.shares[g.id] ?? ""}
                  onChange={(e) => mix.setShare(g.id, e.target.value)}
                />
                <span aria-hidden="true">%</span>
              </span>
            </label>
          ))}
          <p
            className={mix.ok ? styles.mixNote : `${styles.mixNote} ${styles.warn}`}
            role="status"
          >
            {t("fuel.grades.mixTotal", { total: fmtQuantity(mix.total) })}
          </p>
        </>
      )}
    </fieldset>
  );
}
