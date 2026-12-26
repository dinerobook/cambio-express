import type { ReactNode } from "react";

import { useT, type MessageKey } from "../i18n";
import { useRotation } from "../lib/useRotation";
import styles from "./StoreScene.module.css";

/** How long each part of the store stays lit before the next. */
export const STORE_SCENE_INTERVAL_MS = 4000;

const PARTS: { key: string; name: MessageKey; line: MessageKey }[] = [
  { key: "fuel", name: "site.scene.fuel", line: "site.scene.fuelLine" },
  { key: "register", name: "site.scene.register", line: "site.scene.registerLine" },
  { key: "items", name: "site.scene.items", line: "site.scene.itemsLine" },
  { key: "money", name: "site.scene.money", line: "site.scene.moneyLine" },
  { key: "office", name: "site.scene.office", line: "site.scene.officeLine" },
];

/** The picture on the home page: one store after dark, pumps to
 *  office, lighting up a part at a time with a few words on what
 *  DineroBook does there. The drawing is for the eye (and a pointer);
 *  the row of names under it is the control for everyone. */
export function StoreScene() {
  const t = useT();
  const { index, moving, pick, hold } = useRotation(PARTS.length, STORE_SCENE_INTERVAL_MS);
  const part = PARTS[index];

  /** One part of the drawing: lit when it is its turn. */
  const zone = (key: string, children: ReactNode) => {
    const i = PARTS.findIndex((p) => p.key === key);
    return (
      <g
        className={`${styles.zone} ${i === index ? styles.on : ""}`}
        data-zone={key}
        data-lit={i === index}
        onClick={() => pick(i)}
      >
        {children}
      </g>
    );
  };

  return (
    <section className={styles.scene} aria-label={t("site.scene.aria")} {...hold}>
      <svg viewBox="10 34 734 322" className={styles.drawing} aria-hidden="true">
        {/* Sky */}
        <g className={styles.stars}>
          {STARS.map(([x, y, r]) => <circle key={`${x}-${y}`} cx={x} cy={y} r={r} />)}
        </g>
        <path className={styles.moon} d="M92 44a24 24 0 1 0 25 33 20 20 0 0 1-25-33z" />

        {/* The building everything hangs on */}
        <rect className={styles.wall} x="288" y="146" width="262" height="206" />
        <rect className={styles.wall} x="282" y="138" width="274" height="10" rx="2" />
        <rect className={styles.wall} x="550" y="186" width="178" height="166" />
        <rect className={styles.wall} x="546" y="178" width="188" height="10" rx="2" />

        {zone("office", (
          <>
            <rect className={styles.wall} x="336" y="52" width="166" height="86" />
            <rect className={styles.wall} x="330" y="44" width="178" height="10" rx="2" />
            <rect className={styles.glass} x="354" y="68" width="130" height="56" rx="3" />
            {/* A person at a desk, the month on the screen */}
            <circle className={styles.person} cx="384" cy="95" r="7" />
            <path className={styles.person} d="M370 124c0-13 6-19 14-19s14 6 14 19z" />
            <rect className={styles.object} x="414" y="84" width="50" height="32" rx="3" />
            <path className={styles.detail} d="M422 108v-6M430 108v-11M438 108v-8M446 108v-15M454 108v-18" />
            <path className={styles.edge} d="M404 124h72M439 116v8" />
          </>
        ))}

        {zone("fuel", (
          <>
            <path className={styles.beam} d="M38 172h204l22 180H16z" />
            <rect className={styles.object} x="66" y="170" width="8" height="182" />
            <rect className={styles.object} x="206" y="170" width="8" height="182" />
            <rect className={styles.wall} x="22" y="134" width="236" height="36" rx="4" />
            <path className={styles.tube} d="M30 163h220" />
            <text className={styles.sign} x="140" y="155" textAnchor="middle">{t("site.scene.fuelSign")}</text>
            {[92, 162].map((x) => (
              <g key={x}>
                <rect className={styles.object} x={x} y="272" width="30" height="74" rx="4" />
                <rect className={styles.glass} x={x + 5} y="279" width="20" height="16" rx="2" />
                <path className={styles.edge} d={`M${x + 8} 304h14M${x + 8} 311h14`} />
                <path className={styles.edge} d={`M${x + 30} 288c10 0 10 8 10 16v18c0 7-8 7-8 0v-8`} />
              </g>
            ))}
            <rect className={styles.object} x="80" y="346" width="124" height="6" rx="2" />
          </>
        ))}

        {zone("register", (
          <>
            <text className={styles.sign} x="419" y="173" textAnchor="middle">{t("site.scene.storeSign")}</text>
            {/* Awning */}
            <path className={styles.awning} d="M300 184h238l8 20H292z" />
            <path className={styles.edge} d="M334 184l-5 20M368 184l-3 20M402 184l-1 20M436 184l1 20M470 184l3 20M504 184l5 20" />
            <rect className={styles.glass} x="302" y="214" width="112" height="104" rx="3" />
            {/* Cashier, counter and register */}
            <circle className={styles.person} cx="336" cy="250" r="9" />
            <path className={styles.person} d="M319 288c0-17 7-25 17-25s17 8 17 25z" />
            <path className={styles.object} d="M302 288h112v30H302z" />
            <path className={styles.object} d="M368 288l4-15h26l4 15z" />
            <rect className={styles.object} x="374" y="258" width="22" height="12" rx="2" />
            <path className={styles.detail} d="M379 264h12M377 280h16" />
          </>
        ))}

        {/* Door */}
        <rect className={styles.glassPlain} x="424" y="214" width="46" height="138" rx="2" />
        <path className={styles.edge} d="M447 214v138M441 280v18M453 280v18" />

        {zone("items", (
          <>
            {/* Shelves of goods in the window */}
            <rect className={styles.glass} x="480" y="214" width="58" height="104" rx="3" />
            {[0, 1, 2].map((row) => (
              <g key={row}>
                <path className={styles.edge} d={`M484 ${247 + row * 32}h50`} />
                {[0, 1, 2].map((col) => (
                  <rect
                    key={col} className={styles.goods}
                    x={487 + col * 16} y={229 + row * 32 + col * 3}
                    width="12" height={18 - col * 3} rx="2"
                  />
                ))}
              </g>
            ))}
          </>
        ))}

        {zone("money", (
          <>
            <text className={styles.sign} x="640" y="211" textAnchor="middle">{t("site.scene.moneySign")}</text>
            <rect className={styles.glass} x="568" y="222" width="100" height="76" rx="3" />
            {/* The teller behind the glass, the customer in front */}
            <circle className={styles.person} cx="606" cy="252" r="8" />
            <path className={styles.person} d="M591 288c0-15 6-23 15-23s15 8 15 23z" />
            <path className={styles.edge} d="M634 222v66" />
            <rect className={styles.object} x="560" y="288" width="116" height="12" rx="2" />
            <rect className={styles.bill} x="642" y="276" width="24" height="12" rx="2" />
            <circle className={styles.detail} cx="654" cy="282" r="2.5" />
            <circle className={styles.customer} cx="700" cy="254" r="10" />
            <path className={styles.customer} d="M682 352v-60c0-15 8-24 18-24s18 9 18 24v60z" />
          </>
        ))}

        <path className={styles.ground} d="M10 352h734" />
      </svg>

      <div className={styles.names} role="group" aria-label={t("site.scene.parts")}>
        {PARTS.map((p, i) => (
          <button
            key={p.key}
            type="button"
            className={styles.name}
            aria-pressed={i === index}
            onClick={() => pick(i)}
          >
            {t(p.name)}
          </button>
        ))}
      </div>
      <p className={styles.line} aria-live={moving ? "off" : "polite"}>{t(part.line)}</p>
    </section>
  );
}

const STARS: [number, number, number][] = [
  [40, 96, 1.2], [168, 46, 1.6], [214, 82, 1.1], [270, 40, 1.3], [300, 104, 1],
  [548, 48, 1.4], [586, 96, 1.1], [640, 52, 1.7], [690, 118, 1.1], [728, 50, 1.3],
  [610, 146, 1],
];
