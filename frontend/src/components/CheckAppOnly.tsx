import { Button, Card, Loading, SectionTitle } from "./ui";
import { useT } from "../i18n";
import styles from "./DeskPage.module.css";

/** Instead of a back office page inside the Check Desk Windows app,
 *  which is check cashing only. Someone with check cashing is on the
 *  way there (AppShell); someone without it reads why, and can sign in
 *  as somebody else. */
export function CheckAppOnly({ ready, onSignOut }: { ready: boolean; onSignOut: () => void }) {
  const t = useT();
  if (!ready) return <Loading />;
  return (
    <Card className={styles.blocked}>
      <SectionTitle>{t("checkCashing.appOnlyTitle")}</SectionTitle>
      <p>{t("checkCashing.appOnly")}</p>
      <div>
        <Button type="button" onClick={onSignOut}>{t("shell.signOut")}</Button>
      </div>
    </Card>
  );
}
