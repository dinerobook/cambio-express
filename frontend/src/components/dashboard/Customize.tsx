import { useSaveDashboardCards, type DashboardCards } from "../../api/dashboard";
import { useApiErrorToast } from "../../lib/useApiErrorToast";
import { useT } from "../../i18n";
import { Button, PanelButton, Switch } from "../ui";
import type { Card } from "./cards";
import styles from "./dashboard.module.css";

/** A person's own choice of cards (owner, 2027-01-01): a switch for
 *  every card they may have. It saves at once, for them alone. */
export function Customize({ cards, choice }: { cards: Card[]; choice: DashboardCards }) {
  const t = useT();
  const toastApiError = useApiErrorToast();
  const save = useSaveDashboardCards();
  const put = (next: DashboardCards) => save.mutate(next, {
    onError: (e) => toastApiError(e, t("dash.customizeFailed")),
  });
  // Only what differs from the standard page is kept, so a card made
  // standard later reaches everybody who never said no to it.
  const turn = (card: Card, on: boolean) => {
    const show = choice.show.filter((k) => k !== card.key);
    const hide = choice.hide.filter((k) => k !== card.key);
    if (on && !card.standard) show.push(card.key);
    if (!on && card.standard) hide.push(card.key);
    put({ show, hide });
  };
  const changed = choice.show.length + choice.hide.length > 0;
  return (
    <PanelButton
      align="end" title={t("dash.yourDashboard")}
      trigger={<Button tone="secondary">{t("dash.customize")}</Button>}
      head={changed && (
        <Button tone="ghost" size="sm" onClick={() => put({ show: [], hide: [] })}>
          {t("dash.backToStandard")}
        </Button>
      )}
    >
      <span className="ds-muted">{t("dash.onlyYou")}</span>
      <div className={styles.switches}>
        {cards.map((c) => (
          <Switch key={c.key} checked={c.on} onChange={(on) => turn(c, on)}>{t(c.label)}</Switch>
        ))}
      </div>
    </PanelButton>
  );
}
