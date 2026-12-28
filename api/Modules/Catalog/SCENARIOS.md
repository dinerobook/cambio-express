# Products and vendor invoices: every scenario, and the test that holds it

> `tests/Modules/Catalog/test_scenarios_table.py` fails when a test named
> here is gone. **Changing Purchases, the price book, cost or stock: find
> your rows first.** A case that is not here is written here, with what is
> right, before its code. The rules themselves are in `CLAUDE.md` beside
> this file. (Owner, 2026-12-27: "testing mein har possible scenario check
> ho".)

**How a new case is found.** Walk this list for every change; one that
does not apply is left out on purpose, not forgotten:

1. **Who**: a new store with nothing in it, one with months behind it, a
   person without the box, another store, two people at once.
2. **What the paper is**: usual, nothing to pay, a credit, a fee only,
   one delivery on two papers, half a case, a very long one, typed twice.
3. **What the code is**: scanned, typed as printed, short, on the box,
   the store's own, nobody's, somebody else's, one of a deleted item.
4. **When**: dated before, on and after the day of a count; an old year,
   a wrong year, ahead; before Verify, after it, after Undo.
5. **What happens in between**: the item renamed, recoded, priced,
   deleted, added again, linked as a carton, sold, counted; the vendor or
   the department deleted; somebody else saved it.
6. **After the first save**: saved again as it was, corrected, undone,
   deleted, paid, not paid after all, pressed twice.
7. **The sums**: shelf = last count + came − sold; cost of goods = the
   verified papers; owed = what is not paid. Counted by hand, not by the
   code under test: a test that asks the app whose shelf something is on
   agrees with every mistake in it.
8. **Every button in its two or three ways**: one save or two, in this
   order or the other, by the person who may and the one who may not.

Written `File: title`, a test is a page test (`File.test.tsx`).

## The code
| What happens | What is right | Test |
|---|---|---|
| Typed as the paper prints it: dashes, blanks, no check digit | It is that item | `test_a_code_typed_as_the_paper_prints_it_is_that_item` |
| A new item is made from a printed code | It gets the code the register sells | `test_an_item_made_from_a_printed_code_is_what_the_register_sells` |
| As long as there is room for | Kept; one longer is refused | `test_the_longest_code_there_is_room_for` |
| The store made the code up, with a dash | It keeps the dash | `test_a_code_the_store_made_keeps_its_dash` |
| Search in the price book, Stock, Purchases | Finds it however it is typed, halfway too | `test_the_price_book_and_the_stock_find_a_code_however_it_is_typed` `test_a_store_code_with_a_dash_is_not_the_one_without` `test_a_percent_sign_in_a_search_is_a_percent_sign` |
| The same in Transactions and Item movement | The sale is found, however the register wrote the code | `test_a_sale_is_found_however_its_code_is_typed` |
| The short 8 digits of a can | Is the item of its 12 digits | `test_a_short_barcode_becomes_the_item_the_register_sells` `test_the_short_barcode_and_its_twelve_digits_are_one_item` |
| 8 digits the store made itself | Stay as they are | `test_a_code_the_store_made_is_kept_as_it_is_sold` `test_a_code_the_store_made_is_no_short_barcode` |
| The barcode on the box is scanned | A case of what is in it | `test_a_box_says_what_is_in_it` `test_scanning_a_box_finds_what_is_in_it` `PurchaseInvoiceForm: is a case of what is in it, also of one bought by the piece so far` `invoiceLines: a box of one bought by the piece never costs what one piece does` |
| An item bought by the piece so far: its box, then a loose one of it, or the other way round, also saved and opened in between | One case and one piece, on two lines. (An item bought by the case, or never yet: each scan is a case) | `invoiceLines: in whatever order they are scanned, a loose one is no case` `invoiceLines: where a person said it is by the case, the next one is a case` `PurchaseInvoiceForm: saved and opened again, a loose piece is still no case` `test_a_line_remembers_that_its_box_was_scanned` |
| The same, and nobody sells the item yet | The new item has its own barcode, not the box's | `PurchaseInvoiceForm: nobody sells it yet: the new item has its own barcode, not the box's` |
| Its box is on the invoice, then it is added to the price book, then a loose one is scanned | The box stays a case of it, the loose one a piece | `invoiceLines: a box scanned before its item was in the price book stays a box` |
| The box is sold under its own barcode | It is that item | `test_a_box_sold_under_its_own_barcode_is_that_item` |
| A box barcode at a count, in a category, on the item page | Changes nothing, and says why | `CountStock: a box's own barcode counts nothing` `ItemListPage: a box's own barcode puts nothing in, and offers no new item` `ItemPage: a box's own barcode is not the item's, unless a person saves it` |
| Two barcodes that share 11 digits | Stay two items | `test_two_barcodes_with_the_same_11_digits_stay_two_items` |
| One barcode, written two ways | One item, never two | `test_one_barcode_is_one_item_however_it_is_typed` `test_two_items_of_one_barcode_each_keep_their_own_sales` |
| A code of zeros | One item, once | `test_a_code_of_zeros_is_an_item_once` |

## Scanning and typing
| What happens | What is right | Test |
|---|---|---|
| The same item scanned twice | Two, the last one scanned on top | `invoiceLines: scanned again counts one more and comes back on top` |
| An unknown code scanned twice | One new item, two of it | `PurchaseInvoiceForm: a code nobody sells yet is a line at once, twice is two` |
| No scanner | A part of the name finds it | `PurchaseInvoiceForm: finds an item by a part of its name and takes the first with Enter` |
| Scanned while the cursor is in a cost or on a button | Counts, and changes no box | `PurchaseInvoiceForm: takes a scan while the cursor is in a cost, and leaves the cost alone` `PurchaseInvoiceForm: takes a scan while the cursor is on a button` |
| A number typed while the cursor is on a button | Goes into the scan box; a letter does not, nor a number on the vendor picker that has such a vendor | `PurchaseInvoiceForm: a number typed on a button is typed here; a letter, or a vendor's name, is not` |
| Tab or Enter to a cost that has one, another typed | The new one alone: 30 on 20.40 is 30, never 20.430 | `MoneyInput: what is typed after Tab takes the place of %s` `PurchaseInvoiceForm: Enter goes on to the next box, then back to the scan box` |
| Scanned while a popup asks something | Answers nothing; the item goes on | `PurchaseInvoiceForm: answers none: the item goes on, and nothing is verified` |
| Scanned faster than the answers come | In the order scanned | `PurchaseInvoiceForm: puts them on in the order they were scanned, however slow the first is` |
| The internet drops for a scan | The scan waits; nothing is saved without it | `PurchaseInvoiceForm: loses no scan whose lookup failed` `PurchaseInvoiceForm: does not save while a scan is on its way` |
| The scanner stops inside a code | One whole barcode | `PurchaseInvoiceForm: a scanner that stops in the middle still scans one whole barcode` `useScanner: a stop after %i digits does not cut a code in half` |
| A barcode lands in a price, cost or count box | Refused as a number | `PurchaseInvoiceForm: a barcode is no price` `CountStock: refuses a barcode in a count box` |
| Leaving with typed work, also a scan not yet on | Asks first | `PurchaseInvoiceForm: asks before typed work is left, also a scan not yet on it` |
| A line taken off by mistake | Undo puts it back where it was | `PurchaseInvoiceForm: removes a line, and Undo puts it back where it was` |

## What a paper holds
| What happens | What is right | Test |
|---|---|---|
| Bought by the case, or each | Pieces and the cost of one follow | `test_two_cases_and_a_free_one` `test_bought_by_the_piece_leaves_the_case_alone` |
| Half a case | Half its pieces, the same cost | `test_half_a_case` |
| A free case beside a paid one | The cost is shared over both | `test_two_cases_and_a_free_one` |
| A vendor's discount | Only in the cost; no box for it | `test_a_case_with_no_discount_says_none` `test_invoice_line_total_keyed_amount_wins_and_unlinked_cost_skipped` |
| The total of a line does not divide evenly | Keeps its cents | `invoiceLines: a total from the paper that does not divide keeps its cents` |
| Another size of case than last time | That is the size now; the old invoice keeps its own | `test_another_size_of_case_next_time` |
| No size of the case known | Save keeps it, Verify asks | `test_verify_asks_how_many_are_in_a_case_and_save_does_not` |
| A delivery fee, a split-case fee | A charge: in the cost of goods, in no item's cost | `PurchaseInvoiceForm: writes a delivery or a deposit as a charge` `test_a_deposit_charged_and_given_back_is_in_no_cost` |
| A deposit charged, or given back | The same, with its sign | `test_a_deposit_charged_and_given_back_is_in_no_cost` |
| Goods sent back on the same paper | A line of its own, off the total and off the shelf | `PurchaseInvoiceForm: puts goods sent back on a line of their own, off the total` `test_goods_sent_back_and_free_goods_change_no_cost` |
| Everything went back, printed without a minus | The total and the tax are minus all the same | `invoiceLines: reads a credit memo printed without its minus` `PurchaseInvoiceForm: printed without a minus anywhere still takes all of it off` |
| "Sent back" was left on, and the whole delivery is scanned under it | Verify asks if all of it went back, though the total matches; "No, it came in" turns every line, the tax and the total | `PurchaseInvoiceForm: the switch was left on Sent back for a delivery: one press turns all of it` `PurchaseInvoiceForm: saved first, verified by somebody else: asked, and its minuses turn too` `PurchaseInvoiceForm: verified as one before: not asked again` |
| Goods went back, with a fee for taking them back | Still a credit | `invoiceLines: is one with a fee for taking the goods back on it` |
| Goods sent back are scanned first, saved, the rest scanned later | No credit: tax and total are plus, as typed; a minus the paper has stays | `PurchaseInvoiceForm: is not made of a paper whose goods sent back were scanned first` `PurchaseInvoiceForm: no total typed, and the goods that came are scanned after: no credit` `PurchaseInvoiceForm: a minus from the paper stays when the goods that came are scanned` |
| A credit memo is opened again, a note or a cost is typed, plain Save | Still a credit memo, never a bill to pay | `PurchaseInvoiceForm: a note leaves its money as it was saved: %s` `PurchaseInvoiceForm: one more cost typed on it does not make it a bill` |
| Not all that went back is scanned yet | "$20.40 is missing", with the case it may be | `PurchaseInvoiceForm: goods sent back that are not scanned yet are missing` `invoiceLines: goods sent back that nobody scanned yet are missing, not too much` |
| A credit with no goods | Money only: no shelf, no cost | `test_a_credit_without_goods_moves_nothing` |
| The vendor owes the store | Said so, and no part of what is owed | `PurchaseInvoices: a vendor who owes the store pays it, and is no part of what the store owes` |
| Saved before any cost or total was typed | "No total yet", with its due date | `PurchaseInvoices: saved before its costs were typed: what is owed is not known yet` |
| Free goods only, $0 | "Nothing to pay", owed by nobody | `test_a_paper_that_comes_to_nothing_is_owed_by_nobody` `PurchaseInvoices: free goods only: nothing to pay, and no due date` |
| One delivery on two papers | Two invoices that add up | `test_one_delivery_on_two_papers_adds_up` |
| Only the paper's total typed, no items | Saved | `PurchaseInvoiceForm: keeps an invoice with only the paper's total` |
| A very long paper | 1,000 lines are one invoice; more is said, never cut | `test_a_thousand_lines_are_one_invoice` `test_the_page_and_the_server_know_the_same_most_lines` `PurchaseInvoiceForm: says how many lines one holds, and saves nothing cut off` |
| Figures no column holds, letters, NaN | Refused with a sentence | `test_money_past_what_the_database_holds_is_refused` `test_a_number_no_column_holds_is_refused` `test_the_most_a_line_may_be_is_saved` |

## Its number, its date, its total
| What happens | What is right | Test |
|---|---|---|
| The very same number of a vendor again | Refused, whatever is answered | `test_the_very_same_number_is_refused_whatever_is_answered` `test_the_same_number_in_other_letters_is_the_same_bill` |
| Typed another way ("INV-12", "12", "Bill 12", "INV-A12" and "A12") | "Is it the same paper?" | `test_a_number_typed_another_way_is_asked_about` `test_a_number_with_letters_typed_another_way_is_asked_about` |
| Only much like it ("INV-13", "CR-12", "NOVA-7" and "VA-7") | Another paper, nothing asked | `test_another_number_is_another_paper` `test_the_letters_of_a_number_are_its_own` |
| Another number, the same day and total | Asked too | `test_the_same_day_and_total_under_another_number_is_asked_about` |
| Nothing is answered yet | Nothing is made or verified | `test_the_question_verifies_and_makes_nothing` `PurchaseInvoiceForm: closed, nothing is saved and all of it is still there` |
| "Same paper, open it" / "No, save this one too" | Opens that one / saves with every answer kept | `PurchaseInvoiceForm: shows the one there is, and opens it` `PurchaseInvoiceForm: goes back to the list with who may not open it` `PurchaseInvoiceForm: another one is saved, as it was pressed, with every answer kept` |
| A correction | Asked only about what it changes | `test_a_correction_is_asked_only_about_what_it_changes` |
| Its paper deleted, the number typed again | Free again | `test_a_number_is_free_again_once_its_paper_is_deleted` |
| A year that cannot be (1999, 2062) | Refused at its box | `test_a_year_that_cannot_be_is_refused` `PurchaseInvoiceForm: a due date and a payment day are held to the same` |
| More than half a year old, or ahead | Saved; Verify asks once | `test_an_old_paper_and_one_dated_ahead_are_saved` `PurchaseInvoiceForm: only Verify asks, and the total is asked about after it` |
| It does not add up to the paper | Says by how much and which line it may be; Verify asks | `PurchaseInvoiceForm: says what the difference is, and changes it` `PurchaseInvoiceForm: asks before it verifies one that does not add up` |
| Nobody typed the paper's total | Verify asks if the paper says the same | `PurchaseInvoiceForm: nothing is compared with a paper whose total nobody typed: asked too` `PurchaseInvoiceForm: the paper's answer outlives the questions after it` |

## Save, Verify, Undo
| What happens | What is right | Test |
|---|---|---|
| Saved, not verified | Owed; in no stock, cost or profit | `test_nothing_counts_before_verify_and_everything_at_once_after` `test_an_invoice_counts_once_it_is_verified` |
| Verified | Stock, cost and profit at once; twice is once | `test_nothing_counts_before_verify_and_everything_at_once_after` `PurchaseInvoiceForm: a double click saves once` |
| Undo | As if it never was, the case too | `test_undo_takes_all_of_it_back` `test_undo_takes_a_wrong_case_back_too` |
| A verified one is changed | To be verified again; its old figures are out | `test_a_changed_invoice_is_to_be_verified_again` `test_changed_and_verified_in_one_save` |
| Two lines are corrected and the total stays | To be verified again all the same | `test_a_line_changed_so_that_the_total_stays_is_another_paper` |
| A charge turns out to be for something else | To be verified again, the money the same | `test_a_charge_that_is_for_something_else_is_another_paper` |
| Saved again as it was, or its lines in another order | Still verified | `test_the_order_of_the_lines_is_the_same_paper` |
| How it was paid changes | Still verified | `test_how_it_was_paid_is_no_part_of_verify` |
| Deleted before or after Verify | All of it goes | `test_deleted_before_or_after_verify` `test_changing_and_deleting_an_invoice` |
| Two people have it open | The second is told, nothing is written over | `test_an_invoice_changed_meanwhile_is_not_written_over` `PurchaseInvoiceForm: changed by somebody else meanwhile: says so, and stays` |
| Scanned while it is being saved | Said so, not lost in silence | `PurchaseInvoiceForm: says so when something is scanned while the invoice is being saved` |

## A new item on a paper
| What happens | What is right | Test |
|---|---|---|
| Nobody sells the code yet | A line at once, an item at Verify, its price decided | `test_a_new_code_becomes_an_item_when_the_invoice_is_verified` |
| Name, price or department missing | Save keeps it; Verify says what is missing | `PurchaseInvoiceForm: Save keeps them as they are; Verify asks for what is missing` `test_a_price_of_nothing_and_a_deleted_department_are_unfinished` |
| The register sold it already | Its name and price are filled in | `test_the_registers_words_for_a_code_the_price_book_does_not_have` |
| It is a bag or a cup nobody sells | A charge, until Undo | `PurchaseInvoiceForm: is not an item we sell: a charge, until Undo` |
| Somebody adds it to the price book meanwhile | The line is that item's | `test_an_item_made_elsewhere_meanwhile` `test_a_new_code_that_became_an_item_is_not_new_when_it_is_read` |
| Twice on the paper, spelled two ways, one sent back | One item | `test_one_item_from_two_spellings_received_and_sent_back` `test_two_lines_of_one_new_item_never_stop_verify` |
| Three hundred new codes | Looked up as fast as one | `test_three_hundred_codes_are_looked_up_as_fast_as_one` |

## The item changes while its paper waits, or after
| What happens | What is right | Test |
|---|---|---|
| Renamed, recoded, priced | Still that item | `test_an_item_is_renamed_recoded_and_repriced_while_its_paper_waits` |
| Its cost typed by hand meanwhile | Older than the invoice verified after it | `test_a_cost_typed_between_save_and_verify_is_older` |
| Deleted before Verify | Its goods are not lost: a new item again | `test_goods_of_an_item_deleted_before_verify_are_not_lost` `test_a_deleted_item_without_a_department_is_finished_first` |
| Deleted while the invoice is open on a page | The same; what is missing has no box there, so it says to remove the line and scan it again | `test_an_invoice_open_on_the_page_while_its_item_is_deleted` `test_the_page_that_still_shows_a_deleted_item_says_what_to_do` |
| Deleted, with hundreds of others on the same papers | As fast as any other | `test_deleting_an_item_reads_its_own_lines_only` |
| Deleted, and the paper only sent it back | Stays deleted | `test_what_only_went_back_brings_no_deleted_item_back` |
| A carton deleted after Verify, then the date of its paper corrected | Its goods stay on the single's shelf; counted on the new date, it is asked | `test_a_deleted_cartons_goods_are_asked_about_on_another_date` |
| A carton linked, taken off or moved after Verify, then the date corrected, in one save or two | Its goods stay on the shelf they went on | `test_a_date_corrected_moves_no_goods_to_another_shelf` |
| Deleted after Verify | Stays deleted; the past stays | `test_an_item_deleted_after_verify_stays_deleted` `test_verify_undone_after_its_item_was_deleted` |
| Added again after it was deleted | As new: no old cost, price or stock | `test_an_item_added_again_as_it_was_is_new_all_the_same` `test_a_deleted_item_an_invoice_brings_back_has_no_old_figure` |
| It comes back dearer, its price typed beside the new cost | Decided: not under Prices to check | `test_the_price_typed_on_the_paper_is_decided_whatever_it_cost_before` |
| It became a carton before Verify | Its goods go on the single's shelf | `test_an_item_that_became_a_carton_before_verify` |
| Its vendor was deleted | Its goods and its money still count | `test_a_vendor_deleted_while_its_paper_waits` `test_a_deleted_vendor_keeps_its_invoices` |
| Its department was deleted | A new item is asked for one | `test_a_price_of_nothing_and_a_deleted_department_are_unfinished` |

## Stock
| What happens | What is right | Test |
|---|---|---|
| Nobody counted yet | No stock is shown, never a guess | `test_a_new_store_has_no_stock_until_somebody_counts` |
| Sold after the count | Comes off once, by the minute | `test_every_sale_after_the_count_comes_off_once` |
| Voids, fuel, training, a transaction left open | No sale | `test_what_is_not_a_sale` |
| The invoice is of the day of the count | Asked once: before or after? Each item keeps its answer | `test_an_invoice_of_the_day_of_the_count_asks_once` `test_each_item_keeps_its_own_answer` |
| Counted between Save and Verify | Nothing counts twice | `test_counted_between_save_and_verify` |
| Dated ahead | On the shelf on its day | `test_an_invoice_dated_ahead_waits_for_its_day` |
| Sold before its invoice is verified | Minus until then, right after | `test_sold_before_the_invoice_is_verified` |
| A customer brings it back | One more; its cost is that day's | `test_brought_back_by_a_customer_after_the_cost_went_up` |
| A new scan code, alone or with a new single in the same save | The shelf stays | `test_a_new_scan_code_keeps_the_stock` `test_a_new_scan_code_and_a_new_single_in_one_save` |
| Down to its number | Low at the number, not under it | `test_low_is_at_the_number_not_under_it` |
| No timezone set | Asked before the first count | `test_the_timezone_comes_before_the_first_count` `test_a_new_store_with_no_timezone` |

## A carton and its single
| What happens | What is right | Test |
|---|---|---|
| Both are sold | One shelf, counted in singles | `test_a_carton_takes_its_singles` |
| Either is bought | One cost, shared | `test_a_carton_and_its_single_share_one_cost` |
| Linked or taken off | No shelf and no past cost moves | `test_linking_a_carton_or_taking_it_off_keeps_the_stock` `test_a_carton_that_was_away_leaves_no_trace` |
| How many it holds was typed wrong | Corrected everywhere, for what came and what sold on this shelf; not for what it sold before it was linked | `test_how_many_a_carton_holds_was_typed_wrong` `test_a_wrong_number_in_a_carton_is_corrected_for_what_sold_off_its_shelf` |
| The invoice is deleted after it was linked or taken off | Comes off the shelf it went on | `test_an_invoice_deleted_after_its_carton_was_linked_or_taken_off` |
| Its cost was kept from a shared invoice that is deleted since, another one of the same day is there | The newer of the two still counts; no past day moves later | `test_a_kept_cost_goes_on_after_its_invoice_is_deleted` |

## Cost, and prices to check
| What happens | What is right | Test |
|---|---|---|
| Old stock at the old cost, new stock dearer | Each day has its own cost | `test_an_invoice_changes_the_cost_of_its_items` `test_a_random_store_is_what_the_paper_says` |
| An older invoice typed late | Today's cost stays | `test_an_older_invoice_typed_late_leaves_todays_cost` |
| In whatever order they are typed | The same costs | `test_the_order_they_were_typed_in_never_matters` |
| A cost typed by hand | Stays until a newer invoice | `test_an_invoice_beats_an_older_typed_cost_and_a_typed_one_stays` |
| Bought alone, then linked, then away again, then its paper corrected | The right figure on every day, the linked ones too | `test_a_carton_bought_before_it_was_linked_and_then_its_paper_corrected` |
| An older paper of the same day verified after the two parted | Today's cost stays | `test_an_older_paper_of_the_same_day_verified_after_they_parted` |
| The cost box of a carton emptied | What was typed goes, on its single and the other cartons too | `test_the_cost_box_of_a_carton_emptied` |
| A carton taken off while another hangs on the same single, bought beside free cans or cans sent back | The other one keeps its cost on every day, also after the next invoice | `test_a_carton_taken_off_moves_no_other_carton` |
| The number of a carton is corrected on another single, or beside another carton | Only what this one brought and sold on this shelf | `test_a_number_corrected_on_another_single_moves_the_first_ones_shelf_not` `test_a_number_corrected_is_that_cartons_alone` |
| The cost box emptied, the carton taken off, then an older invoice verified | Today's cost stays; a newer one's counts | `test_a_cost_taken_away_then_parted_then_another_invoice` |
| The same, and that paper is taken back or corrected later | The older paper's cost counts from there on, never nothing | `test_a_cost_taken_away_then_parted_then_its_own_paper_taken_back` `test_a_kept_cost_that_goes_holds_up_no_older_paper` |
| The cost went up | The price does not change by itself; it is listed until decided | `test_a_cost_that_went_up_is_listed_until_decided` |
| It went up twice in a day (an invoice, then typed), and another invoice is saved | Still listed: nobody decided | `test_a_price_to_check_stays_when_another_invoice_is_saved` |
| A price group | One row, one decision | `test_a_price_group_is_one_row_and_one_decision` |
| The register sells at another price | Listed until its first sale at the new one | `test_a_price_not_yet_at_the_register_is_listed` |

## Paying
| What happens | What is right | Test |
|---|---|---|
| Not paid yet, cash, check with its number, bank | Kept, and a tab for each | `PurchaseInvoiceForm: not paid yet, until told otherwise; a check with its number` `test_invoice_list_tabs_and_a_bad_tab` |
| Cash: from the register, or other cash | Only the register's is in the Daily book already, counted once | `test_only_cash_is_from_the_register_and_only_a_check_has_a_number` `test_an_invoice_paid_from_the_register_is_counted_once` |
| One check for several papers | All or none, what went back taken off | `test_one_check_pays_several_invoices` `PurchaseInvoices: one check pays the ticked ones, what went back comes off it` |
| Two vendors at once, or one paid already | Refused | `test_what_a_payment_refuses` |
| The total was corrected while the popup was open | Refused, look again | `test_a_payment_is_of_the_total_the_person_saw` |
| Not paid after all | Owed again, no check number left | `test_an_invoice_made_open_again_is_not_paid_from_the_register` `test_how_it_was_paid_is_no_part_of_verify` |
| The bank feed has the same check | Counts once | `test_typed_and_bank_money_of_one_bill_counts_once` |

## Who
| What happens | What is right | Test |
|---|---|---|
| May enter, may not verify | Sees Save only; the bell tells who may | `test_verifying_is_a_box_of_its_own` `PurchaseInvoiceForm: without the Verify box a correction goes back to To verify` |
| May only look | No Add, no Pay, no opening | `PurchaseInvoices: a reader reads: no Add, no Pay, no opening` |
| Without the price book, or its prices | Scans only; sends no price | `PurchaseInvoiceForm: asks for a scan only, from a person who may not see the price book` `PurchaseInvoiceForm: sends a price nobody typed to nobody who cannot change prices` |
| Delete | A box of its own, off for a store | `test_delete_is_off_until_the_platform_gives_it` `PurchaseInvoices: Delete is its own box, and asks first` |
| Another store's invoice, item, vendor | Not there | `test_another_stores_invoices_are_not_there` `test_another_stores_item_and_vendor_are_not_found` |
| A brand-new store | The first step, not empty tabs | `PurchaseInvoices: an empty store is told the first step, not shown empty tabs` |
| Who did it | In the audit log | `test_the_audit_says_who_verified_and_what_waits` |
| In Spanish | Every word | `PurchaseInvoiceForm: reads in Spanish` |

## Everything after everything
No list is complete, so three tests do not go by one. They compare with
a count by hand after every step (`VERIFY_SEEDS=0-200` runs more stores).

| What happens | Test |
|---|---|
| Each of the 20 things one can do to a product or an invoice, right after each other one, mostly to the same item or invoice: all 400 pairs, none of them refused or with nothing to do. The test keeps its own notebook (counted, came, sold) and asks the app nothing | `test_whatever_is_done_after_whatever` `test_no_two_steps_are_left_out` |
| Random stores: products made, joined, recoded, sold and deleted between invoices | `test_products_and_invoices_never_harm_each_other` |
| Random stores against a paper that shares no code with the app | `test_a_random_store_is_what_the_paper_says` |

## Known, and left as they are
- The computer dies before Save: what was typed is gone (there is no draft).
- One item has one barcode; a second one is another item.
- A price kept under its cost comes to Prices to check once more after an
  invoice that moved that cost was undone.
- An item with "Cashier types the price" that is deleted while its goods
  wait comes back with a price of its own: tick the box again.
- A cost is in whole cents: a carton under half a cent a piece costs 0.
- A box of mixed items is one line with words, or typed item by item.
- An invoice paid and then corrected to another total stays paid: the
  person changes how it was paid.
- Not tried: a real scanner at a real counter.
