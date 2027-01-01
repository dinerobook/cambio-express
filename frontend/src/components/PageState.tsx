import type { ComponentProps, ReactNode } from "react";

import { PageCrumbs } from "./PageCrumbs";
import { PageHeader, PageShell, PageSkeleton } from "./ui";

/** A page that has nothing of its own to show yet: it is loading, it
 *  could not load, or this login or this link cannot open it. It keeps
 *  the trail, the way back, the title and the width the page itself
 *  has, so nothing jumps when the page arrives and nobody is stuck on
 *  a red box (UI-STANDARDS §7b "Loading and failing").
 *
 *  No children is the grey outline of a loading page; otherwise pass
 *  the kit's `<ErrorState>`, `<EmptyState>` or `<Empty>`. The other
 *  props are `<PageCrumbs>`'s, the same as on the page itself. */
export function PageState({
  title, maxWidth, gap, children, ...crumbs
}: {
  title: ReactNode;
  children?: ReactNode;
} & Pick<ComponentProps<typeof PageShell>, "maxWidth" | "gap">
  & ComponentProps<typeof PageCrumbs>) {
  return (
    <PageShell maxWidth={maxWidth} gap={gap}>
      <PageCrumbs {...crumbs} />
      <PageHeader title={title} />
      {children ?? <PageSkeleton header={false} />}
    </PageShell>
  );
}
