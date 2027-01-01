import { Navigate, useParams } from "react-router-dom";

import { useSessionStatus } from "../api/account";
import {
  boInBoxKindLabel, devBoInBoxRawUrl, devFileSize, useDevBoInBoxFile,
} from "../api/developer";
import { PageCrumbs } from "../components/PageCrumbs";
import { PageState } from "../components/PageState";
import { XmlLines } from "../components/XmlLines";
import {
  Alert, ButtonLink, Card, CopyButton, ErrorState, KpiCard, KpiGrid,
  PageHeader, PageShell, Section, tokens,
} from "../components/ui";
import { homePathFor } from "../lib/home";
import { getCurrentIdentity } from "../lib/auth";
import { formatTimestamp } from "../lib/datetime";
import { fmtNumber } from "../lib/formatters";
import { t, useT } from "../i18n";

// /app/developer/files/boinbox/:id — one file a back office wrote for
// this store's Passport, as it was written. Same gate as the list.

export default function DeveloperBoInBoxFile() {
  useT(); // re-render on a language switch
  const fileId = Number(useParams().id);
  const identity = getCurrentIdentity();
  const session = useSessionStatus();
  const impersonating = !!session.data?.impersonation;
  const query = useDevBoInBoxFile(Number.isFinite(fileId) ? fileId : null, impersonating);

  const back = [{ label: t("dev.tab.inbox"), to: "/developer/files/boinbox" }];

  if (session.data && !impersonating) {
    return <Navigate to={homePathFor(identity, session.data.features)} replace />;
  }
  if (!session.data || query.isLoading) {
    return (
      <PageState
        maxWidth="76rem" via={back} current={t("dev.colFile")} title={t("dev.colFile")}
      />
    );
  }
  if (query.isError || !query.data) {
    return (
      <PageState
        maxWidth="76rem" via={back} current={t("dev.colFile")} title={t("dev.colFile")}
      >
        <ErrorState
          message={t("dev.loadFileFailed")}
          onRetry={() => { void query.refetch(); }}
        />
      </PageState>
    );
  }

  const detail = query.data;
  const file = detail.file;
  return (
    <PageShell maxWidth="76rem">
      <PageCrumbs via={back} current={file.filename} />
      <PageHeader
        title={<span style={{ fontFamily: tokens.fontMono }}>{file.filename}</span>}
        subtitle={t("dev.subtitle", { store: detail.store_name, id: detail.store_id })}
        actions={(
          <>
            <CopyButton text={detail.xml} label={t("dev.copyXml")} />
            <ButtonLink
              href={devBoInBoxRawUrl(file.id)} target="_blank" rel="noopener noreferrer"
            >
              {t("dev.openText")}
            </ButtonLink>
            <ButtonLink href={devBoInBoxRawUrl(file.id, true)} download={file.filename}>
              {t("dev.download")}
            </ButtonLink>
          </>
        )}
      />
      <Alert tone="info">{t("dev.in.note")}</Alert>
      <KpiGrid>
        <KpiCard label={t("dev.fileType")} value={boInBoxKindLabel(file.kind)} />
        <KpiCard label={t("dev.fileReceived")} value={formatTimestamp(file.received_at)} />
        <KpiCard label={t("dev.fileSize")} value={devFileSize(detail.size_bytes)} />
        <KpiCard
          label={t("dev.fileLines")}
          value={fmtNumber(detail.line_count)}
          sub={t("dev.encodingValue", { encoding: detail.encoding })}
        />
      </KpiGrid>
      {detail.truncated && <Alert tone="warning">{t("dev.truncated")}</Alert>}
      <Section title={t("dev.in.xmlTitle")}>
        <Card>
          <XmlLines text={detail.xml} />
        </Card>
      </Section>
    </PageShell>
  );
}
