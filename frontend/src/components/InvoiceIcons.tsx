import type { ReactNode } from "react";

// The small pictures beside the words on a purchase invoice: how it was
// paid, what came in and what went back, by scanner or by hand. Always
// next to their word, never instead of it.

function Icon({ size = 18, children }: { size?: number; children: ReactNode }) {
  return (
    <svg
      width={size} height={size} viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true" focusable="false"
      style={{ flex: "none" }}
    >
      {children}
    </svg>
  );
}

export const NotPaidIcon = () => (
  <Icon><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></Icon>
);
export const CashIcon = () => (
  <Icon><rect x="2" y="6" width="20" height="12" rx="2" /><circle cx="12" cy="12" r="3" /></Icon>
);
export const CheckIcon = () => (
  <Icon><rect x="2" y="5" width="20" height="14" rx="2" /><path d="M6 14h6M15 14h3M6 10h12" /></Icon>
);
export const BankIcon = () => (
  <Icon><path d="M3 10 12 4l9 6M5 10v8m5-8v8m4-8v8m5-8v8M3 20h18" /></Icon>
);
export const ReceivedIcon = () => (
  <Icon><path d="M12 3v12m0 0-5-5m5 5 5-5M4 21h16" /></Icon>
);
export const SentBackIcon = () => (
  <Icon><path d="M12 16V4m0 0L7 9m5-5 5 5M4 21h16" /></Icon>
);
export const PencilIcon = () => (
  <Icon size={22}><path d="M4 20h4L19 9l-4-4L4 16v4zM13 7l4 4" /></Icon>
);
export const BarcodeIcon = () => (
  <Icon size={22}><path d="M4 5v14M8 5v14M11 5v14M15 5v14M18 5v14M21 5v14" /></Icon>
);
