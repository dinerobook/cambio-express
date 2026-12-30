import { useState, type ReactNode } from "react";

import { marginOf, priceForMargin } from "../lib/itemPrice";
import { MoneyInput } from "./ui";
import { useT } from "../i18n";

/** Margin %, the part of the retail price that is profit: the other side
 *  of the price box beside it. Typing it changes the price. One box for
 *  the item page and a purchase invoice. */
export function MarginInput({ price, cost, onPrice, hint, dense, ...rest }: {
  price: number;
  /** What one costs; 0 = not known yet, and there is no margin to type. */
  cost: number;
  onPrice: (price: number) => void;
  hint?: ReactNode;
  dense?: boolean;
  "aria-label"?: string;
}) {
  const t = useT();
  // As typed, while typed: the price it makes is a whole cent, so the
  // real margin is a hair off and would jump under the person's hands.
  const [typed, setTyped] = useState<number | null>(null);
  return (
    <div onBlur={() => setTyped(null)}>
      <MoneyInput
        {...rest} label={t("item.margin")} prefix="" fullWidth allowNegative dense={dense}
        value={typed ?? Number((marginOf(price, cost) ?? 0).toFixed(2))}
        disabled={!(cost > 0)}
        hint={cost > 0 ? hint : t("item.marginNeedsCost")}
        onChange={(next) => {
          setTyped(next);
          const makes = priceForMargin(cost, next);
          if (makes != null) onPrice(makes);
        }}
      />
    </div>
  );
}
