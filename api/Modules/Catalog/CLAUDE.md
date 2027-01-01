# Catalog — the price book (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/PriceBook.tsx` (the lists),
> `frontend/src/routes/ItemPage.tsx` (one item),
> `frontend/src/components/AddItemModal.tsx` (a new one), the form of both
> (`frontend/src/components/ItemForm.tsx`,
> `frontend/src/components/ItemFormCards.tsx`,
> `frontend/src/lib/useItemForm.ts`),
> `frontend/src/components/ItemLists.tsx` (categories, price groups:
> their tab and popup), `frontend/src/routes/ItemListPage.tsx` with
> `frontend/src/components/ItemPicker.tsx` (one of them, with its items),
> `frontend/src/routes/PurchaseInvoices.tsx` with
> `frontend/src/components/PayVendor.tsx` (the vendors' bills),
> `frontend/src/components/VendorInvoiceMatch.tsx` (the bank row that
> paid one, on Reconcile),
> `frontend/src/routes/PurchaseInvoiceForm.tsx` with
> `frontend/src/components/InvoiceScan.tsx`,
> `frontend/src/components/InvoiceNewItem.tsx`,
> `frontend/src/components/InvoiceScanned.tsx`,
> `frontend/src/components/DepartmentPicker.tsx`,
> `frontend/src/components/InvoiceView.tsx` (who may only look),
> `frontend/src/components/InvoiceLines.tsx`,
> `frontend/src/components/InvoiceLine.tsx` (one line),
> `frontend/src/components/InvoiceSums.tsx` (its foot) and
> `frontend/src/lib/invoiceLines.ts` (one of them),
> `frontend/src/components/StockTab.tsx`,
> `frontend/src/routes/CountStock.tsx`,
> `frontend/src/components/ItemStockCard.tsx` (how many are left),
> `frontend/src/components/PriceChecksTab.tsx` (prices to check),
> `frontend/src/routes/SuperadminProducts.tsx` and
> `frontend/src/api/catalog.ts`.

**Before a change here: `SCENARIOS.md` beside this file.** Every scenario
of products and invoices, what is right, and the test that holds it. A
new case is a row there first. Then plant a fault in the changed code:
a test nobody can make red holds nothing.

## The one name: UPC
The number under the bars is the **UPC** on every Retail screen, in the
server's sentences, in the imports and in both languages (owner,
2026-12-28: "kahi per barcode kahi per upc kahi per scan code"). Never
"scan code" or "barcode". The box on top of a page (`<FindItem>`) only
finds: a scan, a UPC or a part of a name, with the items under it to
click. An item's own number is the "UPC" box of its form, first in "Item
details", filled on Edit, with Copy; another item's is refused there, and
nothing typed is lost by finding another item without a question. The
rest of what is the same on every Retail page: UI-STANDARDS §7b "Retail".

## Two tables: the product and the store's item
- `retail_product` is shared by every store: code, name, size.
  `retail_price_book_item` is the store's own: price, cost, department,
  vendor and the rest. A product never holds a price, and nothing says
  which store sells what.
- **5 characters or more is shared, 1 to 4 is the store's own**, and no
  code is refused for its length (`Services/barcodes.py`, the one place
  a code is read).
- The first store to bring a code names it. Only the superadmin
  corrects it, on System → Products (`Services/product_admin.py`): a new
  name reaches the store items still carrying the old one, "Checked" is
  the platform's own mark, a deleted product is not made again by a scan.

## The boxes of an item (owner, 2026-12-25)
"Jo Gilbarco mein hain wahi rakho, aur baki jo kaam ki hain, jese case
unit." The register's boxes are Passport's Item Maintenance; the back
office adds only what buying and pricing need. **A new box needs
Gilbarco's screen or the owner's word.**

- Gilbarco's: UPC, name, receipt name, department, price, cashier
  types the price, price group, unit of measure, sales tax, minimum age,
  EBT, discountable, quantity allowed / required, return price, linked
  item, product code (NACS), for sale.
- The back office's: category, vendor and its item number, size, units
  in a case, case cost, discount and rebate, unit cost, margin goal,
  what it is a pack of, low stock at, and on Add item "In stock now" (its
  first count, `in_stock` on the create; empty = nobody counted).
- **The vendor's own number for an item finds it** where a person types it
  (`by_hand` on the lookup, every search), never where a scanner sends
  it: a UPC comes first, and a number two items have is nobody's. On an
  invoice it is its vendor's (`vendor_id`), else of an item with none.
- Left out on purpose: kitchen print, blue law, NACS category,
  ingredients, shelf tag text, sale type, online price, taxing a
  discounted item (another back office's own); Passport's Fee, Item type
  and Pricing method.

## Add item is a popup, a saved item is a page
Owner, 2026-12-30: "medium ya large popup mein kholwa du aur page nahi
khule, takay usko redirect nahi hona phare". `AddItemModal` opens over the
page that asked: Price book, a category or price group, Count stock, an
open item. It has all the boxes above, and nothing in it leaves the page:
a UPC that is an item already says whose it is, with "Open". Closing it
asks when something was typed. **What was scanned and is in no box yet is
the next item**, whenever it came: before Save, while it saves, or at the
question about the group's price. The popup stays for it, and nothing
closes in the middle of a scan (`afterScan`, `useScanner.ts`). While it
saves only a scan is heard, all else is `inert`. What was asked about is
kept in one place for the popup and an open item's page (`asked`,
`useItemForm.ts`): it is answered once the save is settled, never during
it. An item that is there
keeps its page, for its purchases, price history and stock. An invoice's
new item has its own short popup (`InvoiceNewItem.tsx`).

## A category or price group is a page with its items
Owner, 2026-12-25: "wahi per reh kar items add nahi kar sakte aur wahi
per nahi dekh sakte ... bar bar back and forth jana parta hai". So
nobody leaves the page to fill one:

- It says how many items it has (a group: and the price they share) and
  lists them. A new one opens on that page, ready for the first scan.
- Three ways in: **scan** (added at once), **Choose items** (the whole
  price book, tick many, untick to take out, one Save), **+ Add new item**
  (the Add item popup with the list picked). An unknown code
  offers the third. "Take out" is on every row.
- `change_items` / `change_group_items` (`Services/item_lists.py`) do it
  all or nothing. An item is in one category and one price group, so one
  that joins leaves the other. A group with no item has no price: the
  new items bring it when they agree, else the person types it. An item
  taken out keeps its price.

## Purchases: a vendor's paper invoice (owner, 2026-12-26)
Two steps, like the paper: somebody enters it, somebody compares it.

- **It counts once it is verified** (`Services/invoices.py`). Until then
  its goods are not in stock, its costs are not the items' and the
  Retail P&L names it under "Not counted"; it is owed and can be paid
  all the same. Verify is a box of its own (`purchases_verify.update`)
  on top of Purchases Add / Edit; the bell counts what waits
  (`purchases.to_verify`).
- **A new one goes in step by step** (owner, 2026-12-28: "manual dalo ya
  scan kar k phir sub ek sath scan karne k bad table ajaye"): what the
  paper says; then **Scan** or **By hand** (the list at once); then the
  list with every cost filled in, and Save. A saved one opens whole, and
  "Scan many at once" goes to the scanning. The lines are one component
  through all steps (`InvoiceLines`, `view`), so a scan counts at every
  step and a lookup still on its way arrives in the next one.
- **The scan step only scans** (owner, 2026-12-30: "bs nechai row ajaye
  kuch check nahi karo k product ha k nahi", "next k button per dekh leve
  k kon se product ha aur kon se nahi"). A scan is a row at once: the UPC,
  how many, a cross (`addRow`). The same UPC again is one more. Nothing is
  looked up, scanned or typed (`asTyped` of the find box), so nothing
  waits, and no internet stops nobody. **"Next"**
  asks for all of them in one question (`POST /products/lookup`; as many
  queries for a thousand as for ten) and opens the list: what is known has
  its name and cost, what is not is a new item with its button
  (`lookedUp`). It could not ask: it says so and the rows stay. **"Back"**
  in the list goes to the scanning with everything typed: a wrong UPC is
  put right there ("Edit", or a scan while its box is open: `recoded`; what
  a person typed off the paper stays, what the wrong item said, its case
  size too, goes), and
  Next asks only for what is new.
- **When two rows of one item are one**: a row nobody typed anything on is
  only scans, and goes where the next scan would (`scanGoesOn`). One with a
  unit, a case size or a cost off the paper stays a row of its own; "Next"
  makes it one only with a line that says the very same (`saysTheSame`). So
  cases and pieces are never added up, a typed figure never comes to
  another line, and the order of the rows changes nothing.
- **Two UPCs are two products, always** (owner, 2026-12-27, and again
  2026-12-30: "do alag upc ha toh woo alag hi product count honga"): two
  rows and two lines, never joined, also where the store linked a carton
  to its single. Only one barcode printed two ways (a can's eight digits
  and the twelve on its case) is one line after "Next", as it is one item
  in the price book.
- **Save refuses nothing that is only unfinished**: a new item without
  its price, a case without its size, an item list that does not add up.
  Verify asks for each, one at a time. A difference with the paper's
  total is asked about, never blocked; so is a total nobody typed.
- **The same paper twice counts twice**: the very same number of a vendor
  is refused; one written another way (`_bare`), or the same day and
  total under another number, is asked about (409 `same_invoice`,
  `another_paper` on a yes). A correction is asked only about what it
  changes.
- **A date**: a year that cannot be is refused (`_day_of`, `couldBe`);
  more than half a year old, or ahead, Verify asks once (`dateDoubt`).
- **Nothing to pay is not "Not paid yet"** (`is_to_pay`): free goods, $0.
  A credit memo printed without a minus is one all the same, its tax too,
  also with a fee for taking the goods back on it (`isCredit`,
  `signedPaper`, `signedTax`): once it adds up or is verified. **Saved
  with its minus, it keeps it**: opened again its boxes show what was
  saved, and no plain Save makes a bill of it. An unfinished paper is
  saved as typed: goods sent back that were scanned first make no credit
  (only a tax whose total nobody typed yet loses the minus again,
  `taxInItsBox`). On a credit, goods sent back that nobody scanned yet
  are "missing", not "too much" (`gapWords`). An invoice all of which
  went back is asked about once at Verify: "Sent back" left on for a
  delivery matches the paper and takes its goods off the stock.
- **An item deleted while its goods wait is a new item again** on that
  invoice (`Services/waiting_lines.py`), filled from the deleted one;
  goods that only went back bring nothing back. A page that still
  shows the item has no box for what is missing: it says to remove the
  line and scan it again.
- **A verified invoice that is changed is to be verified again**: its
  vendor, number, date, tax, total or lines. Till then it is out of the
  Retail P&L; the stock and the price book stay as they are. Payment, due
  date and notes are outside it. Changed and verified in one save it never
  stops counting.
- **The stock and the price book hear an invoice once, at its first
  Verify** (owner, 2026-12-28: "invoice delete ho toh stock per koi asar
  nahi hona chiya", "human error jo ha woo human hi theek kare. bs apni
  functionality sahi chalni chiya"). Nothing done to it after that moves
  either; the page says so while a verified one is being changed
  (`invForm.movesNothing`). So there is no Undo on Verify: it would undo
  neither. The same paper twice counts twice, once the person said it is
  another one.
- **The total is the paper's.** Nobody types a subtotal: the lines and
  the tax add up beside it, and the difference is explained where it can
  be ("That is one case of Cola", `explainGap`).
- **A roll and the can in it are two items** (owner, 2026-12-27), each
  with its own barcode, price, margin, cost and stock. What is scanned is
  what the paper prints; nothing looks for a can inside a box. A person
  may still link the two (`pack_of_item_id`, below).
- **One box takes everything in**: a scan, a typed number, or a part of
  the name picked from the list. The same UPC twice is two; the last
  one scanned stands on top. "Sent back" turns the next scans round,
  with plus figures on a line of its own.
- **A UPC nobody sells yet is a line of the list like any other**
  (`new_code`), and becomes an item at Verify
  (`Services/invoice_lines.py`, `make_new_items`). Its
  line has one button, "Add as a new item": a popup asks its name,
  department and price, then goes on to the next new one ("Next new
  item"), and may be left for later. A department that is not there is
  added there ("+ Add department"). Verify opens the popup by itself. Its
  boxes are filled from the register's newest sale of it where there is one
  (`Services/register_items.py`). Until then nothing is in the price
  book. A delivery or a deposit is a charge: a line with words and no
  item, in the cost of goods and never in stock.
- **What the store uses itself is marked "For store use"** (owner,
  2026-12-29; `PurchaseInvoiceLine.store_use`): bags, cleaner, receipt
  paper. In the popup of a scanned code, with "+ Add something for store
  use", or with the box on a line that has no item. A mark is a person's
  word: never guess it from a line's words, never put it on an old line.
  It is no item and in no stock; the Retail P&L puts its money in
  Expenses (`RetailPL/CLAUDE.md`).
- **Nobody needs a scanner** (owner, 2026-12-28): an item is found by a
  part of its name or by its number, and one the price book does not have
  goes in with "+ Add new item" in the list (`InvoiceNewItem.tsx`): its name and number,
  its department and price there or later. A number that is somebody's
  says whose; it makes nothing twice.
- **How it was paid** (`paid_how`): cash, check (with its number) or
  bank; empty on an invoice paid before the question existed. Cash asks
  which cash: only the register's own is in the Daily book, where it
  fills Cash Purchases on the day it was paid (`follow_invoices`; every
  save, payment, Undo and delete calls it). An invoice paid any other
  way is never shown there (owner, 2026-12-29).
  `Services/invoice_payments.py` lists what is owed per vendor and pays
  several invoices of one vendor at once, all or none, what went back
  taken off.
- **The bank row that paid it** (`Services/bank_rows.py`, owner,
  2026-12-31: "map kare k yeh jo bank se paise minus huway is invoice k
  ha"): Money → Reconcile joins a check by itself when its number and its
  amount are an invoice's and nothing else could be it; anything less is
  a question there. A yes pays an open invoice and fills only what nobody
  typed; Undo takes back just that (`gave_*` on `InvoiceBankLink`). **A
  row and its invoices are joined only while their money is the same**:
  every save, payment, delete and sync asks (`follow`, `after_sync`), and
  a row that lost its invoice that way waits for a person. **A rule is no
  person**: what it put on an expense asks again when an invoice is that
  money (`ask_again`), what a person picked stays. Whoever gives a bank
  row an answer holds the store first (`hold`). No figure of the Retail
  P&L reads a link, and nothing on any page waits for one. The bank's page
  is shared, the link is Retail's own: asked for only while Purchases is
  on, kept and not shown while it is off, and a row that money services
  could want too is never joined by itself.
- No photo of the paper (owner, 2026-12-26): it is scanned or typed.
- **Every flow has its button** (owner, 2026-12-28: "koi flow miss nahi
  ho functionality puri ho"): SCENARIOS.md "Everything a person does
  there" lists them, by scanner and by hand. The list is asked by tab, by
  words and by the invoice's date; who may only look opens an invoice to
  read it; Verify leads on to the prices to check, and an item's name on
  a verified invoice to its page, where a wrong cost is put right.
- **Nobody writes over what somebody else saved**: the page sends when
  the invoice it shows was last saved (`seen_at`), a payment the total
  the person saw; changed since, the server refuses (409). The page
  keeps the invoice as its boxes were filled from it, whatever is read
  again behind them. A phone in the stockroom and the desk can have one
  invoice open.
- **A code is read as it is printed** (`clean_code`): dashes, blanks and
  a missing check digit are the paper's; a code the store made up (with
  letters, or under 8 digits) keeps its dash. Every search asks
  `Services/search.py` (`item_says`; `code_says` for the register's sales,
  Item movement and Transactions), which finds a code halfway too.
- **A short barcode (UPC-E, 8 digits on a can) becomes the item of its
  12 digits** (`code_in_full`), from an invoice or by hand: the register
  sends the 12, so under the 8 its sales would never leave the stock.
  One in ten of the 8-digit codes a store makes itself reads as one too:
  a code the register sold as it is keeps its 8 digits, and a sale is
  found under either (`whose_sales`).

## A line: what it cost, and what the customer pays (owner, 2026-12-29)
"Case Disc dikhao", "margin kese pata chalegi". The names are UI-STANDARDS
§7b's: Unit cost, Case cost, Case discount, Total cost, Retail price,
Margin %, Profit.

- **The discount is its own box** (`discount_cents`), off each case or
  each one. `unit_cost` stays what the paper asks before it; the total is
  quantity × what is left. The item keeps both, case cost and case
  discount. A total typed says the case cost; of the two, the one typed
  last stands when the discount is typed after it.
- **What one costs is over all its lines** (`costsOfOne` on the page), as
  Verify makes it: a free case beside a paid one makes both cheaper, and
  a carton and its single have one cost.
- **The retail price is decided on the line**, beside the cost that made
  it a question: price and margin fill each other, with what the item
  made before ("was 20%") and the price ending in 9 that keeps it, or that
  reaches its margin goal. Untouched, nothing changes.
- **It is the item's at Verify, once** (`new_price_cents`, `put_prices`):
  for the whole price group, noted as "Purchase invoice". The line forgets
  it then. Another cost never moves the price, only the margin.
- **It is decided beside the cost the person saw** (`costs_said`), nothing
  else: when it costs more today (an older paper, typed late), or an item
  of the group on no line is sold at a loss or under its goal by it, that
  one is under Prices to check. One that waited there already waits until
  the price makes as much of it again. The items of a group can have two
  prices in the price book (the register raises only what it sold), so a
  price nobody typed is never copied from one line to another.
- One item, or one group, has one new price on the invoice or none. The
  page keeps it on EVERY line of them (`LineDraft.price`, 0 = none), also
  on goods sent back or in the stock: `asksPrice` decides which show and
  send it (`priceNow`, `isPriced`), never the figure itself.
- No price on goods sent back, on a line that is in the stock, on what
  the cashier prices. Who has no `catalog.update` reads price and margin;
  the server drops one they send (`may_price`). A new item is priced by
  whoever verifies it.
- The register is changed by hand: after Verify the page says how many.

## Cost, stock and the price (owner, 2026-12-25)
- **A line is bought by the case or each**: its quantity and cost count
  that, and a scan counts one case. How many are in a case is the item's
  own number, filled in on the line and open there.
- **An invoice says what its items cost once: at its first Verify**
  (`put_costs`; owner, 2026-12-28, for the third time: "item aur uski cost
  ka invoice se koi lena dena nahi ha"). Scan the paper, change the cost
  that differs, Verify: that is the item's cost from the paper's date on
  (`Services/item_costs.py`, `ItemCost`; a sale of March is costed at
  March's cost). After that nothing done to the invoice moves a cost or a
  case, on no day: another date or amount, an item taken off, a second
  Verify, Delete. **What a person typed wrong the person puts right on the
  item's page. No column, table, sum or rule that repairs it**: there
  were 13 such columns and 250 lines of them once.
- **The last thing said counts**, and that is the whole rule: a cost typed
  from today on, an invoice's from its own date on. Two cases need a word.
  Typed after the paper's date but before its Verify: the paper is said
  last, so it is today's cost too. A newer invoice of the item (for a
  carton: its own or its single's) was verified already: an older one typed
  late says its own days only, not today, and leaves the item's case. An
  item an invoice makes or brings back always gets its cost there. A
  deleted invoice's cost is the store's own, as if typed.
- **An item's case** (how many it holds, its price, its discount) is
  written with the cost (`_put_case`). Bought by the piece says nothing
  about the case.
- **A carton that a person linked to its single shares one cost with it**:
  bought or typed on either, both have it, each by how many it holds
  (`share_cost`). Linked, or its cost box emptied, it costs what the
  singles in it do; a single without a cost takes the carton's. Another
  number in it moves no cost: the page shows the one it has beside the
  number. Taken off, or its single deleted, each keeps what it has.
- **A cost that is sent was typed by a person; the server never guesses.**
  What the item's form fills in itself (single x units, or the last item's
  cost with "Repeat last values") it does not send for a carton, and of
  an open item it sends only what was changed on it (`changesOf`), so a
  cost that moved meanwhile is not typed back.
- **Nothing scanned is lost**: the invoice is not saved from the list
  while a scan is on its way or could not be looked up; an unknown code scanned twice is
  two, and a scan counts wherever the cursor is, changes no box it was
  typed into and answers no popup (`useScanner`). A scanner that stops
  for a moment inside a code still gives the whole one, never half of it.
- **No price changes by itself.** A higher cost whose price nobody
  decided on the invoice puts the item under
  Price book → Prices to check with a price ending in 9
  (`Services/price_checks.py`): the person takes it, types another or
  keeps the old one. The bell says so (`price_book.cost_up`). The same
  tab lists prices the register does not have yet; that row goes with
  the first sale at the new price.
- **Stock starts with a count** (`Services/stock.py`), item by item,
  never the whole store: last count + bought since − sold since. Sales
  are worked out from the register's lines, matched to the count by the minute,
  so a store without a timezone is asked for it before its first count.
  **What came in is added to the count once** (`put_in_stock`,
  `ItemCount.received`), when its line is verified for the first time
  (`shelf_item_id` says that it is in, and whose stock it went in): not
  what the count had already, a paper of before it. Of the very day of the
  count, Verify asks: before the count, or after it (409
  `counted_same_day`)? **Setting an item up another way never changes how
  many are left** (`keep_shelves`: a new UPC, a carton linked, taken
  off, deleted or holding another number, and the shelf of any item whose
  barcode the code may be read as, `_near`): what sold the old way stays on
  the count (`sold_before`). Low = at the number or under it.
- **A carton is its own item** with its own code and price
  (`pack_of_item_id`, `pack_units`); it shares the single's stock and
  cost, counted in singles, bought or typed by hand (`share_cost`).
- Where an item was bought, from whom and for how much needs the
  Purchases box (`purchases.read`), on the item's page too.

## Rules
- **An item follows its department** for tax, age, EBT, discount and
  product code: NULL in the column = the department's. The page says
  what that is ("Taxable · 8.25% (like Drinks)"). `taxed` in the
  answer is what the register does in the end.
- **The items of a price group cost the same.** Joining one takes its
  price. A new price on one item is a new price for all: the server asks
  first (409 `price_group`, `GroupPriceQuestion`) and the page sends
  `price_whole_group` on a yes.
- **Every new price or cost is noted** (`Services/prices.py`,
  `set_price_and_cost`): what, who, where. Never set `price_cents` or
  `cost_cents` another way.
- **A price changed at the register changes the item**
  (`Services/register_prices.py`); an older sale that arrives late does
  not. The register adds no item.
- Case → unit cost → margin is worked out on the page
  (`frontend/src/lib/itemPrice.ts`) and saved as plain figures. The case
  fills the cost until a person typed another. Who says it is worked out
  from the boxes as they stand (`costOf`, `withChange`): the person, else
  the case, else a carton's singles, else what the item came with; never
  a figure half typed on the way. A rebate never changes the cost; a
  suggested price ends in 9.
- An item made by a purchase invoice, or brought back by one, has its
  name, department, price, vendor and case from there; the rest waits on
  the item's page. Its price was typed beside its cost, so it is decided.
- Deleting is `catalog.delete`, off for every store until the platform
  turns it on. A deleted item comes back when its barcode is added again,
  by hand or by an invoice, as if it were new: a cost, case or price
  decision typed before is none of its own any more. Added without a
  cost, it has none until one is typed or an invoice is verified.
- **One barcode is one item**, however it is written: first zeros, check
  digit, the short 8 digits or the 12 they stand for (`keys_of`, the one
  rule; `spellings` is its other side, and each must be found from the
  other). On one invoice the codes that read one way go first, whichever
  was scanned first. Add, a new UPC, an invoice, a lookup and the
  price file of another program all find the item that has it
  (`items_by_barcode`), a live one before a deleted one. Two would share
  out its stock and its sales. Only a short code the register sells as it is stands for itself:
  the store made it up (`sold_as_they_are`). A new UPC is refused
  where another item has the barcode, a deleted one too, unless this is
  the live one of that barcode: then a deleted row with that very code
  takes its old one (`_take_code`).
- **Whose sale a register code is has one answer** (`whose_sales`): the
  item whose own code it is, else the one written another way, else the
  one typed in without its first zeros, else the one whose short 8 digits
  or 12 it is, the older item first. A deleted item's own code comes before
  the last two guesses: the register sends a real short barcode as its 12
  digits, so the 8 are a code the store made. Which items may be meant at
  all is `near_codes`. Stock, the register's price, the cost on
  Transactions and Item movement all ask it (`items_sold`); none matches a
  sale by the bare code.
