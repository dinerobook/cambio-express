# BankSync — read before editing

Loaded automatically when Claude reads a file in this module. The full
rules (the three category families, booking, rules, the removed rule
templates, matching, audit) are in `INVARIANTS.md`, imported below. SPA files that
count as BankSync files: `frontend/src/api/bankSync.ts`,
`routes/BankTransactions.tsx`, `routes/BankRules.tsx`,
`routes/BankMatching.tsx`, `components/BankRuleForm.tsx`.

- **Adding a bank-fed P&L line** = one `BANK_PL_CATEGORIES` row whose
  column is in `EDITABLE_MONTHLY_FIELDS`, `INCOME_FIELDS` /
  `EXPENSE_FIELDS` and `MONTHLY_LINE_DEFAULTS`. Nothing else to wire.
  `taxable_sales` / `non_taxable` are deliberately NOT bank-taggable —
  the register close already books the day's sales.
- **Built-in rules** (platform-managed bank charges) belong to a
  bank: `MSB_BANKS` in `Services/msb_banks.py`, the bank the store
  picked in Store settings → Money services (`Store.msb_bank`; owner,
  2026-12-14). Each bank says how many accounts to connect, its
  `BankRule`s (description substring, any account or the MSB account,
  target) and its fixed charge tags. A store with no bank picked gets
  `LEGACY_BANK` (Nizari's rules and the ••0210 / ••0230 tags), exactly
  what every store had before, so live stores see no change until they
  pick. `BUILTIN_BANK_RULES` (`Services/builtin_rules.py`) is that
  legacy list as `("DESCRIPTION SUBSTRING", "ACCOUNT_LAST4_OR_BLANK",
  "TARGET_KIND")`. A rule limited to the MSB account fires on
  `Store.msb_bank_account_id` once picked, else on its `legacy_last4`
  (example: Nizari Progressive's `REMOTE DEPOSIT FEE` on ••0230).
  Matched case-insensitively, never on amount. They fire AFTER
  operator rules, only on still-uncategorised rows, and NEVER book a
  daily-book line. Another bank's fixed charge tags leave the tag
  picker unless the store already used them. Every new rule needs a
  positive and a negative (wrong account / wrong bank) matcher test in
  `tests/Modules/BankSync/test_builtin_rules_service.py` or
  `tests/Modules/Admin/test_money_services_bank.py`.

@INVARIANTS.md
