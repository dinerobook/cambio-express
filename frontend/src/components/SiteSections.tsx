import { useEffect } from "react";

import { usePublicPricing } from "../api/billing";
import type { components } from "../api/openapi";
import { tn, tNodes, useT, type MessageKey } from "../i18n";
import { wholeMoney } from "../lib/formatters";
import { PRODUCT_GROUPS } from "../lib/productFeatures";
import { SiteStart } from "./LoginShowcase";
import { SiteFooter } from "./SiteFooter";
import styles from "./SiteSections.module.css";
import { Accordion, ButtonLink } from "./ui";

type PublicPlan = components["schemas"]["PublicPlan"];

const STEPS: { title: MessageKey; body: MessageKey }[] = [
  { title: "site.step.send", body: "site.step.sendBody" },
  { title: "site.step.count", body: "site.step.countBody" },
  { title: "site.step.lock", body: "site.step.lockBody" },
  { title: "site.step.month", body: "site.step.monthBody" },
];

const PLAN_POINTS: Record<"basic" | "pro", MessageKey[]> = {
  basic: [
    "site.plan.basic1", "site.plan.basic2", "site.plan.basic3",
    "site.plan.basic4", "site.plan.basic5",
  ],
  pro: ["site.plan.pro1", "site.plan.pro2", "site.plan.pro3"],
};

const QUESTIONS: { q: MessageKey; a: MessageKey }[] = [
  { q: "site.faq.hardware", a: "site.faq.hardwareAnswer" },
  { q: "site.faq.bank", a: "site.faq.bankAnswer" },
  { q: "site.faq.msbOnly", a: "site.faq.msbOnlyAnswer" },
  { q: "site.faq.switch", a: "site.faq.switchAnswer" },
  { q: "site.faq.team", a: "site.faq.teamAnswer" },
  { q: "site.faq.spanish", a: "site.faq.spanishAnswer" },
  { q: "site.faq.leave", a: "site.faq.leaveAnswer" },
];

/** The details, on /features: what it does, how a day goes, prices,
 *  questions. Every claim is something the product does today. */
export default function SiteSections() {
  const t = useT();
  // Prices come from the server (PLAN_CATALOG), never a copy here:
  // a copy that used to live on this page drifted from checkout.
  const pricing = usePublicPricing();
  const plan = (key: string) => pricing.data?.plans.find((p) => p.key === key);

  // The browser looks for a shared link's target (/app/#pricing)
  // before React has drawn it, so go there once it is on the page.
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView?.();
  }, []);

  return (
    <div className={styles.site}>
      <section className={styles.section} id="product">
        <h2 className={styles.title}>{t("site.product.title")}</h2>
        <p className={styles.lead}>{t("site.product.lead")}</p>
        {PRODUCT_GROUPS.map((group) => (
          <div key={group.key} className={styles.group}>
            <div className={styles.groupHead}>
              <h3 className={styles.groupTitle}>{t(group.title)}</h3>
              <p className={styles.groupLead}>{t(group.lead)}</p>
            </div>
            <dl className={styles.modules}>
              {group.modules.map((m) => (
                <div key={m.name} className={styles.module}>
                  <dt>{t(m.name)}</dt>
                  <dd>
                    {t(m.body)}
                    {m.onRequest && (
                      <span className={styles.onRequest}>{t("site.onRequest")}</span>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </section>

      <div className={styles.band}>
        <section className={styles.section} id="day">
          <h2 className={styles.title}>{t("site.steps.title")}</h2>
          <ol className={styles.steps}>
            {STEPS.map((s, i) => (
              <li key={s.title} className={styles.step}>
                <span className={styles.stepNumber} aria-hidden="true">{i + 1}</span>
                <h3 className={styles.stepTitle}>{t(s.title)}</h3>
                <p className={styles.stepBody}>{t(s.body)}</p>
              </li>
            ))}
          </ol>
          <p className={styles.stepsNote}>{t("site.steps.note")}</p>
        </section>
      </div>

      <section className={styles.section} id="pricing">
        <h2 className={styles.title}>{t("site.pricing.title")}</h2>
        <p className={styles.lead}>{t("site.pricing.lead")}</p>
        <div className={styles.plans}>
          <Plan name="Basic" planKey="basic" plan={plan("basic")} />
          <Plan name="Pro" planKey="pro" plan={plan("pro")} />
        </div>
        <p className={styles.fine}>{t("site.pricing.fine")}</p>
      </section>

      <section className={`${styles.section} ${styles.faq}`} id="questions">
        <h2 className={styles.title}>{t("site.faq.title")}</h2>
        <div className={styles.questions}>
          {QUESTIONS.map(({ q, a }) => (
            <Accordion key={q} title={t(q)}>
              <p className={styles.answer}>{t(a)}</p>
            </Accordion>
          ))}
        </div>
      </section>

      <div className={styles.band}>
        <section className={`${styles.section} ${styles.closing}`}>
          <h2 className={styles.title}>{t("site.closing")}</h2>
          <SiteStart tone="primary" />
        </section>
      </div>

      <SiteFooter />
    </div>
  );
}

/** One plan. Until its price has loaded (or if it can't), the plan
 *  still says what it holds and the button still works. */
function Plan({ name, planKey, plan }: {
  name: string; planKey: "basic" | "pro"; plan: PublicPlan | undefined;
}) {
  const t = useT();
  return (
    <div className={styles.plan}>
      <h3 className={styles.planName}>{name}</h3>
      {plan ? (
        <>
          <p className={styles.price}>
            {tNodes("site.plan.price", {
              price: <strong>{wholeMoney(plan.monthly_cents)}</strong>,
            })}
          </p>
          <p className={styles.yearly}>
            {plan.months_free > 0
              ? tn("site.plan.yearly", plan.months_free, String, {
                price: wholeMoney(plan.yearly_cents),
              })
              : t("site.plan.yearlyPlain", { price: wholeMoney(plan.yearly_cents) })}
          </p>
        </>
      ) : (
        <p className={styles.yearly}>{t("site.plan.priceAtSignup")}</p>
      )}
      <ul className={styles.planPoints}>
        {PLAN_POINTS[planKey].map((k) => <li key={k}>{t(k)}</li>)}
      </ul>
      <ButtonLink to="/signup" size="lg" className={styles.planButton}>
        {t("site.start")}
      </ButtonLink>
    </div>
  );
}
