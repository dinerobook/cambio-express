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
3. **What the code is**: scanned, typed as printed, short, a roll's,
   the store's own, nobody's, somebody else's, one of a deleted item.
4. **When**: dated before, on and after the day of a count; an old year,
   a wrong year, ahead; before Verify, after it, changed since.
5. **What happens in between**: the item renamed, recoded, priced,
   deleted, added again, linked as a carton, sold, counted; the vendor or
   the department deleted; somebody else saved it.
6. **After the first save**: saved again as it was, corrected,
   deleted, paid, not paid after all, pressed twice.
7. **The sums**: shelf = last count + came (each line once) − sold; cost of goods = the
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
| The vendor's own number for it is typed (off the paper) | Found by it, zeros in front or not, in the price book, Stock and on an invoice | `test_an_item_is_found_by_the_vendors_number` `FindItem: the vendor's number is the item, and says so` |
| That number is typed and Enter is pressed before any list | That item, when only one has it; a UPC comes first | `test_a_typed_vendors_number_is_its_item` `test_a_number_that_is_a_product_or_was_sold_is_a_upc` `InvoicePrices: the vendor's number %s is that item, never a new one` |
| Two vendors use one number, on an invoice | The item of this invoice's vendor, else one that says no vendor; never another vendor's | `test_on_an_invoice_the_number_is_its_vendors` `InvoicePrices: the vendor's number %s is that item, never a new one` |
| The same, and the number has letters in it ("K100") | Enter asks whose it is, as for one of digits. Not to be said: the list stays, with whose number each is | `FindItem: a number two vendors have is for the person to choose` `FindItem: %s of two vendors is no new item either, the list shut` |
| A scanned UPC happens to be some item's vendor's number | Never that item | `test_a_scan_is_never_a_vendors_number` |
| Search in the price book, Stock, Purchases | Finds it however it is typed, halfway too | `test_the_price_book_and_the_stock_find_a_code_however_it_is_typed` `test_a_store_code_with_a_dash_is_not_the_one_without` `test_a_percent_sign_in_a_search_is_a_percent_sign` |
| The same in Transactions and Item movement | The sale is found, however the register wrote the code | `test_a_sale_is_found_however_its_code_is_typed` |
| The short 8 digits of a can | Is the item of its 12 digits | `test_a_short_barcode_becomes_the_item_the_register_sells` `test_the_short_barcode_and_its_twelve_digits_are_one_item` |
| 8 digits the store made itself | Stay as they are | `test_a_code_the_store_made_is_kept_as_it_is_sold` `test_a_code_the_store_made_is_no_short_barcode` |
| Such a code, and beside it an item typed in without its first zero, whose 12 digits read as that code | The register's 12 digits are the item's that only lacks the zero | `test_twelve_digits_are_the_item_that_lacks_a_zero_before_a_made_up_code` |
| A roll and the can in it are both sold, each with its own barcode | Two items: each its own price, margin, cost and stock. A scan of one is never the other | `test_a_roll_and_its_can_are_two_items` `invoiceLines: a roll and the can in it have two codes: two items, two lines` |
| A person said the item is bought by the case | The next scan is one more case | `invoiceLines: where a person said it is by the case, the next one is a case` |
| Two barcodes that share 11 digits | Stay two items | `test_two_barcodes_with_the_same_11_digits_stay_two_items` |
| One barcode, written two ways | One item, never two | `test_one_barcode_is_one_item_however_it_is_typed` `test_two_items_of_one_barcode_each_keep_their_own_sales` |
| A code of zeros | One item, once | `test_a_code_of_zeros_is_an_item_once` |

## Finding an item, and its UPC
The box on top of a page only finds. The number an item has stands in its
own "UPC" box (owner, 2026-12-28).

| What happens | What is right | Test |
|---|---|---|
| One letter is typed | Nothing yet | `FindItem: one letter is not searched for` |
| A part of a UPC or name is typed | The items are listed; a click opens that one, every box filled | `ItemPage: part of a UPC lists the items, a click opens one with everything filled in` |
| Enter on a name | The first one, or the one an arrow stands on | `FindItem: Enter on a name takes the first, an arrow another` |
| Enter on a part of a UPC | No guess: the list stays | `FindItem: Enter on part of a UPC guesses nothing: the list stays to choose from` |
| Enter on a whole UPC | That item, wherever it stands in the list | `FindItem: Enter on a whole UPC whose list is open is that item, wherever it stands in it` |
| The scanner sends the UPC and Enter | On at once, no list in between | `FindItem: a scanner's UPC and Enter go on at once, with no list in between` |
| "Find" is pressed instead | The same as Enter | `FindItem: the button does what Enter does` |
| Nobody has the name | Offered as a new item with that name; it is not looked up as a number | `FindItem: a name nobody has is added as a name, and is not looked up` `ItemPage: a name nobody has starts the new item with it, and asks its UPC` |
| Nobody has the UPC | Offered as a new item with what the shared products know of it | `FindItem: a UPC nobody has is added with what it is` |
| The same while an item is open | Offered; the open item stays until the person says | `ItemPage: on an open item a UPC nobody has is offered as a new item, and the item stays` |
| The store has it, or it is no UPC | Never offered a second time | `FindItem: never adds a second item with a UPC the store has, nor one that is none` |
| The page makes no new items | No offer | `FindItem: offers no new item where none can be added` |
| The search or the lookup fails | It says why | `FindItem: says why when the search or the lookup fails` |
| A person without the price book | Asked for the UPC, no list | `FindItem: without the price book it asks for the UPC, and lists nothing` |
| An item is opened to edit | Its UPC first, filled; Copy copies it | `ItemPage: an open item shows its UPC first, and copies it` |
| Its UPC is changed | Only that is sent | `ItemPage: sends a changed UPC, alone` |
| A UPC is typed for a new item | The name the shared products have is filled; Enter never saves | `AddItemModal: a typed UPC fills the name the shared products have, and Enter never saves` |
| A UPC filled the form, nothing was typed, and another UPC is scanned | The boxes are the new one's, name and size too | `AddItemModal: an item nobody typed anything of gives way to the next scan, name and size too (%s)` |
| What is typed is no UPC | It says so under the box | `AddItemModal: says so when what is typed is no UPC` |
| A new item is half typed and another UPC is scanned | The item's own stays, also when its name came with its UPC and only its department and price were typed | `AddItemModal: another UPC never replaces the one of a new item somebody has typed` `AddItemModal: a scan never takes the place of an item whose name came with its UPC (%s)` `AddItemModal: a name somebody gave keeps its own UPC when another one is scanned` |
| A UPC filled the form, then another name is added from the box on top | The UPC and size go with the product they came from; both boxes are empty again | `AddItemModal: another name from the box on top never keeps the UPC of the product filled in before` |
| The UPC could not be looked up | It says so under the box; Save still works, the server checks it | `AddItemModal: says under the UPC box that it could not be looked up, and still saves` |
| A refused or waiting UPC goes back into the box | No list opens over the message | `FindItem: a UPC the page puts back into the box opens no list over its message` `CountStock: keeps the number when the save is refused` |
| A UPC of the shared products is added as new on an invoice | Its name comes along | `PurchaseInvoiceForm: a UPC of the shared products brings its name along` |

## Add item, a popup
Owner, 2026-12-30: "medium ya large popup mein kholwa du aur page nahi
khule, takay usko redirect nahi hona phare". A saved item keeps its page.

| What happens | What is right | Test |
|---|---|---|
| "+ Add item" in the price book | A popup over the list, the cursor in the box on top; the address stays | `PriceBook: + Add item opens the popup over the list, and an old address does too` |
| An old link or bookmark to `/price-book/new` | The same popup, for who may add | `PriceBook: + Add item opens the popup over the list, and an old address does too` `PriceBook: gives someone who can only look items up no add or edit controls` |
| "+ Add new item" on a category's or price group's page | The popup, that list (and the group's price) picked; the item is in the list behind it at once | `ItemListPage: adds a code the store does not have, with the category picked, and stays` `ItemListPage: a price group gives the new item its price` |
| The same from "Choose items", nothing found | Over that popup: what was ticked there stays ticked | `ItemListPage: a new item from Choose items keeps what was ticked` |
| On Count stock a UPC nobody has | The popup; what was counted before it stays on the page | `CountStock: adds the item nobody has, and the counts stay` |
| On an open item a UPC or a name nobody has | The popup over it; the item and what was typed on it stay | `ItemPage: on an open item a UPC nobody has is offered as a new item, and the item stays` `ItemPage: a name nobody has starts the new item with it, and asks its UPC` |
| "Add item" | Saved, the popup closes, the page behind is where it was | `AddItemModal: fills the name from the shared products and moves on to the department` |
| Enter in a box | The same as "Add item" | `AddItemModal: Enter saves the item and closes, like the button` |
| "Save and add another" | Saved; the popup stays, empty, ready for the next scan | `AddItemModal: saves and starts the next one, blank or with the last values` |
| Pressed twice | One item | `AddItemModal: a double click on Save adds one item` |
| The server refuses it | The popup stays with everything typed, the reason in sight | `AddItemModal: shows the server's reason when a save is refused` |
| Closed (the cross, Escape, Cancel, a click beside it) with something typed | Asked first; "Keep editing" keeps all of it | `AddItemModal: asks before it closes on something typed (%s)` |
| Closed with nothing typed, or only a UPC and what came with it | At once | `AddItemModal: closes at once when nothing was typed` |
| A UPC that is an item already, scanned or found on top | It says whose it is; what was typed stays; "Open Cola" goes to its page | `AddItemModal: says whose the UPC is, and opens that item only when asked` |
| "Open" with something typed, there or on the page behind | Asked first | `AddItemModal: another item's UPC is refused at once, and opens that item` `CountStock: opening another item from the popup asks about the count first` |
| "Open" is the item the page behind is about | The popup closes, the page stays | `ItemPage: its own UPC in the popup leads back to it` |
| A scan while the popup is open, wherever the cursor is | Goes to the popup, never to the page behind; its answer comes into sight, however far down the person was | `ScanBox: a scan is heard by the popup opened last, not by the page behind` `ScanBox: a scan brings the box, with its answer under it, into sight` |
| A scan while a question or "Add department" stands over it | Nobody's | `ScanBox: a scan while another popup stands over it is nobody's` |
| A scan while the item is being saved, all of it or its first half | It is the next item: the popup stays for it and its boxes are its own, never those of the one just saved, and never read by the page behind | `AddItemModal: scanned before %j is answered (%s of it), it is the next item` `AddItemModal: scanned before Add item was pressed, and looked up while it saves, it is the next item` `ItemListPage: half a scan when Add item is answered is not read by the page behind` |
| The same, and the server refuses the save | The item stays as typed; the scanned one is named and waits | `AddItemModal: a save that is refused keeps the item, and says what was scanned meanwhile` `AddItemModal: a scan never takes the place of an item that was refused, all of it repeated from the last one` |
| A scan while the question about the group's price is on its way or open | It is the next item too; on "Cancel" it is named and waits | `AddItemModal: a scan that is %s when the group's price is asked is the next item` `AddItemModal: an item of the store, looked up while the group's price is asked, is told after it` `AddItemModal: a scan during a save that asks about the group's price waits when it is not saved` |
| Typing, a click in the box on top, or "Repeat last values", while the item is being saved, here or on an open item | Not taken: it would not be on what is saved | `AddItemModal: nothing but a scan is taken while the item is being saved` `ItemPage: nothing but a scan is taken while the item is being saved` |
| How long an answer waits for a scan that is being typed | No key since Save: not at all; half a code: a second at most | `useScanner: half a scan: until its scanner cannot go on any more, never for ever` `useScanner: no key: not at all, also when one had just been pressed` |
| Two scans, the first answered last | The last scan counts | `AddItemModal: of two scans the last one counts, whichever is answered first` |
| A scan with the cursor in a box, here or on an open item | The box and what was worked out from it stay | `AddItemModal: with the cursor in the unit cost leaves a cost the case worked out` `ItemPage: a scan with the cursor in its cost is no cost somebody typed` |
| One scanned before Save waits under the box ("... is not in your store yet") | It is the next item, after "Add item" too; typed by hand in the UPC box it is this one, however it is written | `AddItemModal: one scanned while another is being typed waits, and is the next item after %j` `AddItemModal: one that waits and is typed by hand is not the next item too` `AddItemModal: one that waits and is typed by hand %s is the item just saved (%s, %s)` `AddItemModal: what was typed meanwhile keeps the popup open when the one that waited is the item just saved` |
| One scanned before Save is no UPC, or could not be looked up | It says so, the code stays in the box on top; "Add item" closes as always | `AddItemModal: one that %s is told and holds nothing` |
| A UPC typed on top is still being looked up when Save is pressed, or its page is left | Nothing opens; it stays in its box, to press again | `FindItem: a UPC still looked up (%s) when its page is %s does nothing there` |
| An item is picked from the list while a scan is looked up | The one that was picked; the box on top goes on finding | `AddItemModal: the box on top goes on finding after an item was picked while a scan was looked up` |
| The popup is closed before its lookup is answered | The answer touches nothing on the page behind | `ItemPage: an answer that comes after the popup was closed touches nothing on the page` |
| A half-typed item gives way to the scanned one | Asked first ("Add the other item"); with "Repeat last values" the new one starts with them too | `AddItemModal: another UPC never replaces the one of a new item somebody has typed` `AddItemModal: another item that takes the place of a typed one starts like the last saved one too` |
| A new price for the whole group, then "Save and add another" | "Cancel" keeps all that was typed; on a yes the next item starts at the new price | `ItemListPage: a new price for the whole group is the next item's too` |
| "A pack of" or "Linked item" found nothing, or is found only after the item was saved | The next item has nothing of it; an open item does not show a link it was saved without | `AddItemModal: what was typed to find another item is gone with the item it was for` `AddItemModal: %s found after the item was saved is not the next item's` `ItemPage: a linked item found while the item is being saved is not said to be on it` |
| A click on the message "Cola added", or its cross | The popup stays | `Modal: a press on a message over it closes nothing` |
| "Open Cola" from an old link, then the browser's Back | The page before, not the popup again | `AddItemModal: the browser's Back after Open does not open the popup again` |
| An open item is being saved and another one is scanned | It waits until that is settled: saved, the scanned one opens; refused, or the group's price not agreed to, what was typed is asked about first | `ItemPage: another item, scanned while this one is being saved, opens once that is settled (%s)` |
| The same with a UPC nobody has | The page stays, saved, and says so | `ItemPage: a UPC nobody has, scanned while the item is being saved, keeps the page (%s)` |
| "... is not in your store yet" was read before Save | Save goes back to the list as always | `ItemPage: a UPC nobody has that was told before Save keeps nobody` |
| Somebody goes to another page while an open item is being saved, and the server refuses it | The page they went to says so, until they close it | `ItemPage: an item that was not saved is told where the person went meanwhile (%s)` |
| A scan is answered after its page was left | It opens nothing | `ItemPage: a scan that is answered after the page was left opens nothing` |

## Everything a person does there
A button that is missing breaks no test, so this list was walked first to
last in the browser. A new thing to do is a row here, with where its
button is.

| What happens: a person | Where its button is, by scanner and by hand | Test |
|---|---|---|
| Starts an invoice | Purchases, "+ Add invoice"; an empty store has it in the middle | `PurchaseInvoices: an empty store is told the first step, not shown empty tabs` |
| Its vendor is not there | "+ Add vendor" beside the picker; who may not add one reads who does | `PurchaseInvoiceForm: adds the vendor from the vendor picker and picks it` `PurchaseInvoiceForm: a store without a vendor hears who adds the first one` |
| Puts an item in | "Scan" or "By hand"; a scan, a number or a part of the name | `InvoiceScanStep: one paper from the first scan to Save` `PurchaseInvoiceForm: finds an item by a part of its name and takes the first with Enter` |
| The item is new | After "Next", "Add as a new item" on its line; nothing to scan: "+ Add new item" in the same list | `PurchaseInvoiceForm: the button on its line asks what it is, and says what one makes` `PurchaseInvoiceForm: goes on the invoice with its name, and on to the boxes of its line` |
| A UPC is wrong | "Back" in the list, then "Edit" beside the UPC | `InvoiceScanStep: Back, and a wrong UPC is put right` |
| A row is too much | The cross, "Remove", at its end, while scanning and in the list; "Undo" on the message | `InvoiceScanStep: the cross takes a row off, and Undo puts it back` `PurchaseInvoiceForm: removes a line, and Undo puts it back where it was` |
| Its department is not there | "+ Add department" in the popup and in "one department for all"; also the store's very first. Who may not add one reads who does; who may needs no other box for that popup | `test_who_adds_a_department_or_an_item_reads_what_its_form_asks` `PurchaseInvoiceForm: adds the department it belongs to, and picks it` `PurchaseInvoiceForm: offers a new department to who may add one, also the very first` |
| An item is added, its department is not there | "+ Add department" beside the picker, like "+ Add category", "+ Add price group" and "+ Add vendor" | `AddItemModal: adds the department it belongs to, and picks it` `AddItemModal: who may not add a department has no button for it` `AddItemModal: a store without a department says what to do (without %j)` |
| A delivery, a deposit, or a paper with one amount | "+ Add delivery, deposit or other charge" in the list | `PurchaseInvoiceForm: writes a delivery or a deposit as a charge` |
| Bags, cleaner, receipt paper: the store uses it itself | Scanned: "For store use" in the popup that asks what it is, in the list; no barcode: "+ Add something for store use" there | `PurchaseInvoiceForm: is marked in the list; back at the scanning it stays in sight and is counted` `PurchaseInvoiceForm: has a button of its own for what has no barcode: a name and the money` |
| Goods go back | "Sent back" over the scan box | `PurchaseInvoiceForm: puts goods sent back on a line of their own, off the total` |
| Says how it was paid, now or later | On the invoice; under Not paid, several of one vendor at once, and Undo; one that was searched for there, on its row | `PurchaseInvoiceForm: not paid yet, until told otherwise; a check with its number` `PurchaseInvoices: one check pays the ticked ones, what went back comes off it` `PurchaseInvoices: one that was searched for is paid from there, only that one ticked` `PurchaseInvoices: a credit that was searched for is got back; who may only look has no button` |
| Verifies | "Save and verify"; To verify and the bell list what waits | `PurchaseInvoiceForm: verifies at once, and says how many pieces came` |
| A cost went up | The Retail price and Margin boxes on its line, with "Use $2.29"; left as it was: "Check them" on the message, to Prices to check | `InvoicePrices: a cost that went up offers the price that keeps the margin` `PurchaseInvoiceForm: goes on to the prices to check, for who may change them` |
| Says what a new item is | Its department, price and margin on its line, or all of it in "Add as a new item" | `InvoicePrices: a new item has its department, price and margin on its line` |
| Looks what an item's UPC is | Under its name, on every line | `InvoicePrices: every item says its UPC` |
| Looks for an item by the vendor's number for it | The same box as for a UPC | `test_an_item_is_found_by_the_vendors_number` `FindItem: the vendor's number is the item, and says so` |
| Adds an item and has some on the shelf | "In stock now" on Add item | `AddItemModal: a new item is counted with the same Save` |
| A cost was typed wrong and is verified | The item's name on the invoice opens the item's page | `PurchaseInvoiceForm: says that a change moves neither the stock nor a cost` |
| Looks for an old invoice | Tabs, search by vendor, number or check, dates, sorting, CSV | `test_invoice_list_tabs_and_a_bad_tab` `test_invoice_list_of_some_days` `PurchaseInvoices: some days only: the list, the address and the CSV ask for them` `PurchaseInvoices: some days there ask for invoices, not for vendors` `PurchaseInvoices: a search in some days finds nothing: other words, or all dates` |
| Searches, and clicks a tab, a sort or a link at once; or types one letter and stops | Both count; the letter stays in the box | `useUrlFilterState: typed, and %s pressed at once: both count` `useUrlFilterState: typed, and a link to another tab clicked at once: both count` `useUrlFilterState: somebody who types slowly keeps the first letter: %s` |
| On page 3 of the invoices, types one letter and stops, or presses Next at once | Page 3 stays, Next opens page 4: one letter searches nothing. A search taken back to one letter is a new list, from page 1 | `useUrlFilterState: one letter searches nothing, so the list stays on its page` `useUrlFilterState: one letter typed, then Next at once: the next page, not the first` `useUrlFilterState: a search taken back to one letter is a new list: its first page` |
| Deletes, pays or verifies the only invoice on the last page | The page before it, with its invoices; never "nothing here" | `DataTable: goes back a page when the last row of the last page is gone, once` |
| May only look | Opens it to read, no box and no Save | `PurchaseInvoiceForm: sees what came, how many and for how much; no box and no Save` |
| Takes one away | "Delete" in the list | `PurchaseInvoices: Delete is its own box, and asks first` |

## Step by step
| What happens | What is right | Test |
|---|---|---|
| A new invoice, by scanner | The paper; then everything scanned, only the UPC and how many of each; "Next" says what each one is, and there is the list, costs filled in ("The scan step", below) | `InvoiceScanStep: one paper from the first scan to Save` |
| A new invoice, by hand | The paper, then the list at once | `PurchaseInvoiceForm: by hand there is the list at once` |
| Vendor, number or date missing, or a paid day | Asked before the items, one at a time, at its box | `PurchaseInvoiceForm: asks for the vendor, the number and the day, one after the other` |
| Scanned before anybody pressed Scan | On the invoice; the box the cursor was in keeps what was typed | `PurchaseInvoiceForm: a scan before anybody pressed Scan is on the invoice` |
| Back to the paper, on again; from the list back to scanning | Nothing typed or scanned is gone | `PurchaseInvoiceForm: back to the paper and on again: nothing scanned is gone` |
| Back is pressed in the list while a scan there is on its way | It arrives in the scan list, with what it is | `InvoiceScanStep: a scan on its way in the list arrives, wherever the person is by then` |
| One item scanned many times in the list | Looked up once; taken off and scanned again, looked up again | `PurchaseInvoiceForm: asks once what a code is, however often it is scanned` |
| Goods sent back, or a charge, while scanning | What went back is counted apart; a charge waits in the list, what is for store use stays in sight | `PurchaseInvoiceForm: counts what goes back apart, and has no place for a charge` |
| A saved invoice is opened | Whole, no steps; "Scan many at once" is there too | `PurchaseInvoiceForm: a saved one opens whole, and can be scanned on to` |

## The scan step
Owner, 2026-12-30: "bs nechai row ajaye kuch check nahi karo k product ha k
nahi ... aur same scan kare toh quantity update ho", "next k button per dekh
leve k kon se product ha aur kon se nahi", "back ka button do takay woo theek
kar sake upc ko. aur row hatane ka ek cross icon bhi", "do alag upc ha toh woo
alag hi product count honga".

| What happens | What is right | Test |
|---|---|---|
| A UPC is scanned | A row at once, on top: the UPC and how many. The server is asked nothing; no name, no "New item", no button for one | `InvoiceScanStep: a scan is a row at once: the UPC and how many, and nothing is looked up` |
| The very same UPC again | One more on its row, which comes back on top | `InvoiceScanStep: the same UPC again is one more, on top` |
| A roll, and the can that is in it | Two UPCs are two products, always: two rows, two lines after Next, two items after Verify | `InvoiceScanStep: two UPCs are two products, always: a roll and its can` `test_two_upcs_of_one_invoice_are_two_items` |
| The same, and the store linked the two (a carton and its single) | Still two rows and two lines | `InvoiceScanStep: a carton and its single the store linked are two lines as well` `invoiceLines: two UPCs are never one line, whatever links them` |
| The same UPC received and sent back | Two rows, each with its own count | `InvoiceScanStep: the same UPC received and sent back is two rows` |
| Scanned once, the quantity typed; or − and + | The quantity of that row | `InvoiceScanStep: scanned once and the quantity typed; a scan leaves it as typed` |
| Scanned while the cursor is in a quantity | A row more; the quantity stays as typed | `InvoiceScanStep: scanned once and the quantity typed; a scan leaves it as typed` |
| No scanner: a whole UPC typed, Enter | A row like a scanned one | `InvoiceScanStep: a UPC typed by hand is a row too; a word is none` |
| The same while the list under the box shows items like it (its own UPC, one that begins so, a vendor's number), also with the mouse resting on the list | The row at once all the same: Enter and "Add" ask nobody | `InvoiceScanStep: typed while the list shows items like it, it is a row at once` |
| The same in the list with the costs | It asks first: the list stays open, "No item has exactly this UPC", and nothing is added | `InvoiceScanStep: in the list, a UPC that only begins like one is asked about first` |
| A number is typed before the vendor is picked, Next | "Pick the vendor first.": two vendors may have that number. The rows stay | `InvoiceScanStep: typed by hand before the paper is filled in, Next asks for the vendor` |
| No scanner: a part of the name, picked from the list | A row with its name: it is known already | `InvoiceScanStep: an item picked by its name has it on its row` |
| The vendor's own number is typed | A row; Next finds the item of this invoice's vendor | `InvoiceScanStep: the vendor's own number, typed, is found at Next` `test_many_codes_say_what_each_alone_says` |
| A word, zeros, or a square code longer than any UPC | "This is not a UPC", at once; it holds nothing else up | `InvoiceScanStep: a UPC typed by hand is a row too; a word is none` `invoiceLines: %j is no UPC` |
| Next | All of them looked up in one question, each UPC once: found, its name and cost are filled; not found, "New item" with "Add as a new item" | `InvoiceScanStep: Next asks for all of them at once, each UPC once` |
| Next, and the store has no items yet | Every one is "New item" | `InvoiceScanStep: in a store without any item every one is new` |
| Next with nothing scanned | The list, empty, with its buttons | `InvoiceScanStep: Next with nothing scanned opens the list and asks nothing` |
| Next without internet | It says so, everything stays; Next again goes on | `InvoiceScanStep: without internet the scanning goes on, and Next says it could not check` |
| It could not, and the person goes back to the paper | What it said is over there, and on the scan step after it | `InvoiceScanStep: what Next could not do is not said on another step` |
| A name nobody sells is typed while scanning | "... is not in your store."; adding it as a new item is offered in the list, not here | `InvoiceScanStep: a name nobody sells is not a new item yet, only in the list` |
| Next in a store that may not save now (trial over, maintenance) | The server's own sentence, everything stays | `InvoiceScanStep: Next says why the server refused` `test_a_lapsed_store_hears_why` |
| Something is scanned while Next looks up | Looked up too, before the list opens | `InvoiceScanStep: scanned while Next looks up, it is looked up too` |
| Back to the paper is pressed while Next looks up | The person stays where they went | `InvoiceScanStep: who went back meanwhile is not carried on to the list` |
| A UPC is changed or its row removed while Next looks up | The old answer changes nothing | `InvoiceScanStep: a row changed while Next looks up is not filled with the old answer` |
| Back in the list | The rows with their names, "New item" on what nobody sells yet; nothing typed is lost; Next asks only for what is new | `InvoiceScanStep: Back keeps all that was typed, and Next asks only for what is new` |
| Back, and a wrong UPC is put right | How many, its cost, discount and case stay; name, price and department of the wrong item go. Next looks the new one up | `InvoiceScanStep: Back, and a wrong UPC is put right` `invoiceLines: another UPC keeps what the paper says, and drops what the wrong item said` |
| How many are in a case, and nobody typed it | The right item's own; a new item is asked at Verify. A number somebody typed off the paper stays | `invoiceLines: how many are in a case is the item's own, unless somebody typed it` `InvoiceScanStep: Back, and a wrong UPC is put right` |
| "Case" or "Each" was picked, or a case size typed, on the wrong item | It stays what was picked, also where the right item is always bought the other way. Nothing picked: the way the right item is bought | `invoiceLines: what was typed about a case is never about a piece` |
| The wrong UPC was a new item somebody named | What they typed stays, on every line of the right one; a name the shared products or the register said goes | `invoiceLines: another UPC keeps the name a person typed for a new item` `invoiceLines: the name typed for a wrong UPC is on every line of the right one` |
| It is put right to a UPC that is on the list, and nobody typed anything on it | One row, both quantities: as if it had been scanned right | `InvoiceScanStep: a UPC put right to one that is there is one row` `invoiceLines: a figure of one line never comes to another one` |
| The same UPC is on the list twice, received and sent back | What is said beside the scan box is about the row that was put right | `InvoiceScanStep: a UPC put right on a row sent back says that row, not the one received` |
| The same, and a unit, a case size or a cost was typed on it | It stays a row of its own. Next makes it one with a line that says the very same; else two lines: cases and pieces are never added up, and no figure goes to another line | `invoiceLines: cases and pieces, or cases of 24 and of 30, are never added up` `invoiceLines: a figure of one line never comes to another one` |
| An invoice was saved with $0 on a line, then its UPC is put right | $0 stays where the price book had a cost (it was free); where it had none, nobody had typed it yet: the right item's cost | `invoiceLines: the order of the rows changes nothing` |
| A saved invoice has ten paid cases and a free one, and it is scanned again | Eleven paid, one free. A free one whose UPC was wrong stays free | `invoiceLines: the order of the rows changes nothing` |
| An item has two lines (cases of 24, and cases of 30 off the paper), and it is scanned again | One more on the line nobody typed anything on, wherever it stands | `invoiceLines: the order of the rows changes nothing` |
| The same, each with another cost typed | Two lines: neither cost is lost, in whatever order they stand | `invoiceLines: two costs typed for one UPC stay two lines` `invoiceLines: the order of the rows changes nothing` |
| Its box is emptied, or a word is typed | Said at the box, also at Next; the row keeps the UPC it had | `InvoiceScanStep: an empty UPC box, or a word, is said there, and Next waits` |
| Its box is left empty, and the person goes back to the paper | The row has the UPC it had; nothing is in the way of "By hand" | `InvoiceScanStep: By hand after it: no box nobody sees is in the way, and what failed fits there` |
| The UPC is changed far down the list | Done: that row is in sight. A click somewhere else: the page stays there | `InvoiceScanStep: the page goes to the row that changed, and stays where the person clicked` |
| Esc in that box | The UPC it had | `InvoiceScanStep: Esc leaves the UPC as it was` |
| Scanned while that box is open | It is the UPC of that row, not one more row | `InvoiceScanStep: a scan while the UPC box is open is the UPC of that row` |
| The cross | The row is gone; Undo puts it back where it was, with its quantity | `InvoiceScanStep: the cross takes a row off, and Undo puts it back` |
| The same UPC is scanned again before Undo | One row, both quantities | `InvoiceScanStep: the cross takes a row off, and Undo puts it back` `invoiceLines: a row that Undo brings back joins the one scanned since` `invoiceLines: two rows of one UPC are one line after Next, also beside one sent back` |
| Undo of a delivery, bags for the store, or a line with a retail price typed | It comes back as it was, with its money and its price | `invoiceLines: Undo gives back a charge, a typed price and two lines as they were` |
| The cross is double-clicked | One row is gone, not the next one with it | `InvoiceScanStep: a double click on the cross takes one row` |
| Next is pressed while "Undo" is still offered | The message goes: a row not looked up cannot come into the list | `InvoiceScanStep: Undo of the scan list is over in the list with the costs` |
| The short 8 digits and the 12 digits of one can | Two rows while scanning; Next sees it is one item: one line | `InvoiceScanStep: one barcode written two ways is one line after Next` `invoiceLines: a short and a long barcode of one item are one line, new or known` |
| The UPC of a deleted item | "New item" | `test_many_codes_say_what_each_alone_says` |
| A saved invoice, "Scan many at once" | The same rows, the same Next; what was on it stays | `InvoiceScanStep: a saved invoice is scanned on to the same way` |
| A verified invoice, "Scan many at once", Next, nothing changed | "Back" is there like on any other | `InvoiceScanStep: a verified invoice has its way back to the scanning too` |
| "By hand" is chosen with something scanned already | It is looked up first, then the list | `InvoiceScanStep: scanned on the paper step, then By hand: looked up first` |
| 1,000 UPCs in one question | Answered in as many queries as 10 | `test_a_thousand_codes_are_as_few_queries_as_ten` |
| More than that, or none; another store; without the box | Refused; only this store's items; 403 | `test_the_question_for_many_codes_is_checked` `test_who_may_ask_for_many_codes` |

## Scanning and typing
| What happens | What is right | Test |
|---|---|---|
| The same item scanned twice | Two, the last one scanned on top | `invoiceLines: scanned again counts one more and comes back on top` |
| An item the price book does not have, and nothing to scan | "+ Add new item": its name and number typed, then a line like a scanned one, with "Bought by" | `PurchaseInvoiceForm: goes on the invoice with its name, and on to the boxes of its line` `PurchaseInvoiceForm: asks for what is missing, and a scan goes in its number` |
| A number is scanned into it while its new department is being saved | The number stays, and the department is picked | `PurchaseInvoiceForm: a number scanned while its department is being saved stays` |
| Something is scanned while its number is looked up | The next item, not its number | `PurchaseInvoiceForm: a scan while its number is looked up is the next item` |
| The number typed there is an item's already, or the lookup fails | Told whose it is, nothing made twice; asked again | `PurchaseInvoiceForm: says whose number it is, and makes nothing twice` `PurchaseInvoiceForm: another number after that is asked anew; no answer keeps the popup` |
| It was scanned before it is named by hand | Its line gets the name, not one more | `PurchaseInvoiceForm: names a line that was scanned already, and counts no second one` |
| An unknown code scanned twice in the list | One new item, two of it | `PurchaseInvoiceForm: a code nobody sells yet is a line at once, twice is two` |
| No scanner | A part of the name finds it | `PurchaseInvoiceForm: finds an item by a part of its name and takes the first with Enter` |
| Scanned while the cursor is in a cost or on a button | Counts, and changes no box | `PurchaseInvoiceForm: takes a scan while the cursor is in a cost, and leaves the cost alone` `PurchaseInvoiceForm: takes a scan while the cursor is on a button` |
| Scanned while the cursor is on a picker ("Bought by", a department) | The whole UPC counts, its first digit too, and the picker stays as it was | `PurchaseInvoiceForm: takes a scan whole while the cursor is on a picker` `useScanner: keeps the digit a picker had, when the page sends the cursor on to its scan box` |
| A number typed while the cursor is on a button | Goes into the scan box; a letter does not, nor a number on the vendor picker that has such a vendor | `PurchaseInvoiceForm: a number typed on a button is typed here; a letter, or a vendor's name, is not` |
| A click into a cost that has one, another typed | The new one alone; a second click puts the cursor in it | `PurchaseInvoiceForm: a click into a figure marks it: the new one takes its place` |
| Tab or Enter to a cost that has one, another typed | The new one alone: 30 on 20.40 is 30, never 20.430 | `MoneyInput: what is typed after Tab takes the place of %s` `PurchaseInvoiceForm: Enter goes on to the next box, then back to the scan box` |
| Scanned while a popup asks something | Answers nothing; the item goes on | `PurchaseInvoiceForm: answers none: the item goes on, and nothing is verified` |
| Scanned faster than the answers come | In the order scanned | `PurchaseInvoiceForm: puts them on in the order they were scanned, however slow the first is` |
| The internet drops for a scan | The scan waits; nothing is saved without it | `PurchaseInvoiceForm: loses no scan whose lookup failed` `PurchaseInvoiceForm: does not save while a scan is on its way` |
| A new item's popup is open, one scan is answered while the next is coming in | Both count | `PurchaseInvoiceForm: counts a scan that is answered while the next one is on its way in` |
| "+ Add new item" is closed again | The cursor is back where it was, the name still in the box | `PurchaseInvoiceForm: closed again, the cursor is back where it was` `Modal: to the box the page names` |
| The computer is too busy to tell a scan from typing | The whole code all the same, never half of it; the figure it was typed over is back, and nothing answered meanwhile is lost | `useScanner: nor does a computer so slow that it stops at every few digits: the box has all of it` `useScanner: and what it was typed over is back, as it was before the first of them` `useScanner: the same with the cursor on a button first, which sends it to a box: it stops %s` `useScanner: nor behind a figure that was just typed: the figure stays, also one that would fit the code` `PurchaseInvoiceForm: a computer that stops at every digit leaves the cost, and what was answered meanwhile` |
| The scanner stops inside a code | One whole UPC | `PurchaseInvoiceForm: a scanner that stops in the middle still scans one whole UPC` `useScanner: a stop after %i digits does not cut a code in half` `useScanner: a short code has no digit to check it by: in the scan box all of it counts` |
| A UPC lands in a price, cost or count box | Refused as a number | `PurchaseInvoiceForm: a UPC is no price` `CountStock: refuses a UPC in a count box` |
| Leaving with typed work, also a scan not yet on | Asks first | `PurchaseInvoiceForm: asks before typed work is left, also a scan not yet on it` |
| A line taken off by mistake | Undo puts it back where it was | `PurchaseInvoiceForm: removes a line, and Undo puts it back where it was` |

## What a paper holds
| What happens | What is right | Test |
|---|---|---|
| Bought by the case, or each | Pieces and the cost of one follow | `test_two_cases_and_a_free_one` `test_bought_by_the_piece_leaves_the_case_alone` |
| Half a case | Half its pieces, the same cost | `test_half_a_case` |
| A free case beside a paid one | The cost is shared over both, and both lines say it before Verify | `test_two_cases_and_a_free_one` `invoiceLines: a free case beside a paid one makes both cheaper, as in the price book` |
| A vendor's discount | A box of its own, below ("The vendor's discount") | `test_a_discount_is_its_own_and_comes_off_the_total` |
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

## The vendor's discount
Typed as the paper prints it: the price of a case (or of one), and what
is taken off it (owner, 2026-12-29: "Case Disc dikhao").

| What happens | What is right | Test |
|---|---|---|
| A case at 45.60, 2.40 off, two of them | 86.40; one costs 1.80. The item keeps both: case cost 45.60, case discount 2.40 | `test_a_discount_is_its_own_and_comes_off_the_total` `invoiceLines: the discount comes off each case` |
| Bought each, with a discount on one | Off each one; the item's case stays as it was | `test_a_discount_on_one_says_nothing_of_the_case` |
| Half a case | Half of it all | `test_a_discount_on_half_a_case` |
| The total from the paper is typed, before the discount or after | It stands to the cent; the case cost is worked out, discount on top. Of the cost and the total, the one typed last stands | `invoiceLines: a typed total says the case cost, the discount stays` `test_the_papers_total_stands_beside_a_discount` |
| Case to Each and back | The discount goes with the cost | `invoiceLines: by the piece the discount is of one` |
| The discount is more than the cost | Said at its box; not saved | `test_a_discount_is_never_more_than_the_cost` `invoiceLines: a discount over the cost is said at its box` |
| Everything off: 24.00 and 24.00 off | Free goods: no cost is said | `test_all_of_it_off_is_free_goods` |
| Bought before with a discount | Both boxes are filled as last time | `invoiceLines: comes with the case cost and discount of the last time` |
| Saved and opened again; saved again as it was | The same boxes; still verified | `test_a_discount_comes_back_as_it_was` `invoiceLines: a discount goes there and back` |
| Verified, then the discount is corrected | To be verified again, also when the total stays; the price book stays | `test_a_discount_corrected_after_verify` |
| An invoice from before there was a box | Its cost as it was, no discount; still verified when saved | `test_an_older_line_has_no_discount` `test_the_discount_column` |
| A new item | Its case cost and discount are the item's | `test_a_new_items_discount_is_the_items` |
| Goods sent back with a discount | Off the total what they came to | `test_sent_back_with_a_discount` |
| A charge, or a thing for store use | No box; one that was an item keeps its money | `invoiceLines: can be for store use instead: the discount is in its cost` `InvoicePrices: a charge has no price and no discount` |
| The paper is one case short | Named by what a case comes to, not by its price before the discount | `invoiceLines: one case is missing by what it comes to` |
| It becomes the next scan's item, or the same item twice | One line, its discount stays | `invoiceLines: a scan of an item with a discount typed keeps it` |

## The retail price on a line
What the customer pays, decided beside what the item costs now (owner,
2026-12-29: "margin kese pata chalegi"). It goes in the price book at
Verify, and never by itself.

| What happens | What is right | Test |
|---|---|---|
| Nobody touches it | The price stays; a cost that went up is under Prices to check, as before | `test_a_price_nobody_touched_stays` `InvoicePrices: a price nobody touched is not sent` |
| A new price is typed | The margin follows; the price is the item's at Verify, not at Save | `test_a_price_typed_on_the_invoice_is_the_items_at_verify` `InvoicePrices: the price and the margin say each other` |
| The margin is typed | The price follows | `InvoicePrices: the price and the margin say each other` |
| The margin box is emptied, or typed back | The price it was, not the cost; a 0 is a margin | `InvoicePrices: an emptied margin gives the price back, a 0 is a margin` `AddItemModal: margin and price work both ways` |
| A free case is beside the paid one | Margin and offer by what one costs over both, as Verify says it | `InvoicePrices: a free case makes the paid one cheaper, and its margin says so` `test_a_free_case_beside_a_paid_one_prices_by_both` |
| The cost is typed after the price | The price stays, the margin says what is left | `InvoicePrices: another cost moves the margin, never the price` |
| The cost went up | "went up, was", the margin it had, and the price ending in 9 that keeps it | `InvoicePrices: a cost that went up offers the price that keeps the margin` |
| The item has a margin goal | The price offered reaches the goal | `invoiceLines: with a goal the price offered reaches it` |
| The cost went down | Said too, and the price can be lowered there | `InvoicePrices: a cost that went down says so, and the price can follow` |
| The price is under the cost | "You lose", in words; saved all the same | `InvoicePrices: under the cost it says what is lost` |
| The price is typed back to what it was | Untouched again | `InvoicePrices: typed back, it is no new price` |
| The register raised one item of a price group alone ($2.19, the others $1.99 until they are sold), and nobody types a new price: one typed back, a scan with the cursor in a price, goods that came in after all | Each keeps its own, on every line | `InvoicePrices: %s is no new price, on no line` `InvoicePrices: a scan with the cursor in %s, on %s, leaves every price alone` `InvoicePrices: goods that came in after all have the price of their item` |
| There the price of one is typed on another | It is the whole group's | `InvoicePrices: the price of one of them typed on the other is the group's` `InvoicePrices: a scan with the cursor in the price of the one leaves the other's new one` `invoiceLines: the group has the price of one of them, and it is said again there` |
| A price is saved for a group, and the register sells one of them at it before Verify | The others of the group still get it at Verify, and the line says so | `InvoicePrices: saved for the group, then sold at it: the others still get it` `test_a_group_price_the_register_gave_one_of_them_meanwhile` |
| Two items with a saved price each are made one group before the invoice is opened again | One price, the last one, as at Verify | `invoiceLines: two prices saved before the two were one group: the last, as at Verify` |
| One of the group is in the stock already, or goes back, and the cursor is in its boxes when something is scanned | It shows its own price; the new one of the group stays | `InvoicePrices: a scan with the cursor on one %s leaves the new price of its group` `InvoicePrices: one in the stock keeps its own price beside a new one of its group` |
| A new item is on two lines (received, sent back); one is taken off, its name or price typed on the other, then Undo | One item: what stands on the line that stayed. None stayed, it was scanned again and the register has a name for it: what was typed before it was taken off | `invoiceLines: a new item is one, with one name and price, whatever is done in whatever order` |
| There a box is typed back key by key, or its margin typed and emptied, while a new price stands for the group | What the box said when the cursor came in, on every line of the group | `InvoicePrices: %s by keys leaves the new price of the group` |
| A line is taken off, something else happens (a scan of the same item, of its group or of another one, a price on another item), then Undo | The line comes back with the price typed on it, for the whole group; did a line of the group stay, that one has the last word | `InvoicePrices: taken off, the price now %s and Undo: one price for the group` `invoiceLines: taken off, then %s and Undo: the price typed stays` |
| Any of these one after the other: a price typed, emptied, typed back, a line taken off and put back, scanned, sent back and received after all, saved and opened again | One new price for the group at any time, or none | `invoiceLines: a price group has one new price or none, whatever is done in whatever order` `invoiceLines: a new item made one of the group meanwhile has the group's new price` |
| No cost on the line yet | The margin box waits and says for what | `InvoicePrices: without a cost there is no margin to type` |
| The item is in a price group | Every item of the group, said before with how many | `test_the_price_of_a_group_is_every_items` `InvoicePrices: a price group is one price, on all its lines` |
| One of the group, on no line, costs more | A lower price that sells it at a loss or under its goal: it is under Prices to check, and the message after Verify counts it | `test_a_group_price_asks_for_the_item_nobody_saw` |
| That one waits under Prices to check already, or the line is a free case that says no cost | It goes on waiting until the price makes as much of it again as when it was decided; a price that does takes it off the list; the same after two or three prices one after the other. The list says what it cost before, never a cost it did not have | `test_an_item_that_waits_for_a_look_waits_until_it_makes_as_much_again` `test_an_item_waits_the_same_after_prices_one_after_the_other` |
| The item had no price at all, and the first one is typed beside a free case | Under what it costs it asks | `test_a_group_price_for_an_item_that_never_had_one` |
| Two lines of one item, or of one group | One price on both | `test_two_lines_of_one_item_have_one_price` `InvoicePrices: a price group is one price, on all its lines` |
| A price of 0 is sent, or the box is emptied | No new price; a new item still needs one | `test_a_price_of_nothing_is_no_new_price` `InvoicePrices: an emptied price is the one it has` |
| The cashier types the price of it | No box | `test_an_item_the_cashier_prices_takes_none` `InvoicePrices: an item the cashier prices has no price box` |
| Goods sent back | No price is asked | `test_goods_sent_back_say_no_price` `InvoicePrices: goods sent back have no price box` |
| They came in after all | The one price of the group, whichever line it was typed on last | `invoiceLines: a price typed on goods that go back after all waits for goods that come` `InvoicePrices: goods that came in after all have the price of their group` `InvoicePrices: a price typed before it went back is not a second one of the group: %s` |
| A carton, or its single | Its own price; the other's stays, its cost follows | `test_a_cartons_price_is_its_own` |
| Both on one invoice | One cost over both, each its part of it, on the page as at Verify: the price is typed beside that one | `test_a_carton_and_its_single_on_one_invoice` `invoiceLines: a carton and its single on one invoice have one cost, each its part of it` `InvoicePrices: a carton and its single are priced beside the cost they share` |
| Saved, verified the next day | The price typed waits on the line and is in the boxes again | `test_a_price_waits_for_verify` |
| Somebody changed it in the price book, or the register did, meanwhile | The one typed on the invoice is the newer word: it is the item's at Verify; the page says what it is now | `test_a_price_changed_elsewhere_meanwhile` |
| Verified, saved again, corrected | Said once: the item's price stays what it is by then | `test_a_price_is_said_once` |
| An item is added to a verified invoice | Its price is taken with it, the others stay | `test_a_price_is_said_once` |
| An item of a verified invoice is taken off and scanned again | It is in the stock already: price and margin to read, no box | `invoiceLines: one that is in the stock already is so when it is scanned again` `InvoicePrices: taken off and scanned again, one in the stock is still read, not asked` |
| An older invoice typed late | The cost of today stays, the price typed is today's. It was typed beside the old cost: worse beside today's, it is under Prices to check, and the message after Verify counts it | `test_a_price_on_an_older_invoice` `test_an_older_invoice_says_a_price_beside_its_own_cost` |
| Verified | Decided: not under Prices to check for the cost. Under "Change these at the register" until the register sells at it | `test_a_price_typed_on_the_invoice_is_the_items_at_verify` |
| Verify is refused (no case size, a question about the count) | No price changed | `test_a_refused_verify_changes_no_price` |
| The page after Verify | Says how many prices changed and that the register needs them too; "Check them" only when Prices to check has one of them, or a cost that went up | `InvoicePrices: after Verify it says which prices to type at the register, which %s` `test_a_price_typed_on_the_invoice_is_the_items_at_verify` `test_the_price_of_a_group_is_every_items` |
| Without the Price book Edit box | Price and margin to read. What is sent is not taken; one typed by who may stays and counts at Verify | `test_who_may_not_change_prices_changes_none` `InvoicePrices: who may not change prices reads them` |
| Without the Price book box at all | The same; a new item is priced all the same | `test_a_new_item_is_priced_by_who_verifies` |
| The item is deleted while it waits | A new item again, at the price typed, also on a line that sends some of it back | `test_a_deleted_item_comes_back_at_the_price_typed` `test_a_deleted_item_that_also_goes_back_has_one_price` |
| A new code somebody made an item of meanwhile | Its price is the price book's, not the line's | `test_a_new_code_that_became_an_item_keeps_that_price` |
| Deleted invoice, before Verify and after | No price changed; the price stays | `test_a_deleted_invoice_and_its_prices` |
| Who changed it | "Purchase invoice" in the price history, with the name | `test_a_price_typed_on_the_invoice_is_the_items_at_verify` |
| Something is scanned with the cursor in the price or the margin | It is counted, and no price changes, on no line of the group | `InvoicePrices: a scan with the cursor in %s, on %s, leaves every price alone` |
| Many price groups on one invoice | It opens as fast as with one | `test_an_invoice_opens_as_fast_with_many_price_groups` |

## What an invoice comes to
| What happens | What is right | Test |
|---|---|---|
| Goods with prices | Total cost, Total retail and the margin of the invoice under the lines | `invoiceLines: an invoice says what its goods sell for` `InvoicePrices: the foot says the cost, the retail and the margin` |
| Delivery, deposits, things for store use, tax | In none of the three | `invoiceLines: an invoice says what its goods sell for` |
| Goods sent back | Off both, at the new price of the item or its group when one is typed | `invoiceLines: an invoice says what its goods sell for` |
| An item without a price or a cost here, or one the cashier prices | Left out of both, and said how many | `invoiceLines: goods with no price yet are left out of both` |
| No goods | Nothing to say | `invoiceLines: an invoice of a delivery alone says nothing` |

## Its number, its date, its total
| What happens | What is right | Test |
|---|---|---|
| The very same number of a vendor again | Refused, whatever is answered | `test_the_very_same_number_is_refused_whatever_is_answered` `test_the_same_number_in_other_letters_is_the_same_bill` |
| Typed another way ("INV-12", "12", "Bill 12", "INV-A12" and "A12") | "Is it the same paper?" | `test_a_number_typed_another_way_is_asked_about` `test_a_number_with_letters_typed_another_way_is_asked_about` |
| Only much like it ("INV-13", "CR-12", "NOVA-7" and "VA-7") | Another paper, nothing asked | `test_another_number_is_another_paper` `test_the_letters_of_a_number_are_its_own` |
| Another number, the same day and total | Asked too | `test_the_same_day_and_total_under_another_number_is_asked_about` |
| Nothing is answered yet | Nothing is made or verified | `test_the_question_verifies_and_makes_nothing` `PurchaseInvoiceForm: closed, nothing is saved and all of it is still there` |
| "Same paper, open it" / "No, save this one too" | Opens that one / saves with every answer kept | `PurchaseInvoiceForm: shows the one there is, and opens it` `PurchaseInvoiceForm: opens it for who may only look, too` `PurchaseInvoiceForm: another one is saved, as it was pressed, with every answer kept` |
| A correction | Asked only about what it changes | `test_a_correction_is_asked_only_about_what_it_changes` |
| Its paper deleted, the number typed again | Free again | `test_a_number_is_free_again_once_its_paper_is_deleted` |
| A year that cannot be (1999, 2062) | Refused at its box | `test_a_year_that_cannot_be_is_refused` `PurchaseInvoiceForm: a due date and a payment day are held to the same` |
| More than half a year old, or ahead | Saved; Verify asks once | `test_an_old_paper_and_one_dated_ahead_are_saved` `PurchaseInvoiceForm: only Verify asks, and the total is asked about after it` |
| It does not add up to the paper | Says by how much and which line it may be; Verify asks | `PurchaseInvoiceForm: says what the difference is, and changes it` `PurchaseInvoiceForm: asks before it verifies one that does not add up` |
| Nobody typed the paper's total | Verify asks if the paper says the same | `PurchaseInvoiceForm: nothing is compared with a paper whose total nobody typed: asked too` `PurchaseInvoiceForm: the paper's answer outlives the questions after it` |

## Save, Verify, and after
| What happens | What is right | Test |
|---|---|---|
| Saved, not verified | Owed; in no stock, cost or profit | `test_nothing_counts_before_verify_and_everything_at_once_after` `test_an_invoice_counts_once_it_is_verified` |
| Verified | Stock, cost and profit at once; twice is once | `test_nothing_counts_before_verify_and_everything_at_once_after` `PurchaseInvoiceForm: a double click saves once` |
| A verified one is changed | To be verified again, its money out of the profit till then. The stock and the price book stay as they are, now and at the next Verify, and the page says so | `test_a_changed_invoice_is_to_be_verified_again` `test_changed_and_verified_in_one_save` `test_changed_after_verify_the_stock_and_the_price_book_stay` `PurchaseInvoiceForm: says that a change moves neither the stock nor a cost` |
| Two lines are corrected and the total stays | To be verified again all the same | `test_a_line_changed_so_that_the_total_stays_is_another_paper` |
| A charge turns out to be for something else | To be verified again, the money the same | `test_a_charge_that_is_for_something_else_is_another_paper` |
| Saved again as it was, or its lines in another order | Still verified | `test_the_order_of_the_lines_is_the_same_paper` |
| How it was paid changes | Still verified | `test_how_it_was_paid_is_no_part_of_verify` |
| Deleted before or after Verify | Its money goes; the stock and the price book stay | `test_deleted_before_or_after_verify` `test_after_verify_nothing_done_to_an_invoice_moves_the_stock` `test_after_verify_an_invoice_moves_no_cost` |
| Two people have it open | The second is told, nothing is written over | `test_an_invoice_changed_meanwhile_is_not_written_over` `PurchaseInvoiceForm: changed by somebody else meanwhile: says so, and stays` |
| An item is added to a verified one | Only that one comes in, and only it says a cost | `test_an_item_added_after_verify_goes_in_at_the_next_one` `PurchaseInvoiceForm: an item added to a verified one: only that one comes in` |
| Only goods sent back are left on a verified one | Not asked if all of it went back: nothing on it moves now | `PurchaseInvoiceForm: nothing on it goes in now: not asked if all of it went back` |
| Thousands of invoices, tens of thousands of stores | The list and its search read their own store alone, the newest page from an index | `test_the_list_reads_its_own_store_only` `test_every_old_invoice_is_verified_as_of_its_save` |
| Scanned while it is being saved | Said so, not lost in silence | `PurchaseInvoiceForm: says so when something is scanned while the invoice is being saved` |

## A new item on a paper
| What happens | What is right | Test |
|---|---|---|
| Nobody sells the code yet | A line at once, an item at Verify, its price decided | `test_a_new_code_becomes_an_item_when_the_invoice_is_verified` |
| Name, price or department missing | Save keeps it; Verify says what is missing | `PurchaseInvoiceForm: Save keeps them as they are; Verify asks for what is missing` `test_a_price_of_nothing_and_a_deleted_department_are_unfinished` |
| The button on its line | Asks its name, department and price, and says the margin; "Finish later" keeps what was typed | `PurchaseInvoiceForm: the button on its line asks what it is, and says what one makes` |
| Its line in the list | Has its department, price and margin too; the popup and the line say the same | `InvoicePrices: a new item has its department, price and margin on its line` |
| Several new ones | One popup after the other, round to the first; one department for all | `PurchaseInvoiceForm: one after the other, down the list and round to the first` `PurchaseInvoiceForm: one department for all of them` |
| Scanned while that popup is open | The next item; the name stays, on both its lines | `PurchaseInvoiceForm: a scan while its popup is open is the next item, not its name` |
| New on an invoice that is verified | Asked at the next Verify; no word of a Save that is not there | `PurchaseInvoiceForm: a verified one has no Save to finish a new item later with` |
| The register sold it already | Its name and price are filled in | `test_the_registers_words_for_a_code_the_price_book_does_not_have` |
| It is a bag nobody sells | "For store use": no item, until Undo ("For store use", below) | `PurchaseInvoiceForm: is for store use: no item, until Undo` |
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
| A carton linked, taken off, moved or deleted after Verify, then the date corrected | No shelf moves, and nothing is asked | `test_a_date_corrected_after_its_carton_was_set_up_another_way` |
| Deleted after Verify | Stays deleted; the past stays | `test_an_item_deleted_after_verify_stays_deleted` `test_changed_and_verified_again_after_its_item_was_deleted` |
| Verified, then more of it scanned under a code nobody knew, and that code given to it | Only what was scanned later goes in the stock and says the cost; what was in is not counted again | `test_a_code_that_turns_out_to_be_an_item_of_the_same_invoice` |
| Added again after it was deleted | As new: no old cost, price or stock | `test_an_item_added_again_as_it_was_is_new_all_the_same` `test_a_deleted_item_an_invoice_brings_back_has_no_old_figure` |
| It comes back dearer, its price typed beside the new cost | Decided: not under Prices to check | `test_the_price_typed_on_the_paper_is_decided_whatever_it_cost_before` |
| It became a carton before Verify | Its goods go on the single's shelf | `test_an_item_that_became_a_carton_before_verify` |
| Bought from one vendor, then from another | The item keeps its vendor; the new invoice says only its cost | `test_an_items_vendor_is_the_first_one_it_came_from` |
| Its vendor was deleted | Its goods and its money still count | `test_a_vendor_deleted_while_its_paper_waits` `test_a_deleted_vendor_keeps_its_invoices` |
| Its department was deleted | A new item is asked for one | `test_a_price_of_nothing_and_a_deleted_department_are_unfinished` |

## Stock
| What happens | What is right | Test |
|---|---|---|
| Nobody counted yet | No stock is shown, never a guess | `test_a_new_store_has_no_stock_until_somebody_counts` |
| Sold after the count | Comes off once, by the minute | `test_every_sale_after_the_count_comes_off_once` |
| Voids, fuel, training, a transaction left open | No sale | `test_what_is_not_a_sale` |
| Verified | Its goods go in once, on top of the last count | `test_bought_since_the_count` |
| Anything done to it after that: another quantity, by the piece, sent back, an item taken off, another date, Verify again, Delete | The stock stays, also when it was counted again since. What is wrong the person counts again | `test_after_verify_nothing_done_to_an_invoice_moves_the_stock` |
| The same paper entered twice | Counts twice; the person counts the item again | `test_the_same_paper_entered_twice_counts_twice` |
| An item that was forgotten, added after Verify, or taken off and put on again | It is new on the invoice: goes in at the next Verify; what is in already does not go in again | `test_an_item_added_after_verify_goes_in_at_the_next_one` `test_an_item_added_to_a_changed_invoice_is_asked_about` |
| The invoice is of the day of the count | Asked at Verify: before or after? Only about what is not in yet | `test_an_invoice_of_the_day_of_the_count_asks_once` `test_each_item_keeps_its_own_answer` |
| Counted between Save and Verify | Nothing counts twice | `test_counted_between_save_and_verify` |
| Dated ahead | In the stock at Verify: the goods are here. Counted today: asked, as for an invoice of today, and today is the day it names | `test_an_invoice_dated_ahead_counts_at_verify` `test_dated_ahead_and_counted_today_is_asked_about` |
| The invoices there were before this | Every shelf keeps its figure. One dated ahead goes in now, where it waited for its day | `test_what_came_since_a_count_is_written_on_it` |
| Sold before its invoice is verified | Minus until then, right after | `test_sold_before_the_invoice_is_verified` |
| A customer brings it back | One more; its cost is that day's | `test_brought_back_by_a_customer_after_the_cost_went_up` |
| A new UPC, alone or with a new single in the same save | The shelf stays | `test_a_new_scan_code_keeps_the_stock` `test_a_new_scan_code_and_a_new_single_in_one_save` |
| An item is added with how many there are | It is its first count: the stock starts from it. Left empty, nobody follows it | `test_an_item_is_added_with_its_first_count` `AddItemModal: a new item is counted with the same Save` |
| 0 is typed there | Counted: none | `test_an_item_is_added_with_its_first_count` |
| The same without a timezone | The timezone is asked in its place; sent all the same, nothing is made | `test_a_first_count_needs_the_timezone` `AddItemModal: without a timezone Add item asks for it where the count goes` |
| The item added holds another one | No box: the single is counted | `test_a_carton_is_not_counted_when_it_is_added` `AddItemModal: a carton has no count of its own` |
| Down to its number | Low at the number, not under it | `test_low_is_at_the_number_not_under_it` |
| No timezone set | Asked before the first count | `test_the_timezone_comes_before_the_first_count` `test_a_new_store_with_no_timezone` |

## A carton and its single
| What happens | What is right | Test |
|---|---|---|
| Both are sold | One shelf, counted in singles | `test_a_carton_takes_its_singles` |
| Either is bought | One cost, shared | `test_a_carton_and_its_single_share_one_cost` |
| Linked or taken off | No shelf moves; each keeps the cost and case it had, today and before | `test_linking_a_carton_or_taking_it_off_keeps_the_stock` `test_what_shared_a_cost_keeps_it_on_every_day_before` `test_a_carton_taken_off_leaves_each_its_cost` `test_a_carton_taken_off_leaves_each_its_case` |
| Linked, to a first or another single | Costs what that one does from today; the one it was linked to stays as it was | `test_linking_a_carton` |
| Linked to a single that has no cost, or whose cost box was emptied | The carton's cost is said for both, to the cent | `test_linking_a_carton` |
| The carton costs 12.34, one of the ten 1.23 | 12.34 stays 12.34, bought or typed | `test_a_carton_costs_to_the_cent_what_was_paid_for_it` |
| A price book file names the can and one of its cartons, or only cartons | What the file says of each is its cost; the ones it does not name cost what the can does, or else the first carton it names, whatever was in the file before | `test_a_file_says_what_a_can_and_its_cartons_cost` `test_the_same_file_says_the_same_whatever_came_before` |
| How many it holds was typed wrong, and is put right | No cost moves: its page shows the one it has beside the new number, and the next cost anybody says is for both again. No shelf moves either: the new number counts from now on | `test_how_many_a_carton_holds_was_typed_wrong` `test_a_typed_cost_is_the_cartons_too` `ItemPage: sends a cost typed beside another number in the carton` `test_another_number_in_a_carton_moves_no_stock` `test_a_number_corrected_on_another_single_moves_the_first_ones_shelf_not` |
| A deleted carton held an item that becomes a carton itself | It holds nothing any more: no carton is in a carton | `test_what_a_carton_may_hold` `test_a_deleted_carton_holds_no_carton` |
| The invoice is deleted after it was linked or taken off | No shelf moves | `test_an_invoice_deleted_after_its_carton_was_linked_or_taken_off` |

## Cost, and prices to check
| What happens | What is right | Test |
|---|---|---|
| Verified the first time | Each item on it costs what the paper says, from the paper's date on, also when a cost was typed since that date. No other item's cost moves | `test_an_invoice_changes_the_cost_of_its_items` `test_a_cost_typed_before_the_paper_came_is_older_than_it` `test_an_invoice_beats_an_older_typed_cost_and_a_typed_one_stays` |
| Old stock at the old cost, new stock dearer | Each day has its own cost | `test_an_invoice_verified_late_says_what_it_cost_from_its_date` `test_a_random_store_is_what_the_paper_says` |
| Anything done to it after that: another date, an amount, a cost that was missing or free, an item taken off, Verify again, Delete | No cost and no case moves, on no day. What is wrong the person puts right on the item's page, and the page says so | `test_after_verify_an_invoice_moves_no_cost` `PurchaseInvoiceForm: says that a change moves neither the stock nor a cost` `test_a_wrong_cost_is_the_persons_to_correct` `test_the_case_is_said_once_too` `test_an_invoice_that_says_no_cost_is_no_newer_one` |
| The invoice of the 22nd was really the 26th's, and one of the 24th said 2.00 meanwhile | 2.00 stays until the person types another | `test_a_date_that_was_wrong_leaves_the_cost_to_the_person` |
| An item is added to a verified invoice (or put on it again) | With its goods Verify says its cost, for its carton or single too; the others stay | `test_after_verify_an_invoice_moves_no_cost` `test_a_carton_added_to_the_invoice_of_its_single_says_its_cost` |
| An item is deleted and added again by hand, then an older invoice is verified | No invoice of before holds it back: its cost is that one's | `test_an_item_added_again_by_hand_is_a_new_one_for_an_older_invoice` |
| An older invoice typed late | Says its own days; today's cost and case are the newer invoice's | `test_an_older_invoice_typed_late_leaves_todays_cost` `test_an_older_invoice_verified_late_does_not_change_today` `test_an_older_invoice_leaves_the_case_an_item_has` |
| Typed in any order | Today's cost is the newest invoice's by its date; of one day, the one verified last | `test_the_newest_invoice_is_todays_cost` `test_the_order_they_were_typed_in_never_matters` |
| Dated ahead, and verified today | Says the cost from today, as an invoice of today; what is delivered or typed after it is newer | `test_an_invoice_dated_ahead_and_one_of_today` `test_an_invoice_dated_ahead_never_beats_a_later_typed_cost` |
| The paper comes to less than half a cent a piece | It says no cost | `test_an_invoice_that_says_no_cost_is_no_newer_one` |
| An invoice deleted, then the next one verified | Says what the item costs today, whatever its date: the cost the deleted one left is the store's own | `test_after_verify_an_invoice_moves_no_cost` `test_a_deleted_older_invoice_is_never_todays_cost` |
| A carton was bought on its own, then linked, and an older invoice of the single is typed late | The single decides: it is today's cost of both, unless a newer invoice of the single was there | `test_a_cartons_paper_from_before_it_was_one_holds_no_single_back` `test_an_older_paper_leaves_the_today_of_a_carton_linked_as_it_was` |
| The same, and it is an older invoice of the carton itself | Its own newer one was there: today's cost stays | `test_a_cartons_newer_paper_is_newer_than_its_older_one` |
| The cost box is emptied by hand | No cost, until somebody types one or the next invoice is verified, an older one too. A carton costs what the singles in it do | `test_a_cost_taken_off_by_hand_is_none` `test_a_carton_linked_with_its_cost_taken_off_costs_what_its_singles_do` `test_an_emptied_cost_is_filled_by_the_next_invoice` |
| The cost went up | The price does not change by itself; it is listed until decided | `test_a_cost_that_went_up_is_listed_until_decided` |
| A price group | One row, one decision | `test_a_price_group_is_one_row_and_one_decision` |
| The register sells at another price | Listed until its first sale at the new one | `test_a_price_not_yet_at_the_register_is_listed` |

## For store use
A person marks the line (owner, 2026-12-29); nothing is ever guessed
from its words. A cup sold with a drink is goods, not this.

| What happens | What is right | Test |
|---|---|---|
| Marked, and verified | No item, no stock; the invoice's money all the same | `test_it_is_money_on_the_invoice_and_nothing_else` `test_a_vendors_words_are_kept_whole` |
| 120 with 20 for store use, by check, bank or not paid yet | Once verified: 100 cost of goods, 20 Expenses | `test_an_invoice_of_120_with_20_for_store_use` `test_not_verified_yet_it_counts_nowhere` `test_paid_by_check_later_it_stays_on_its_own_date` |
| The same, from the register's cash | The Daily book has 120, the Retail P&L 100 and 20, verified or not | `test_the_same_one_paid_from_the_register` `test_from_the_register_it_is_split_before_anybody_verified_it` |
| The day's Cash Purchases was typed, or the register rang another figure | The two parts are what the box says, the goods first | `test_what_a_person_typed_in_the_daily_book_is_what_is_split` `test_each_day_is_split_by_its_own_invoices` `test_the_register_rang_more_than_the_invoices` |
| Tax, delivery and deposits on it | Stay with the goods | `test_tax_delivery_and_deposits_stay_with_the_goods` |
| Nothing but store use on it | No cost of goods at all | `test_an_invoice_of_nothing_but_store_use_has_no_goods` |
| Sent back | Off the total, and off Expenses | `test_sent_back_it_comes_off_the_total` `test_store_use_sent_back_comes_off_it` |
| Dated in one month, paid from the register in the next | Both parts in the month it was paid, like the Daily book | `test_paid_in_another_month_the_money_is_in_that_one` |
| Half a month and the other half | Together the month | `test_halves_of_a_month_add_up_to_it` |
| The month's goods were changed by hand, then a line is marked | It leaves the goods, and counts once | `test_a_figure_changed_before_the_mark_does_not_count_it_twice` `test_the_same_figure_said_again_knows_what_came_since` `test_beside_the_stores_other_expenses` |
| The month's goods were changed by hand, then a new invoice has bags on it | New money: Expenses go up, the changed goods stay | `test_new_store_use_takes_nothing_off_a_changed_figure` `test_an_invoice_verified_after_the_change_is_new_money_too` `test_of_two_marked_on_one_day_only_the_known_one_comes_off` |
| As much cash given back as paid out in the month | The bags are an expense all the same; the halves add up | `test_two_halves_add_up_when_the_months_cash_comes_to_nothing` |
| The day's cash is counted before its sales are there | A cash invoice alone makes no gain and no loss of it | `test_cash_counted_before_the_days_sales_is_no_gain` |
| A new code by the case, a UPC scanned into the case box, then "For store use" | It can be saved: how many a case holds is not asked | `invoiceLines: can be for store use instead: the money stays, the code goes` |
| Saved again, opened again | Still marked | `test_it_comes_back_as_it_was_and_goes_only_when_a_person_says_so` `PurchaseInvoiceForm: opens again as it was saved` |
| A charge saved before this turns out to be bags, or the other way round | The box on its line; a verified one is verified again | `test_a_line_saved_before_this_has_no_mark` `test_marked_on_a_verified_one_it_is_verified_again` `PurchaseInvoiceForm: a line saved as a charge can be marked later, and the other way round` |
| The line is left empty, or taken off | Not on the invoice | `PurchaseInvoiceForm: nobody filled in is not on the invoice, and goes under its own name` |
| An item, or a new code, sent with the mark | Refused: it is one or the other | `test_an_item_is_never_for_store_use` `test_the_mark_is_only_ever_a_persons` |
| A store that marks nothing | No such line on the Retail P&L | `test_a_new_store_with_nothing_has_no_such_line` |

## Paying
| What happens | What is right | Test |
|---|---|---|
| Not paid yet, cash, check with its number, bank | Kept, and a tab for each | `PurchaseInvoiceForm: not paid yet, until told otherwise; a check with its number` `test_invoice_list_tabs_and_a_bad_tab` |
| Something else is changed on an invoice that is paid | The payment stays as it was: how, day, check number, which cash | `PurchaseInvoiceForm: paid already (%s): another change leaves the payment as it was` |
| Cash: from the register, or other cash | Only the register's goes on the Daily book's Cash Purchases, and is counted once (every case: `api/Modules/StoreBook/SCENARIOS.md`) | `test_only_cash_is_from_the_register_and_only_a_check_has_a_number` `test_an_invoice_paid_from_the_register_is_counted_once` |
| One check for several papers | All or none, what went back taken off | `test_one_check_pays_several_invoices` `PurchaseInvoices: one check pays the ticked ones, what went back comes off it` |
| Two vendors at once, or one paid already | Refused | `test_what_a_payment_refuses` |
| The total was corrected while the popup was open | Refused, look again | `test_a_payment_is_of_the_total_the_person_saw` |
| Not paid after all | Owed again, no check number left | `test_an_invoice_made_open_again_is_not_paid_from_the_register` `test_how_it_was_paid_is_no_part_of_verify` |
| The bank feed has the same check | Counts once | `test_typed_and_bank_money_of_one_bill_counts_once` |

## The bank row that paid it
Money → Reconcile says which invoice a bank row paid, in place of
"Ignore" (owner, 2026-12-31: "map kare k yeh jo bank se paise minus huway
is invoice k ha"; his yes 2027-01-01). `Services/bank_rows.py` is the one
place that decides. **A row and its invoices belong together only while
their money is the same**; a link moves no figure of the Retail P&L, and
a store that never opens Reconcile reads the same as one that does.

What fits: the same amount to the cent (papers of one vendor on one check
as their sum, what went back taken off), 90 days before to 20 days after
the bank's day, no other check number, not paid in cash, no bank row yet.
A check number is one behind the bank's own word for a check (CHECK, CHK,
CK). **A rule is not a person, and one payment keeps back one row**: of the
rows a rule puts on an expense, before or after the invoice was entered, as
many wait as there are papers they may have paid.

| What happens | What is right | Test |
|---|---|---|
| Every kind of row (its check number, the vendor's name, only an amount) with every kind of paper (not paid, a check with or without its number, the bank, two on one check, one sent back, another number, cash), and everything that can happen to them, at a Retail store and one with both, switched off and on: every two together | What a hand-written table says: who is asked, who is joined, what the invoice says after | `test_every_row_with_every_paper` `test_no_two_values_are_left_out` |
| **By itself**: the check number and the amount are both the same | Joined at the sync, nobody asked; the invoice stays as typed | `test_the_sync_joins_a_check_by_its_number_and_amount` |
| Only the number, or only the amount; two papers or two rows it could be | Asked, never joined by itself | `test_not_sure_is_asked` |
| Two rows of that number and amount, and a rule gave one a name | Still two it could be: asked, at every later sync too. Another store's check of that number is none of them | `test_two_rows_of_one_number_stay_a_question` `test_a_row_of_another_store_is_no_rival` |
| The other row of that check number is months away, whatever invoice is saved | Asked: two rows that could be one check are two | `test_the_other_row_of_that_number_is_months_away` |
| "STORE #4721": a shop, a card, a reference | No check number: not joined by it, none written on the invoice | `test_a_store_number_is_no_check_number` |
| The first and the last day that still fit, and the day after each; with other rows of other days on the same page | In, in, out, out | `test_the_last_days_still_count` `test_each_row_has_its_own_days` |
| The bank gave money back | Fits a paper of goods sent back, by its amount | `test_money_that_came_back_fits_a_credit` `VendorInvoiceMatch: money that came back is a paper sent back` |
| An invoice that comes to nothing (goods changed for others), or has no amount yet | Not offered: nothing was paid with it | `test_a_paper_without_an_amount_is_not_offered` |
| Its very check number is there, and others come to the same amount | Only that one is asked about, and its "No" is about all of them | `test_with_its_very_number_there_nothing_else_is_asked_about` |
| Several come to the same amount | The one whose vendor the bank names is first, then the nearest day | `test_the_likeliest_is_shown_first` |
| The row came first, the invoice is typed later, or its check number | Joined when it is saved, or asked | `test_the_row_came_before_the_invoice` |
| **Yes** on an invoice not paid yet | Paid, on the bank's day, by check with the bank's number; by bank when the row has none | `test_yes_marks_it_paid_with_what_the_bank_says` `VendorInvoiceMatch: one invoice fits: Yes joins it, and Undo is on the message` |
| Yes on one paid already | Only what was empty is filled; a number, day or way a person typed stays | `test_yes_writes_over_nothing_a_person_typed` |
| **No** | Not asked again about these, nor joined by itself; a person can still pick them | `test_no_is_remembered` `VendorInvoiceMatch: No is remembered by the server, and has nothing to undo` |
| No, and a rule that waited takes the row | The message says on what the row is now | `VendorInvoiceMatch: No, and a rule that waited took the row: says where it went` |
| No on a row tagged for the daily book and not entered there, which still asks | Taken, the same | `test_no_on_a_row_that_has_a_name_but_is_on_no_book` |
| Dismissed as already handled | Asked nothing, not joined by itself; restored, a row like any other | `test_a_row_put_aside_is_asked_nothing` |
| **Picked by hand**: one vendor's papers ticked until they come to the bank's amount | Joined, whatever their dates or numbers | `test_a_person_picks_the_papers` `VendorInvoiceMatch: until they come to the bank's amount, what was sent back taken off` |
| **Several fit** | One popup with each: its vendor, numbers, day and amount; "None of these" is the No, "Another invoice" the list to tick from, Cancel saves nothing. The opened row names none of them | `VendorInvoiceMatch: several fit: see them, and pick the one` `VendorInvoiceMatch: None of these is the No` `VendorInvoiceMatch: Another invoice opens the list, on the vendor they are all of` `VendorInvoiceMatch: Cancel saves nothing` `VendorInvoiceMatch: several that fit are not one: the opened row names none, and asks once` |
| The popup was open before, and things changed since | What fits is read again before anything is shown | `VendorInvoiceMatch: an old answer is not shown: it waits for the new one` |
| Money that came in | Asked as the vendor's money back | `VendorInvoiceMatch: money that came in is asked about as money back` |
| **Nothing fits** | The row has its picker and "Find the vendor's invoice"; money in has that only when the row is opened | `VendorInvoiceMatch: nothing fits: money out has the picker and a way to the invoice` `VendorInvoiceMatch: money in is not asked on the row; its opened row has the way` |
| No vendor, or no invoice of this one | The popup's next step is "+ Add invoice" | `VendorInvoiceMatch: no invoice of the vendor, or none at all: the next step is a button` `VendorInvoiceMatch: a store with no invoice yet is told so, with no vendor to pick` |
| The list is read again while it is open, or an invoice starts to fit meanwhile | The ticks stay; another vendor starts with none | `VendorInvoiceMatch: another vendor starts with nothing ticked; the same list read again keeps the ticks` `VendorInvoiceMatch: when something starts to fit meanwhile, what was ticked stays` |
| A vendor with hundreds of them | The nearest to the bank's day, nearest on top, and how many there are | `test_of_very_many_the_nearest_are_listed` `VendorInvoiceMatch: says so when the vendor has more of them than are listed` |
| By keyboard | The popup opens on the vendor; Cancel gives the cursor back | `VendorInvoiceMatch: opens on the vendor, and Cancel gives the cursor back to the button` |
| A list does not load | Says so, with "Try again" | `VendorInvoiceMatch: offers a retry when the %s fail to load` |
| They come to another amount; two vendors; paid in cash; has its bank row already; a store's not its own; a row the bank cancelled, or answered already | Refused, with the words that say why, also when the row leaves the list; nothing changed, the ticks stay | `test_what_a_person_cannot_join` `VendorInvoiceMatch: refused: says why and keeps what was ticked` `VendorInvoiceMatch: refused: the reason is still there when the row leaves the list` `VendorInvoiceMatch: refused: what fits is asked again at once, the page behind it on closing` |
| The same yes twice, or a double click | One link | `test_the_same_yes_twice_is_one` `VendorInvoiceMatch: a second click while the first is on its way saves once` `VendorInvoiceMatch: stays shut until the list is read again, so nobody answers twice` |
| **Two people at one moment**: both answer one row, or a person, a rule, the sync and money services do | One after the other (`bank_rows.hold`, before anything is written): the second goes by what the first left there | `test_somebody_else_answered_a_moment_before` `test_every_other_answer_waits_for_the_store` `test_undo_waits_for_the_store_with_purchases_off_too` `test_a_rule_goes_by_what_the_store_holds` `test_every_pull_of_money_services_waits_too` |
| Two links for one invoice | The database itself refuses the second | `test_an_invoice_has_one_bank_row` |
| A joined row got another name, however it happened | Lets go at the next sync or answer: the invoice as before | `test_a_row_that_got_another_name_lets_go` |
| **Undo** (or another category picked) | The row asks again, the invoice reads as before the yes in every column, and the two are not joined by itself again; the page says so | `test_undo_puts_the_invoice_back` `BankCategoryCell: %s takes it off, and says what became of the invoices` |
| The person corrected the payment after the yes, then Undo | What they typed stays | `test_undo_keeps_what_was_typed_since` |
| The invoice is corrected to another total, made not paid, paid in cash, deleted; or the number it was joined by | The row asks again; the invoice keeps what the person just saved | `test_a_changed_invoice_lets_the_row_go` |
| The same, and a rule knows the row, or money services could take it | A person is asked all the same, at every later sync: on the expense it would count twice. The row says that the two no longer match, and offers nothing from last time | `test_last_time_is_no_answer_for_a_row_whose_invoice_was_changed` `test_a_row_whose_invoice_was_changed_asks_a_person` `ReconcileParts: a row whose invoice was changed says so, with the picker` `test_a_changed_invoice_and_a_money_transfer_pull` |
| Then No, or another invoice | The question is over: what a rule says counts again | `test_any_answer_ends_the_question` |
| Joined again by itself after that, and Undo | What the person saved meanwhile stays: an earlier yes is taken back once | `test_an_undo_takes_back_nothing_of_an_earlier_yes` |
| The total is put right again, and another row of that amount is on an expense | The row it was asks about it, the other one stays | `test_the_row_of_a_changed_invoice_keeps_it_from_the_others` |
| The invoice is deleted, and a rule knows the row | Goes by its rule at once: nothing counts twice. With another invoice of that check still there, a person is asked | `test_a_row_whose_invoice_was_deleted_goes_by_its_rule` |
| An invoice is saved or deleted beside a row it has nothing to do with | That row is left to the sync | `test_an_invoice_touches_no_row_it_has_nothing_to_do_with` |
| Deleted after a "No" | Nothing points at it any more | `test_a_deleted_invoice_leaves_no_answer_behind` |
| One of two papers on a check is deleted | The row asks again, the other stays paid | `test_a_changed_invoice_lets_the_row_go` |
| Only its notes, lines of the same total or its Verify | Stays joined | `test_a_change_that_is_not_the_money_keeps_it` |
| The bank cancels the row, or changes its amount | Let go; what the yes wrote is taken back, and the new row is asked about | `test_the_bank_changes_its_mind` |
| A rule puts the row on an expense, and the row names the vendor or the check of an invoice that fits | Left for a person: it would count twice. After "No", or when the invoice is gone, the rule goes on | `test_a_rule_waits_for_the_invoice` |
| The same, and only the amount fits | The rule goes on: nobody has to open Reconcile for a rent to count | `test_a_rule_waits_for_the_invoice` |
| Three rents of one amount, and one or two papers of the same | One row waits for each paper, the nearest, as many as can have one; the others are rent | `test_one_invoice_keeps_back_one_row` `test_two_invoices_keep_back_two_rows` |
| A row beside them that no rule knows | Counts nowhere yet, so it takes no paper from them | `test_a_row_no_rule_knows_keeps_nobody_back` |
| The rule took the rows before the invoice was entered, or paid by bank | One goes back to Needs you when it is saved, the nearest. After a No there, or an Undo, the next one asks | `test_a_rule_took_the_row_before_its_invoice_was_entered` `test_a_joined_row_taken_as_something_else_asks_the_next` |
| The same, and a person picked that expense; the rule is gone or says another name now; it says "Ignore"; or only the amount fits | The row stays where it is; a person can still pick the invoice | `test_a_row_an_invoice_does_not_ask_back` |
| A rule took them while Purchases was off | On again, at the next sync, they ask. One on a line of money services' P&L stays there | `test_what_a_rule_did_while_purchases_was_off_asks_again` `test_what_money_services_took_while_purchases_was_off_stays_theirs` |
| Both, and the daily book has a typed check of that amount too | Two rows wait, one for each | `test_an_invoice_and_a_typed_check_keep_back_a_row_each` |
| A rule that says "Ignore" | Goes on, as before: it puts nothing on the statement | `test_a_rule_that_counts_nowhere_goes_on` |
| A row on an expense or "Ignore" from before | Stays; the person opens it and picks the invoice, and it counts once | `test_a_row_with_another_answer_can_be_joined` |
| What was picked last time for the same words | Not offered while an invoice fits, and never for a numbered check while Purchases is on: "CHECK 1046" names nobody. Last time an invoice: nothing is offered, never what it was before that | `test_last_time_it_was_an_invoice` `test_last_time_is_not_offered_while_an_invoice_fits` `test_a_check_is_not_what_the_last_one_was` `test_a_transfer_an_invoice_fits_is_one_question` |
| **Joined**: on Reconcile, and on the invoice's own page | The row names the vendor and the invoices, each a link; the invoice says "In the bank" with the way to the row, and only the words to who may not see the bank rows' page | `VendorInvoiceMatch: opened: each invoice once, with its link, and Undo` `PurchaseInvoiceForm: says which bank transaction paid it, with the way there` `test_the_way_from_the_invoice_finds_the_row` |
| An answer on Reconcile, or a saved invoice | The other page reads it at once, not half a minute later | `VendorInvoiceMatch: an answer: the bank, the invoices, and the invoice somebody had open` `VendorInvoiceMatch: an invoice saved: Reconcile, which asks about it then` |
| **The Retail P&L**: the same store with every row joined, and none | The same to the cent, every line and day | `test_the_profit_is_the_same_joined_or_not` |
| A store with no bank, or none of it opened | Enters, verifies, pays and deletes as before | `test_a_store_without_a_bank_notices_nothing` |
| **Waiting for the bank**: a check written and not seen yet | One line for each check, its papers' sum, with the way to its invoice; waiting for 20 days, then "Not seen"; gone when it is joined | `test_checks_written_wait_for_the_bank` `ReconcileParts: a check written to a vendor waits here, with the way to its invoice` |
| Looking for one check among the waiting ones | The list's own search finds it by its number or its vendor; sorted by What, one vendor's checks stand together | `ReconcileParts: finds a waiting check by its number or its vendor, and sorts by who` |
| Checks from before the bank was connected, or older than 90 days; cash and bank payments | Not there | `test_checks_written_wait_for_the_bank` |
| **Money services only** | Nothing new: no question, no word of it, no category, and no invoice is read | `test_a_money_services_store_sees_nothing_new` |
| Both, and a daily book entry or a returned check fits too | Never joined by itself; the person sees both and picks | `test_a_row_that_fits_both_is_picked_by_a_person` |
| Both, and an ACH pull of the same amount | Not taken on the amount alone | `test_an_ach_pull_leaves_it` |
| Both, and a pull that waits for a person about its amount | The pull is asked first | `test_a_pull_that_waits_for_a_person_is_answered_first` |
| Purchases switched off, then on again | The link is not shown and not lost; on again it reads as before | `test_switched_off_and_on_again` |
| Who may see Reconcile and not Purchases | The row asks plainly: no vendor, no number, no amount of an invoice leaves the server | `test_who_may_see_and_who_may_say` |
| Who may not change Purchases | Cannot join, and cannot undo what changes an invoice: a joined row is there to read. On one that asks: who answers it, and the category picker for when it was something else | `test_who_may_see_and_who_may_say` `BankCategoryCell: is read only for who may not change Purchases, while it is on` `VendorInvoiceMatch: who may not change Purchases says what else it was, or leaves it` `VendorInvoiceMatch: who may only look is not told what to do` |
| Another store's row or invoice | Not there | `test_another_stores_rows_and_invoices` |
| Who said it | Every yes, No and Undo is in the audit log, with the invoices | `test_every_answer_is_in_the_audit_log` |
| In Spanish | Every word | `VendorInvoiceMatch: reads in Spanish` |
| The category "Vendor invoice" by itself: the picker, a rule, a request | Not offered and refused: only an invoice gives it | `test_the_name_is_only_given_by_an_invoice` |
| The store is deleted; the migration run twice | All of it goes; nothing more | `test_the_links_go_with_the_store` `test_the_table_is_made_once` |
| Random stores, the bank and the papers in any order, against a notebook | Each dollar once, each link whole | `test_a_random_store_and_its_bank` |
| A store with years of both | The page and a save ask as many queries as at a small one | `test_years_of_rows_ask_no_more_queries` |

Known, and left so:
- The bank's amount is the invoices' to the cent. A bank fee or a
  discount on top: the invoice is corrected to what was paid, or the row
  takes "Ignore".
- One invoice paid with two checks is not joined: each row takes
  "Ignore", the invoice counts.
- A person, or a rule that is gone since, put a row on an expense before
  its invoice was entered: both count until somebody opens the row under
  Done and picks the invoice, as it was before Reconcile asked.
- A joined invoice put to another total and back again: the yes is over,
  so what it wrote (paid, the day, the number) is the person's own by then.
- A fuel bill is not entered in Purchases; its row stays "Fuel Bought".
- How the banks of real Retail stores write a check, with its number or
  without, was not seen yet (2027-01-01): without it, one click answers.

## Who
| What happens | What is right | Test |
|---|---|---|
| May enter, may not verify | Sees Save only; the bell tells who may | `test_verifying_is_a_box_of_its_own` `PurchaseInvoiceForm: without the Verify box a correction goes back to To verify` |
| May only look | Opens an invoice to read it; no Add, no Pay, no boxes | `PurchaseInvoices: a reader reads and opens one: no Add, no Pay` `PurchaseInvoiceForm: sees what came, how many and for how much; no box and no Save` |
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
| Each of the 19 things one can do to a product or an invoice, right after each other one, mostly to the same item or invoice: all 361 pairs, none of them refused or with nothing to do. The test keeps its own notebook (counted, came, sold) and asks the app nothing | `test_whatever_is_done_after_whatever` `test_no_two_steps_are_left_out` |
| Random stores: products made, joined, recoded, sold and deleted between invoices. After each step the cost of every item, on each of nine days, is what a notebook of what was said gives | `test_products_and_invoices_never_harm_each_other` |
| Years of invoices, or one saved again and again: as fast as the first, and nothing piles up | `test_years_of_invoices_do_not_make_it_slow` `test_saving_it_again_and_again_adds_nothing` |
| Random stores against a paper that shares no code with the app | `test_a_random_store_is_what_the_paper_says` |

## Known, and left as they are
- The computer dies before Save: what was typed is gone (there is no draft).
- One item has one barcode; a second one is another item. A paper that
  prints the code of the outer box is typed or scanned by the item's own.
- An invoice puts its goods in the stock and says an item's cost and
  case once, at its first Verify. A wrong date, amount or quantity put
  right on it later reaches neither, and Delete takes nothing back: the
  person counts the item again, or types its cost, on the item's page
  (owner, 2026-12-28: "human error jo ha woo human hi theek kare"). The
  days gone by keep the cost they had. An item taken off a verified
  invoice and put back on it goes in the stock a second time.
- An invoice saved before costs had dates (25 December 2026) says its cost
  when it is verified again. No store has one.
- A price kept at a cost that was typed wrong counts as decided at it.
- Another number in a carton counts from now on: what came and what sold
  by the old one stays. A new count puts it right.
- An item with "Cashier types the price" that is deleted while its goods
  wait comes back with a price of its own: tick the box again.
- A cost is in whole cents: bought at under half a cent a piece, the single
  keeps the cost it had and the carton gets its own.
- A box of mixed items is one line with words, or typed item by item.
- An invoice paid and then corrected to another total stays paid: the
  person changes how it was paid.
- Not tried: a real scanner at a real counter.
