import { useNavigate } from "react-router-dom";

import { getCurrentIdentity } from "../lib/auth";
import { useSessionStatus } from "../api/account";
import { canAccessWith } from "../lib/access";
import { homePathFor } from "../lib/home";
import { useT } from "../i18n";
import { StatusPage } from "./StatusPage";
import { Button, ButtonLink } from "./ui";

// The whole-page states every route shares, all drawn by
// `<StatusPage>`. <Gate> shows the first two instead of silently
// sending the person home; the route error boundary shows the third.

/** Back one step when there is somewhere to go back to. */
function BackButton() {
  const t = useT();
  const navigate = useNavigate();
  if (window.history.length <= 1) return null;
  return (
    <Button tone="secondary" onClick={() => navigate(-1)}>
      {t("status.goBack")}
    </Button>
  );
}

/** "Go to my home page", for someone signed in. */
export function HomeLink() {
  const t = useT();
  const session = useSessionStatus();
  return (
    <ButtonLink to={homePathFor(getCurrentIdentity(), session.data?.features)} tone="primary">
      {t("status.goHome")}
    </ButtonLink>
  );
}

/** A signed-in person opened a page their access doesn't include
 *  (a bookmark, a shared link, a typed URL). */
export function NoAccessPage() {
  const t = useT();
  return (
    <StatusPage
      code="403"
      title={t("status.noAccessTitle")}
      body={t("status.noAccessBody")}
      actions={(
        <>
          <HomeLink />
          <BackButton />
        </>
      )}
    />
  );
}

/** A platform login (superadmin, staff) opened one store's page —
 *  there is no store to show until they sign in as one. */
export function StorePageForPlatform() {
  const t = useT();
  const identity = getCurrentIdentity();
  const stores = "/superadmin/stores";
  const canOpenStores = canAccessWith(identity, stores);
  return (
    <StatusPage
      code={t("status.storePageCode")}
      title={t("status.storePageTitle")}
      body={t(canOpenStores ? "status.storePageBody" : "status.storePageBodyStaff")}
      actions={(
        <>
          {canOpenStores ? (
            <ButtonLink to={stores} tone="primary">{t("status.openStores")}</ButtonLink>
          ) : (
            <HomeLink />
          )}
          <BackButton />
        </>
      )}
    />
  );
}

/** A page threw while drawing. Try again re-renders it; Reload
 *  fetches the app afresh (an old tab after a deploy). */
export function CrashPage({ onRetry }: { onRetry: () => void }) {
  const t = useT();
  return (
    <StatusPage
      code="500"
      tone="error"
      title={t("status.crashTitle")}
      body={t("status.crashBody")}
      actions={(
        <>
          <Button tone="primary" onClick={onRetry}>{t("common.retry")}</Button>
          <Button tone="secondary" onClick={() => window.location.reload()}>
            {t("status.reload")}
          </Button>
        </>
      )}
    />
  );
}
