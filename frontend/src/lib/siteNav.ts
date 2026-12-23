import type { MessageKey } from "../i18n";

/** A link in the public top bar to a part of the page under it. */
export type SiteNavLink = { href: string; label: MessageKey };

/** The parts of /features (components/SiteSections.tsx). */
export const FEATURE_LINKS: SiteNavLink[] = [
  { href: "#product", label: "site.nav.product" },
  { href: "#day", label: "site.nav.day" },
  { href: "#pricing", label: "site.nav.pricing" },
  { href: "#questions", label: "site.nav.questions" },
];
