# Catalog — the price book (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/PriceBook.tsx` (the lists),
> `frontend/src/routes/ItemPage.tsx` with
> `frontend/src/components/ItemFormCards.tsx` (one item),
> `frontend/src/components/ItemLists.tsx` (categories, price groups:
> their tab and popup), `frontend/src/routes/ItemListPage.tsx` with
> `frontend/src/components/ItemPicker.tsx` (one of them, with its items),
> `frontend/src/routes/SuperadminProducts.tsx` and
> `frontend/src/api/catalog.ts`.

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
  in a case, case cost, discount and rebate, cost of one, margin goal.
- Left out on purpose: kitchen print, blue law, NACS category,
  ingredients, shelf tag text, sale type, online price, taxing a
  discounted item (another back office's own); Passport's Fee, Item type
  and Pricing method. No stock box until Purchases is built.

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
  fills the cost until a person typed another; a rebate never changes
  the cost; a suggested price ends in 9.
- A purchase invoice's unknown code opens a short popup (`NewItemModal`:
  name, department, price); the rest waits on the item's page.
- Deleting is `catalog.delete`, off for every store until the platform
  turns it on. A deleted item comes back when its code is added again.
