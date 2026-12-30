# Dashboard and Reports — one for everybody: every case, and its test

The owner, 2026-12-30: "jis k pass role k ander permission hongi usko
dikhenga. aur mein ne subka dashboard same karwaya tha isi waja se k
permission hongi role k ander toh dikhega warna nhi". So there is one
Dashboard and one Reports menu. A card or a page is there for whoever
holds its box, and its name on the Roles page is the only thing that
decides: not the role's name, and not which other box the person has.

`tests/Modules/Dashboard/test_scenarios_table.py` fails when a test
named here is gone.

## The cards, their boxes and their module

"Numbers" is the box "Dashboard: the store's numbers"
(`dashboard_overview`), "my day" is "Dashboard: my day" (`dashboard`).
Either opens the page. The areas nearly every Employee holds to do
their work (Daily book, transfers, the time clock) say two things here,
today's work and the store's totals, so the totals ask "numbers" too:
giving someone transfers to type never gives them the month's money.

| Card | Shown with | Store has |
|---|---|---|
| Monthly P&L (first) | `monthly` View | Money services |
| Retail P&L (beside it; first at a store without money services) | `retail_pl` View | Day close |
| Sales today, yesterday, this month, 14 days, by hour, By period, Top departments, Latest receipts | numbers + `day_close` View | Day close |
| Store sales on the last day | `day_close` View, for someone without numbers | Day close |
| Receipts, Total rung, Voided transactions, Refunds, Fuel | `day_close` View | Day close |
| Purchases, and its column of By period | `purchases` View | Price book |
| Clocked in now, and who | numbers + `time_clock` View | – |
| Bank accounts | `bank_sync` View | Bank sync |
| Total transfers, by company, Recent transfers, its column of By period | numbers + `transfers` View | Money services |
| Today's transfers, the count | `transfers` View | Money services |
| Today's transfers, the list and its totals | my day + `transfers` View | Money services |
| Unreconciled ACH, Recent ACH batches | `batches` View | Money services |
| Today's MSB daily book | numbers + `daily_book` View | Money services |

`CARDS` in `tests/Modules/Dashboard/test_one_dashboard.py` is this
table; a new card joins both.

## Who sees what on the Dashboard

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | Someone with one box only, each box in turn, at a store with everything | exactly the cards of that box, and no figure of another | `test_each_box_shows_its_own_cards` |
| 2 | Someone with every box but one, each in turn | everything but that box's cards | `test_each_box_taken_away_takes_its_cards` |
| 3 | The same boxes on an Admin's login and on an Employee's | the same page | `test_the_same_boxes_are_the_same_page_whatever_the_role` |
| 4 | An Admin, nothing changed on their role | every card; nothing they had is gone, and today's transfers are listed at the bottom too | `test_an_admin_sees_every_card` |
| 5 | An Employee, nothing changed on their role | today's work: the day's store sales, the register, today's transfers. No total of the store | `test_an_employee_keeps_todays_work_only` |
| 6 | An Employee given the Monthly P&L | its card is on their Dashboard (before: Admins only) | `test_whoever_holds_the_pl_gets_the_tile` |
| 7 | The Monthly P&L taken from someone, Admin or not | the card is gone at once, and its figures never leave the server | `test_admin_whose_access_removes_the_pl_gets_no_tile`, `test_revoking_the_pl_takes_the_tile_away_live` |
| 8 | Neither Dashboard box (an Accountant) | no Dashboard: refused, and they land on the first page of their own menu | `test_an_accountant_has_no_dashboard`, `Gate: lands someone with no dashboard, %s, on their first page` |
| 9 | A Dashboard box and no card's box | "Nothing to show yet", never a row of false zeros | `Dashboard.one: says so when none of the cards are theirs` |
| 10 | Numbers, but not transfers (or batches, or the MSB daily book) | no "0 transfers", no "All clear", no "Pending": those cards are not there (before: false zeros) | `Dashboard.one: shows no zero for a card that is not theirs` |
| 11 | ACH batches without transfers | the batches cards (before: hidden with transfers) | `test_each_box_shows_its_own_cards` |
| 12 | A box that opens a card's figure but not the page its link leads to | the card, without the link | `Dashboard.plTile: hides links the person cannot open` |

## The store's modules

| # | What happens | What is right | Test |
|---|---|---|---|
| 13 | A Retail store, no money services | no money services card, the Monthly P&L's too, for anyone, whatever boxes they hold | `test_a_module_off_takes_its_cards_from_everyone` |
| 14 | A money services store, no Retail | no sales, register, purchases or Retail P&L card | `test_a_module_off_takes_its_cards_from_everyone` |
| 14a | A store with both | both P&L cards, each by its own box and with its own money; what waits in Reconcile is on the first one there | `test_both_businesses_have_both_cards` |
| 15 | Money services switched off, on, off again | its cards go, come back as they were, go | `test_switching_money_services_off_and_on` |
| 16 | Bank sync switched off | no bank accounts card, also for someone who still holds its box | `test_no_bank_card_with_bank_sync_off` |
| 17 | A brand-new store, nothing typed or sent, no timezone | the page opens: a P&L card that says "Nothing entered yet", no crash | `test_a_brand_new_store_opens` |
| 18 | A page left open over the deploy, then its Dashboard opened | the old page gets the answer it knows, an empty list or 0 where today's page gets null: a null crashed it for a login without one of the boxes (goes in the next release) | `test_a_page_opened_before_the_deploy_still_works` |
| 18a | Today's page and an older server (a deploy half done, or a revert) | the cards that server sends, and no crash | `dashboard: reads a server from before the one Dashboard` |

## Reports in the sidebar

| # | What happens | What is right | Test |
|---|---|---|---|
| 19 | An Admin of a money services store | Reports: Monthly P&L, Data export, Audit log (before: no Reports menu) | `navConfig: Reports is there for whoever holds its pages' boxes, the Admin too` |
| 20 | Someone with `monthly` View only, or `reports` View only | Monthly P&L only; Data export and Audit log only | `navConfig: Reports is there for whoever holds its pages' boxes, the Admin too` |
| 21 | Neither box | no Reports menu | `navConfig: Reports is there for whoever holds its pages' boxes, the Admin too` |
| 22 | A Retail store, no money services | no Monthly P&L in Reports: its profit is Retail → Retail P&L. The other two stay | `navConfig: the Monthly P&L goes and comes back with money services` |
| 23 | Money services switched on there | Monthly P&L is back, beside the Retail P&L | `navConfig: the Monthly P&L goes and comes back with money services` |
| 24 | A leftover `accountant` login | its fixed pages: no Audit log | `accountant: shows MSB reports, Reports (with the P&L and tax pack) and Account only` |
| 25 | The trail above the three pages | "Reports / Audit log": where the menu has them, no longer under MSB reports | `PageCrumbs: names the Reports pages under Reports` |

Left as it was: the MSB reports page still lists Monthly P&L, Audit log
and Data export too.
