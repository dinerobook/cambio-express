# Catalog — the price book (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/PriceBook.tsx` (the lists),
> `frontend/src/routes/ItemPage.tsx` with
> `frontend/src/components/ItemFormCards.tsx` (one item),
> `frontend/src/components/ItemLists.tsx` (categories, price groups:
> their tab and popup), `frontend/src/routes/ItemListPage.tsx` with
> `frontend/src/components/ItemPicker.tsx` (one of them, with its items),
> `frontend/src/routes/PurchaseInvoices.tsx` with
> `frontend/src/components/PayVendor.tsx` (the vendors' bills),
> `frontend/src/routes/PurchaseInvoiceForm.tsx` with
> `frontend/src/components/InvoiceLines.tsx` and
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

- Gilbarco's: scan code, name, receipt name, department, price, cashier
  types the price, price group, unit of measure, sales tax, minimum age,
  EBT, discountable, quantity allowed / required, return price, linked
  item, product code (NACS), for sale.
- The back office's: category, vendor and its item number, size, units
  in a case, case cost, discount and rebate, cost of one, margin goal,
  what it is a pack of, low stock at.
- Left out on purpose: kitchen print, blue law, NACS category,
  ingredients, shelf tag text, sale type, online price, taxing a
  discounted item (another back office's own); Passport's Fee, Item type
  and Pricing method.

## A category or price group is a page with its items
Owner, 2026-12-25: "wahi per reh kar items add nahi kar sakte aur wahi
per nahi dekh sakte ... bar bar back and forth jana parta hai". So
nobody leaves the page to fill one:

- It says how many items it has (a group: and the price they share) and
  lists them. A new one opens on that page, ready for the first scan.
- Three ways in: **scan** (added at once), **Choose items** (the whole
  price book, tick many, untick to take out, one Save), **+ New item**
  (the item page with the list picked; Save comes back). An unknown code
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
  vendor, number, date, tax, total or lines. Payment, due date and notes
  are outside it. Changed and verified in one save it never stops
  counting.
- **The total is the paper's.** Nobody types a subtotal: the lines and
  the tax add up beside it, and the difference is explained where it can
  be ("That is one case of Cola", `explainGap`).
- **A roll and the can in it are two items** (owner, 2026-12-27), each
  with its own barcode, price, margin, cost and stock. What is scanned is
  what the paper prints; nothing looks for a can inside a box. A person
  may still link the two (`pack_of_item_id`, below).
- **One box takes everything in**: a scan, a typed number, or a part of
  the name picked from the list. The same item twice is two; the last
  one scanned stands on top. "Sent back" turns the next scans round,
  with plus figures on a line of its own.
- **A code nobody sells yet is a line at once** (`new_code`), and becomes
  an item at Verify (`Services/invoice_lines.py`, `make_new_items`), its
  boxes filled from the register's newest sale of it where there is one
  (`Services/register_items.py`). Until then nothing is in the price
  book. A delivery, a deposit or a paper bag is a charge: a line with
  words and no item, in the cost of goods and never in stock.
- **How it was paid** (`paid_how`): cash, check (with its number) or
  bank; empty on an invoice paid before the question existed. Cash asks
  which cash: only the register's own is already in the Daily book.
  `Services/invoice_payments.py` lists what is owed per vendor and pays
  several invoices of one vendor at once, all or none, what went back
  taken off.
- No photo of the paper (owner, 2026-12-26): it is scanned or typed.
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

## Cost, stock and the price (owner, 2026-12-25)
- **A line is bought by the case or each**: its quantity and cost count
  that, and a scan counts one case. How many are in a case is the item's
  own number, filled in on the line and open there.
- **A cost has a date** (`Services/item_costs.py`, `ItemCost`). Verify
  writes it (`put_costs`), from the invoice's date on by itself, no box to
  tick; a sale of March is costed at March's cost. **The cost of a day is
  the newest verified invoice's, by its own date**, unless the store said
  its own since that one was first verified: a person typed it, or an
  invoice left it that was undone or deleted (`_right`, the one rule, for
  today and every day before). It is worked out anew from what was said,
  never from how it stood, so a corrected invoice is as if it had been
  right at once. An older invoice, typed late or corrected, changes
  nothing today; one verified before its own date is as old as that day.
  The rule is asked of the single, once for all its cartons
  (`_put_family`): what one of them cost before it was linked is no word
  on the others.
- **The invoice writes to the price book once, at Verify; nothing takes
  it back** (owner, 2026-12-27: "invoice se price book ka koi lena dena
  nahi honga", "human mistake ko human mistake hi rehne do"). Undone or
  deleted, or an item taken off it, the cost and the case stay, the
  store's own from then on (`leave_costs`), and the person types the
  right one. Only its goods and
  its money go. Corrected and verified again, it says its cost anew in its
  old place. **No column, table or sum that repairs what a person typed
  wrong**: there were 13 such columns once, and they are gone.
- **An item's case** (how many it holds, its price, its discount) is
  written at Verify too (`_put_case`), unless a newer invoice bought it by
  the case, also one of the same day. Bought by the piece says nothing
  about the case.
- **A carton that a person linked to its single shares one cost with it**:
  bought or typed on either, both have it, each by how many it holds
  (`share_cost`). Linked, given another number, or its cost box emptied, it
  costs what the singles in it do, unless its own cost was typed in the
  same save. What was paid is what the invoices say, so with another
  number, or linked to a single that has no cost yet, they say it anew
  (`put_again`). Taken off, or its single deleted, each keeps what it has.
- **A cost that is sent was typed by a person; the server never guesses.**
  What the item page fills in itself (single x units, or the last item's
  cost with "Repeat last values") it does not send for a carton, and of
  an open item it sends only what was changed on it (`changesOf`), so a
  cost that moved meanwhile is not typed back.
- **Nothing scanned is lost**: the invoice is not saved while a scan is
  on its way or could not be looked up; an unknown code scanned twice is
  two, and a scan counts wherever the cursor is, changes no box it was
  typed into and answers no popup (`useScanner`). A scanner that stops
  for a moment inside a code still gives the whole one, never half of it.
- **No price changes by itself.** A higher cost puts the item under
  Price book → Prices to check with a price ending in 9
  (`Services/price_checks.py`): the person takes it, types another or
  keeps the old one. The bell says so (`price_book.cost_up`). The same
  tab lists prices the register does not have yet; that row goes with
  the first sale at the new price.
- **Stock starts with a count** (`Services/stock.py`), item by item,
  never the whole store: last count + bought since − sold since. Only
  the counts are stored. Sales are matched to the count by the minute,
  so a store without a timezone is asked for it before its first count.
  Goods counted on the date of their invoice: the person says once
  at Verify whether they came (or went back) before the count or after
  it (409 `counted_same_day`); the answer is the line's own, and asked
  again when the date moves (`_ASK_AGAIN`). The goods stay on the shelf
  they went on, also when the item was deleted, linked or taken off
  since: a date corrected in one save or in two is the same. An invoice
  dated ahead adds on its day. **Setting an item up another way never changes
  how many are left** (`keep_shelves`: a new scan code, a carton linked,
  taken off or deleted, and the shelf of any item whose barcode the code
  may be read as, `_near`): what sold the old way stays on the count
  (`sold_before`). Only the number a carton holds changes it, as a
  correction of what came of it (`holds_now`). A line of an invoice says
  whose shelf its goods went on (`shelf_item_id`, `shelf_units`), so one
  corrected or deleted later takes them off that shelf and no other. Low = at the number or under it.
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
- Case → cost of one → margin is worked out on the page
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
  was scanned first. Add, a new scan code, an invoice, a lookup and the
  price file of another program all find the item that has it
  (`items_by_barcode`), a live one before a deleted one. Two would share
  out its stock and its sales. Only a short code the register sells as it is stands for itself:
  the store made it up (`sold_as_they_are`). A new scan code is refused
  where another item has the barcode, a deleted one too, unless this is
  the live one of that barcode: then a deleted row with that very code
  takes its old one (`_take_code`).
- **Whose sale a register code is has one answer** (`whose_sales`): the
  item whose own code it is, else the one written another way, else the
  one whose short 8 digits or 12 it is, the older item first. A deleted
  item's own code comes before that last guess: the register sends a
  real short barcode as its 12 digits, so the 8 are a code the store
  made. Which items may be meant at all is `near_codes`. Stock, the
  register's price, the cost on Transactions and Item movement all ask it
  (`items_sold`); none matches a sale by the bare code.
