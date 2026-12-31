/** The one cross: takes away, closes, or says "wrong". Beside a word, or
 *  on a button that says its word to a screen reader. */
export function CrossIcon({ size = 14, strokeWidth = 2 }: {
  size?: number;
  strokeWidth?: number;
}) {
  return (
    <svg
      width={size} height={size} viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true" focusable="false"
      style={{ flex: "none" }}
    >
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </svg>
  );
}
