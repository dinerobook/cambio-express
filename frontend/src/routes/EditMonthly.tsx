import { useEffect, useId, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  MONTHLY_LINES,
  MONTHLY_SECTION_LABELS,
  autoFigureText,
  monthlyLineName,
  updateMonthly,
  useMonthly,
  usePLCategories,
  type MonthlyAutoFigure,
  type MonthlyRow,
  type MonthlyLine, type MonthlySection,
  type PLCategoryRow,
} from "../api/monthly";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import {
  Alert, AppLink, Button, Card, ErrorState, FormActions,
  Loading, MoneyInput, PageHeader, PageShell, Textarea, useToast, SectionTitle,
} from "../components/ui";
import { RegisterFigure } from "../components/RegisterFigure";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./EditMonthly.module.css";
import { monthName } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, tNodes, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// Edit page for the monthly P&L at /app/monthly/edit?year=Y&month=M.
//
// Every line is an open box, the store's own categories included
// (owner, 2026-12-22; Monthly INVARIANTS "The person's own figure"). A
// line the bank, the daily books or the returned checks fill holds that
// figure and says where it is from under the box; what the person
// changes counts instead, and "Use" goes back. Only the lines the
// person changed are sent, so a figure that filled itself since the
// page was opened is never frozen by a save.

const SECTIONS: MonthlySection[] = ["Income", "Expenses", "Cash flow"];

/** One box: a line of the P&L or one of the store's categories. */
interface Box { key: string; name: string; hint?: string }

type Figures = Record<string, number>;

function figuresOf(r: MonthlyRow | null): Figures {
  const out: Figures = {};
  for (const l of MONTHLY_LINES) {
    out[l.key] = r ? Number(r[l.key]) || 0 : 0;
  }
  for (const c of r?.custom_lines ?? []) out[c.slug] = c.amount;
  return out;
}

const cents = (n: number | undefined) => Math.round((n ?? 0) * 100);

export default function EditMonthly() {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const identity = getCurrentIdentity();
  const [sp]     = useSearchParams();
  // Number(null) is 0, which counts as "finite" — a missing param must
  // stay NaN so the "Missing year or month" guard below fires and no
  // /monthly/0/0 request goes out.
  const year  = Number(sp.get("year") || NaN);
  const month = Number(sp.get("month") || NaN);

  const detail = useMonthly(
    Number.isFinite(year) ? year : undefined,
    Number.isFinite(month) ? month : undefined,
  );

  const cats = usePLCategories();

  // What the person changed; a line not here shows the server's figure.
  const [typed, setTyped] = useState<Figures>({});
  const [notes, setNotes] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err,  setErr]  = useState<string | null>(null);

  // A successful load starts the form over from what the server holds.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a month loaded again is the new starting point of the form
    setTyped({});
    setNotes(null);
  }, [detail.data]);

  const report = detail.data?.report ?? null;
  // The store's own name per line; absent keys fall back to ours.
  const labels = detail.data?.labels ?? {};
  const saved = figuresOf(report);
  const autos = new Map<string, MonthlyAutoFigure>(
    (report?.auto_figures ?? []).map((a) => [a.line, a]),
  );
  const own = new Set(report?.own_lines ?? []);
  const figure = (key: string) => typed[key] ?? saved[key] ?? 0;
  const changed = Object.keys(typed).filter(
    (key) => cents(typed[key]) !== cents(saved[key]),
  );
  const savedNotes = report?.notes ?? "";

  // A line that is not offered any more (`onlyInUse`): its box shows
  // only in a month that has a figure on it, or where the store named it.
  const retired = (l: MonthlyLine) => Boolean(l.onlyInUse)
    && !saved[l.key] && !own.has(l.key) && !autos.has(l.key)
    && monthlyLineName(l.key, labels[l.key]) === t(l.label);

  const isDirty = changed.length > 0
    || (notes != null && notes !== savedNotes);
  const guard = useUnsavedGuard(isDirty && !busy, {
    message: t("pl.unsaved"),
  });

  /** What a changed line is sent as: back on the automatic figure
   *  (null) when the box holds it again, else the amount. */
  function sent(key: string): number | null {
    const auto = autos.get(key);
    const value = typed[key];
    // A 0 on a line nothing fills is a cleared box: the server knows.
    return auto && cents(auto.amount) === cents(value) ? null : value;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!Number.isFinite(year) || !Number.isFinite(month) ||
        identity?.store_id == null) {
      return;
    }
    setErr(null);
    setBusy(true);
    try {
      await updateMonthly(year, month, {
        notes: notes ?? savedNotes,
        figures: Object.fromEntries(changed.map((key) => [key, sent(key)])),
      });
      // The P&L page, the month list and the dashboards read cached
      // copies of this month; without this they show the old numbers
      // until the cache goes stale.
      void queryClient.invalidateQueries({ queryKey: ["monthly"] });
      toast({ message: t("pl.saved"), tone: "success" });
      guard.proceed(() => navigate(`/monthly?year=${year}&month=${month}`, { replace: true }));
    } catch (e) {
      setErr(apiErrorMessage(e, t("pl.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  if (identity?.store_id == null) {
    return (
      <PageShell>
        <PageHeader title={t("pl.editTitle")} />
        <p>{t("pl.signInEdit")}</p>
      </PageShell>
    );
  }

  if (!Number.isFinite(year) || !Number.isFinite(month)) {
    return (
      <PageShell>
        <PageHeader title={t("pl.editTitle")} />
        <p>{t("pl.missingMonth")}</p>
      </PageShell>
    );
  }

  if (detail.isError && detail.data === undefined) {
    return (
      <PageShell>
        <PageHeader title={t("pl.editTitle")} />
        <ErrorState
          message={t("pl.loadMonthFailed")}
          onRetry={() => void detail.refetch()}
          busy={detail.isFetching}
        />
      </PageShell>
    );
  }

  if (detail.isLoading || detail.data === undefined || cats.isLoading) {
    return (
      <PageShell>
        <Loading />
      </PageShell>
    );
  }

  if (detail.data.close) {
    return (
      <PageShell>
        <PageHeader title={t("pl.editTitle")} />
        <Alert tone="info">
          {t("close.noEdit")}{" "}
          <AppLink to={`/monthly?year=${year}&month=${month}`}>{t("plTx.back")}</AppLink>
        </Alert>
      </PageShell>
    );
  }

  // The store's categories: the ones in use, and any other the month
  // has a figure on (an archived one keeps its line).
  const lines = new Map((report?.custom_lines ?? []).map((c) => [c.slug, c]));
  const listed: (Pick<PLCategoryRow, "slug" | "name" | "parent"> & { section: string })[] = [
    ...(cats.data?.rows ?? []).filter((c) => !c.archived || lines.has(c.slug)),
  ];
  const known = new Set(listed.map((c) => c.slug));
  listed.push(...[...lines.values()].filter((c) => !known.has(c.slug)));
  const nameOf = (key: string) => (
    listed.find((c) => c.slug === key)?.name ?? monthlyLineName(key, labels[key])
  );

  function boxesOf(sec: MonthlySection): Box[] {
    const half = sec === "Income" ? "income" : sec === "Expenses" ? "expense" : "";
    return [
      ...MONTHLY_LINES.filter((l) => l.section === sec && !retired(l)).map((l) => ({
        key: l.key as string, name: monthlyLineName(l.key, labels[l.key]),
      })),
      ...listed.filter((c) => c.section === half).map((c) => ({
        key: c.slug, name: c.name,
        hint: c.parent ? t("pl.partOf", { name: nameOf(c.parent) }) : undefined,
      })),
    ];
  }

  return (
    <PageShell>
      <header>

        <PageCrumbs
          under="/reports"
          via={[{ label: navWord("Monthly P&L"), to: "/monthly" }]}
          current={t("common.edit")}
        />

        <PageHeader title={t("pl.editTitle")} tip={t("pl.editNote")} />
        <p className={styles.headerMono}>
          {monthName(month, "short")} {year}
        </p>
        <p className={styles.headerNote}>
          {tNodes("pl.renameNote", {
            link: (
              <AppLink to="/account/categories">{t("pl.renameLink")}</AppLink>
            ),
          })}
        </p>
      </header>

      <form
        onSubmit={onSubmit}
        className="ds-form"
      >
        {SECTIONS.map((sec) => (
          <Card key={sec}>
            <SectionTitle>{t(MONTHLY_SECTION_LABELS[sec])}</SectionTitle>
            <div className={styles.fieldGrid}>
              {boxesOf(sec).map(({ key, name, hint }) => (
                <FigureBox
                  key={key}
                  name={name}
                  hint={hint}
                  value={figure(key)}
                  auto={autos.get(key)}
                  own={own.has(key)}
                  onChange={(v) => setTyped((f) => ({ ...f, [key]: v }))}
                />
              ))}
            </div>
          </Card>
        ))}

        <Card>
          <SectionTitle>{t("pl.notes")}</SectionTitle>
          <Textarea
            value={notes ?? savedNotes}
            onChange={(e) => setNotes(e.target.value)}
            rows={4}
          />
        </Card>

        {err && <Alert tone="error">{err}</Alert>}

        <FormActions guard={guard}>
          <Button
            type="button"
            tone="secondary"
            onClick={() => guard.confirmLeave(
              () => navigate(`/monthly?year=${year}&month=${month}`),
            )}
            disabled={busy}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {busy ? t("common.saving") : t("common.save")}
          </Button>
        </FormActions>
      </form>
    </PageShell>
  );
}

/** One line's box, always open. Under it: what fills the line by
 *  itself this month, a green tick while the box holds that, a red
 *  mark and "Use" once the person's own figure counts instead. */
function FigureBox({
  name, hint, value, auto, own, onChange,
}: {
  name: string;
  hint?: string;
  value: number;
  auto?: MonthlyAutoFigure;
  /** The saved figure is the person's own. */
  own: boolean;
  onChange: (next: number) => void;
}) {
  const id = useId();
  return (
    <div className={styles.box}>
      <MoneyInput
        label={name}
        hint={hint}
        value={value}
        onChange={onChange}
        allowNegative
        aria-describedby={auto ? id : undefined}
      />
      {auto && (
        <RegisterFigure
          id={id}
          value={fmtMoney2(auto.amount)}
          text={autoFigureText(auto)}
          differs={cents(auto.amount) !== cents(value)}
          onUse={() => onChange(auto.amount)}
          useTitle={t(own ? "pl.auto.back" : "pl.auto.use")}
        />
      )}
    </div>
  );
}
