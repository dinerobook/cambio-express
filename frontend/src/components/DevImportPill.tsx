import type { DevFileRow } from "../api/developer";
import { Pill } from "./ui";
import { useT } from "../i18n";

/** On the Developer tab (Files and one file): whether the file was
 *  read. "Partly imported" = what could be read is in, the rest is not. */
export function DevImportPill({ row }: { row: Pick<DevFileRow, "imported" | "partly"> }) {
  const t = useT();
  if (row.imported) return <Pill tone="success">{t("dev.imported")}</Pill>;
  if (row.partly) return <Pill tone="warning">{t("dev.partly")}</Pill>;
  return <Pill tone="negative">{t("dev.notImported")}</Pill>;
}
