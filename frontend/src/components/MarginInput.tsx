import { useRef, useState, type ReactNode } from "react";

import { marginOf, priceForMargin } from "../lib/itemPrice";
import { MoneyInput } from "./ui";
import { useT } from "../i18n";

/** Margin %, the part of the retail price that is profit: the other side
 *  of the price box beside it. Typing it changes the price; emptied, or
 *  typed back (a scanner that hit this box does), the price is the one
 *  it was. One box for an item's form and a purchase invoice. */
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
  const [typed, setTyped] = useState<{ margin: number; zero: boolean } | null>(null);
  const makesNow = marginOf(price, cost);
  const shown = Number((makesNow ?? 0).toFixed(2));
  // The price and its margin (null = none) as they were when the cursor
  // came in.
  const now = { price, shown: makesNow == null ? null : shown };
  const before = useRef(now);
  // A 0 is a margin; an empty box is none.
  const zero = useRef(false);
  return (
    <div
      onFocus={() => { before.current = now; }}
      onBlur={() => setTyped(null)}
    >
      <MoneyInput
        {...rest} label={t("item.margin")} prefix="" fullWidth allowNegative dense={dense}
        value={typed?.margin ?? shown}
        zeroTyped={typed?.zero ?? (makesNow != null && shown === 0)}
        onZeroTyped={(is) => { zero.current = is; }}
        disabled={!(cost > 0)}
        hint={cost > 0 ? hint : t("item.marginNeedsCost")}
        onChange={(next) => {
          setTyped({ margin: next, zero: zero.current });
          if ((next === 0 && !zero.current) || next === before.current.shown) {
            onPrice(before.current.price);
            return;
          }
          const makes = priceForMargin(cost, next);
          if (makes != null) onPrice(makes);
        }}
      />
    </div>
  );
}
