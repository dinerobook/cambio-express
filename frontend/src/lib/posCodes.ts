// A department's register numbers, as a person types them in one box:
// "4, 104". Setup → Departments (the form) and "Import default
// departments" read them the same way.

const POS_CODE = /^[0-9A-Za-z]{1,20}$/;

/** "4, 104" → ["4", "104"]; commas or spaces separate, blanks drop. */
export function parsePosCodes(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[\s,]+/)) {
    const code = part.trim();
    if (code && !out.includes(code)) out.push(code);
  }
  return out;
}

/** The first of them that is no register number ("4-A"). */
export function badPosCode(codes: string[]): string | undefined {
  return codes.find((c) => !POS_CODE.test(c));
}
