import { NO_CARDS, type DashboardSummary } from "../api/dashboard";

/** A Dashboard answer with none of the cards; a test adds its own. */
export function dashboard(cards: Partial<DashboardSummary> = {}): DashboardSummary {
  return {
    ...NO_CARDS,
    view: "day", today: "2026-11-26", modules: ["module_money_services"],
    ...cards,
  };
}
