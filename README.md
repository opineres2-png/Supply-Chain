# Supply chain dashboard

Open `dashboard.html` in any browser. It is one self-contained file and works offline.

## Rebuild

Needs Python 3 with pandas. Run this after changing a CSV in `Data/`:

```
python build_dashboard.py
```

The page layout and charts are in the `TEMPLATE` string in `build_dashboard.py`. Edit that rather than `dashboard.html`, which each build overwrites. The period list, the web log dates and the October 2017 marker are fixed in the script, so update them if you add later data.

## Definitions

| Measure | Definition |
|---|---|
| Net sales | `Order Item Total`: sales after item discounts, including cancelled and suspected-fraud orders |
| Profit, margin | `Order Profit Per Order`; margin is profit divided by net sales |
| Late rate | Orders whose actual shipping days exceed scheduled days, divided by all orders except cancelled and suspected-fraud ones |
| Losses | Sum of negative profit across order lines |
| Views after last sale | Page views after a product's last order date, plus all views of products with no orders |

## Known data limits

- **Markets:** most months hold orders from only one market, so market totals and trends are not like-for-like.
- **October 2017 onwards:** new products replace the old ones and orders drop to about one line each. The files do not say why.
- **Web logs:** they cover September 2017 to January 2018. The build removes exact duplicate rows and 14 September 2017, which had about 17 times normal traffic. Three products listed as "2017" models are matched to their "2014" names in the orders.
- **No shared ID:** logs and orders cannot be joined by customer, so there is no true conversion rate.
- **Not in the files:** inventory, suppliers and freight costs.

The dashboard contains grouped totals only. It holds no customer names, addresses, IDs or IP addresses.
