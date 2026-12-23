import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { usePublicPricing } from "../api/billing";
import { useT, type MessageKey } from "../i18n";
import { dayTotals, EXAMPLE_DAYS } from "../lib/exampleDays";
import { fmtMoney2, wholeMoney } from "../lib/formatters";
import styles from "./HomeSections.module.css";
import { SiteFooter } from "./SiteFooter";
import { ButtonLink } from "./ui";

/** Under the sign-in form on the home page: three pictures and the
 *  price. Few words on purpose (owner, 2026-12-23: "we need minimal
 *  home page"); everything else is on /features. */
export default function HomeSections() {
  const t = useT();
  const pricing = usePublicPricing();
  const price = (key: string) => {
    const plan = pricing.data?.plans.find((p) => p.key === key);
    return plan ? wholeMoney(plan.monthly_cents) : null;
  };
  const basic = price("basic");
  const pro = price("pro");

  return (
    <div className={styles.home}>
      <section className={styles.pictures} aria-label={t("site.home.pictures")}>
        <Picture title="site.home.day"><DayPicture /></Picture>
        <Picture title="site.home.bank"><BankPicture /></Picture>
        <Picture title="site.home.month"><MonthPicture /></Picture>
      </section>

      <section className={styles.price}>
        <h2 className={styles.priceTitle}>{t("site.pricing.title")}</h2>
        {basic && pro && (
          <div className={styles.plans}>
            <div>
              <span className={styles.amount}>{basic}</span>
              <span className={styles.planName}>{t("site.home.basic")}</span>
            </div>
            <div>
              <span className={styles.amount}>{pro}</span>
              <span className={styles.planName}>{t("site.home.pro")}</span>
            </div>
          </div>
        )}
        <div className={styles.start}>
          <ButtonLink to="/signup" tone="primary" size="lg">{t("site.start")}</ButtonLink>
          <span>{t("site.startNote")}</span>
        </div>
      </section>

      <SiteFooter><Link to="/features">{t("site.home.more")}</Link></SiteFooter>
    </div>
  );
}

function Picture({ title, children }: { title: MessageKey; children: ReactNode }) {
  const t = useT();
  return (
    <figure className={styles.picture}>
      {/* An example for the eye; the caption says what it means. */}
      <div className={styles.frame} aria-hidden="true">{children}</div>
      <figcaption className={styles.caption}>{t(title)}</figcaption>
    </figure>
  );
}

/** A closed day: what came in, what went out, and that it balances.
 *  The gas station's example day, so the figures really add up. */
function DayPicture() {
  const t = useT();
  const { moneyIn, moneyOut, overShort } = dayTotals(CLOSED_DAY);
  const rows: [MessageKey, number][] = [
    ["sb.col.sales", moneyIn], ["sb.col.tenders", moneyOut], ["site.day.even", overShort],
  ];
  return (
    <div className={styles.sheet}>
      {rows.map(([name, cents]) => (
        <div key={name} className={styles.row}>
          <span>{t(name)}</span><span className="ds-mono">{fmtMoney2(cents / 100)}</span>
        </div>
      ))}
    </div>
  );
}

const CLOSED_DAY = EXAMPLE_DAYS.find((d) => d.key === "gas")!;

/** Bank rows on the left, the books on the right, joined where they
 *  are the same money. */
function BankPicture() {
  const t = useT();
  const amounts = [148_50, 1_204_00, 86_25];
  return (
    <div className={styles.bank}>
      <span className={styles.side}>{t("site.home.bankSide")}</span>
      <span />
      <span className={styles.side}>{t("site.home.booksSide")}</span>
      {amounts.map((cents) => (
        <BankRow key={cents} amount={fmtMoney2(cents / 100)} />
      ))}
    </div>
  );
}

function BankRow({ amount }: { amount: string }) {
  return (
    <>
      <span className={`ds-mono ${styles.chip}`}>{amount}</span>
      <svg viewBox="0 0 48 20" className={styles.link}>
        <path d="M0 10h14M34 10h14" />
        <path className={styles.tick} d="M18 10l4 5 8-10" />
      </svg>
      <span className={`ds-mono ${styles.chip}`}>{amount}</span>
    </>
  );
}

/** A month of days adding up to one line. */
function MonthPicture() {
  const points = DAYS.map((d, i) => {
    const total = DAYS.slice(0, i + 1).reduce((a, b) => a + b, 0);
    return [8 + i * 9.1, 112 - total * 0.17, d] as const;
  });
  return (
    <svg viewBox="0 0 280 124" className={styles.month}>
      {points.map(([x, , d]) => (
        <rect key={x} className={styles.bar} x={x - 2.5} y={116 - d} width="5" height={d} rx="1.5" />
      ))}
      <path className={styles.sum} d={`M${points.map(([x, y]) => `${x} ${y}`).join("L")}`} />
      <circle className={styles.end} cx={points[29][0]} cy={points[29][1]} r="4.5" />
    </svg>
  );
}

const DAYS = [
  14, 18, 16, 22, 28, 26, 12, 15, 19, 17, 24, 30, 27, 13, 16,
  18, 20, 23, 31, 25, 14, 17, 19, 21, 26, 32, 28, 15, 18, 22,
];
