import type { DevFileRow } from "../api/developer";
import { Pill } from "./ui";
import { useT } from "../i18n";

/** On the Developer tab (Files and one file): a file that brought a
 *  transaction already staged from another file (P11) — never
 *  counted. Other content is a problem to look at ("Same
 *  transaction, different content"); the same content was only sent
 *  before. Nothing for any other file. */
export function DevRepeatPill({ row }: { row: Pick<DevFileRow, "repeat"> }) {
  const t = useT();
  if (row.repeat === "different") {
    return <Pill tone="negative">{t("dev.different")}</Pill>;
  }
  if (row.repeat === "same") {
    return <Pill tone="neutral">{t("dev.sentBefore")}</Pill>;
  }
  return null;
}
