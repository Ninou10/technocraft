# `amount` — deep-dive EDA

Data: training transactions, **153 exact duplicates removed** → 24,429 rows. Missing `merchant_category` imputed from the merchant (each merchant has one category); missing `payment_channel` set to `Unknown`.

## 1. Summary statistics

| index | amount |
|---|---|
| count | 24,385.00 |
| mean | 13,525.28 |
| std | 20,911.25 |
| min | -49,730.70 |
| 1% | 834.13 |
| 5% | 1,416.81 |
| 10% | 1,835.29 |
| 25% | 3,002.14 |
| 50% | 5,926.05 |
| 75% | 14,663.79 |
| 90% | 34,447.91 |
| 95% | 52,167.50 |
| 99% | 103,440.03 |
| 99.9% | 180,974.18 |
| max | 600,000.00 |
| missing | 44.00 |
| negative (<0) | 35.00 |
| zero (=0) | 32.00 |
| exactly 500 | 12.00 |
| skewness | 4.84 |
| kurtosis | 52.18 |
| skewness of log10 (positive) | 0.45 |

The raw distribution is very right-skewed. On a log scale it is close to symmetric, so **log10(amount)** is the right scale for plots, baselines and outlier rules.

## 2. Distribution


![amount_01_distribution.png](figures/amount_01_distribution.png)


![amount_02_boxplot_global.png](figures/amount_02_boxplot_global.png)

## 3. Outliers — several definitions

The number of 'outliers' depends on the definition. A global rule flags every expensive category (travel, electronics), so per-merchant rules are the meaningful ones for anomaly work.

| method | rule | count | % of rows |
|---|---|---|---|
| Global IQR on raw amount | > 32,156 or < -14,490 | 2689 | 11.03 |
| Global IQR on log10 (amount>0) | > 157,712 or < 282 | 46 | 0.19 |
| Global z-score |z|>3 on raw | mean ± 3·std | 523 | 2.14 |
| Per-merchant IQR on log10 | each merchant's own Q1/Q3 | 218 | 0.89 |
|   – of which high |  | 109 | 0.45 |
|   – of which low |  | 109 | 0.45 |
| Per-merchant robust z (MAD) |z|>3.5 | median/MAD of log10 per merchant | 18 | 0.07 |
| Invalid: negative | amount < 0 | 35 | 0.14 |
| Invalid: zero | amount = 0 | 32 | 0.13 |
| Missing | NaN | 44 | 0.18 |

Global-IQR outliers by category (shows why a global rule is misleading):

| merchant_category | outliers | share |
|---|---|---|
| Travel & Hospitality | 925 | 0.52 |
| Electronics & Tech | 1529 | 0.41 |
| Retail & Apparel | 190 | 0.04 |
| Groceries & Supermarkets | 31 | 0.01 |
| Healthcare & Pharmacy | 2 | 0.00 |
| Digital Services & Telecom | 2 | 0.00 |
| Food & Dining | 0 | 0.00 |

Per-merchant IQR outliers (log scale) by category:

| merchant_category | outliers | share |
|---|---|---|
| Healthcare & Pharmacy | 22 | 0.01 |
| Retail & Apparel | 56 | 0.01 |
| Digital Services & Telecom | 31 | 0.01 |
| Travel & Hospitality | 18 | 0.01 |
| Groceries & Supermarkets | 31 | 0.01 |
| Electronics & Tech | 28 | 0.01 |
| Food & Dining | 32 | 0.01 |

Top 15 amounts and their merchant-relative score:

| merchant_id | merchant_category | transaction_date | amount | transaction_status | payment_channel | robust_z |
|---|---|---|---|---|---|---|
| MER-2235 | Electronics & Tech | 2026-09-01 07:55:16 | 600,000.00 | Accepted | TPE / POS Terminal | 4.05 |
| MER-8657 | Travel & Hospitality | 2026-09-10 00:26:45 | 422,678.70 | Accepted | E-commerce (CIB / Edahabia) | 3.61 |
| MER-7422 | Travel & Hospitality | 2026-10-19 13:33:00 | 336,438.51 | Declined | Bank Transfer / Virement | 3.31 |
| MER-3964 | Electronics & Tech | 2026-09-03 03:31:51 | 271,034.02 | Accepted | Contactless / NFC | 3.16 |
| MER-8657 | Travel & Hospitality | 2026-09-24 20:40:29 | 265,789.65 | Accepted | Mobile App | 2.95 |
| MER-4952 | Electronics & Tech | 2026-10-17 01:39:00 | 256,700.18 | Accepted | TPE / POS Terminal | 3.15 |
| MER-1247 | Electronics & Tech | 2026-10-15 05:13:19 | 252,507.13 | Accepted | E-commerce (CIB / Edahabia) | 3.09 |
| MER-1247 | Electronics & Tech | 2026-10-03 11:11:01 | 251,704.48 | Refunded | E-commerce (CIB / Edahabia) | 3.09 |
| MER-6681 | Electronics & Tech | 2026-09-25 04:01:00 | 231,780.81 | Accepted | TPE / POS Terminal | 2.85 |
| MER-7422 | Travel & Hospitality | 2026-09-29 03:33:44 | 225,673.53 | Accepted | TPE / POS Terminal | 2.73 |
| MER-2235 | Electronics & Tech | 2026-10-07 01:25:28 | 222,637.42 | Accepted | TPE / POS Terminal | 2.77 |
| MER-1247 | Electronics & Tech | 2026-09-26 20:52:46 | 206,983.08 | Accepted | TPE / POS Terminal | 2.81 |
| MER-1247 | Electronics & Tech | 2026-10-19 19:20:32 | 202,153.07 | Accepted | E-commerce (CIB / Edahabia) | 2.77 |
| MER-6681 | Electronics & Tech | 2026-09-10 08:00:41 | 200,022.84 | Accepted | E-commerce (CIB / Edahabia) | 2.65 |
| MER-7422 | Travel & Hospitality | 2026-09-28 23:40:12 | 197,403.15 | Accepted | TPE / POS Terminal | 2.54 |


![amount_03_robust_z.png](figures/amount_03_robust_z.png)

## 4. Relationship with other columns

### 4.1 merchant_category — **the main driver**

| merchant_category | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| Travel & Hospitality | 1779 | 42,393.73 | 33,431.97 | 32,957.97 | -16,994.01 | 422,678.70 |
| Electronics & Tech | 3745 | 35,434.32 | 26,709.73 | 31,157.19 | -31,840.22 | 600,000.00 |
| Retail & Apparel | 5094 | 11,560.92 | 8,974.85 | 9,541.58 | -49,730.70 | 121,095.18 |
| Groceries & Supermarkets | 3363 | 7,085.30 | 5,462.08 | 6,167.44 | -10,437.07 | 84,101.50 |
| Healthcare & Pharmacy | 1926 | 5,789.33 | 4,860.10 | 4,113.80 | -10,710.71 | 39,065.03 |
| Food & Dining | 5469 | 3,517.32 | 2,982.20 | 2,177.84 | -7,435.88 | 26,593.49 |
| Digital Services & Telecom | 3053 | 2,955.91 | 2,440.92 | 2,197.48 | -6,522.03 | 40,453.97 |

![amount_04_by_category.png](figures/amount_04_by_category.png)


**Share of variance of log10(amount) explained by each column (η²):**

| index | eta² |
|---|---|
| merchant_id | 0.64 |
| merchant_category | 0.64 |
| payment_channel | 0.00 |
| hour | 0.00 |
| card_prefix | 0.00 |
| weekday | 0.00 |
| transaction_status | 0.00 |

η² close to 0 means the column says almost nothing about the amount.

### 4.2 merchant_id


![amount_05_by_merchant.png](figures/amount_05_by_merchant.png)

| merchant_id | count | mean | median | std | min | max | cv (std/mean) |
|---|---|---|---|---|---|---|---|
| MER-7422 | 815 | 42,898.62 | 33,646.45 | 32,845.13 | -16,994.01 | 336,438.51 | 0.77 |
| MER-8657 | 964 | 41,966.44 | 33,115.26 | 33,064.20 | 0.00 | 422,678.70 | 0.79 |
| MER-1247 | 503 | 36,099.60 | 28,748.42 | 32,483.75 | -20,943.99 | 252,507.13 | 0.90 |
| MER-3964 | 761 | 35,792.66 | 27,261.72 | 29,383.83 | -31,840.22 | 271,034.02 | 0.82 |
| MER-4952 | 821 | 34,921.56 | 26,799.94 | 29,553.36 | -22,158.58 | 256,700.18 | 0.85 |
| MER-6681 | 464 | 36,070.53 | 26,441.19 | 31,415.04 | 1,687.98 | 231,780.81 | 0.87 |
| MER-2235 | 626 | 35,929.64 | 25,932.48 | 36,894.20 | 0.00 | 600,000.00 | 1.03 |
| MER-1000 | 570 | 34,043.39 | 25,861.64 | 27,242.39 | -29,028.26 | 194,468.54 | 0.80 |
| MER-2482 | 561 | 11,386.66 | 9,364.89 | 8,713.68 | -49,730.70 | 77,375.41 | 0.77 |
| MER-1494 | 723 | 11,598.38 | 9,208.82 | 8,636.59 | 1,231.66 | 60,804.78 | 0.74 |
| MER-5446 | 939 | 11,595.78 | 9,064.18 | 9,825.37 | -4,567.97 | 86,351.89 | 0.85 |
| MER-3470 | 546 | 11,428.56 | 9,000.34 | 8,439.11 | 988.60 | 66,932.75 | 0.74 |
| MER-4705 | 701 | 12,183.11 | 8,983.70 | 10,671.82 | -20,155.15 | 102,219.27 | 0.88 |
| MER-6434 | 958 | 11,352.40 | 8,772.26 | 9,590.11 | -9,558.52 | 121,095.18 | 0.84 |
| MER-5940 | 666 | 11,371.29 | 8,613.27 | 10,241.76 | -14,708.03 | 98,619.89 | 0.90 |
| MER-1741 | 976 | 8,264.36 | 5,952.58 | 8,509.87 | -7,252.93 | 84,101.50 | 1.03 |
| MER-4458 | 501 | 6,833.11 | 5,363.80 | 5,009.93 | 0.00 | 35,985.84 | 0.73 |
| MER-3717 | 545 | 6,450.50 | 5,353.69 | 4,690.20 | -10,437.07 | 30,786.08 | 0.73 |
| MER-1988 | 417 | 6,731.47 | 5,315.60 | 5,211.86 | 637.60 | 34,933.40 | 0.77 |
| MER-2729 | 924 | 6,513.06 | 5,276.25 | 4,604.44 | 0.00 | 45,481.17 | 0.71 |
| MER-3223 | 527 | 5,775.09 | 4,896.85 | 3,981.11 | -10,710.71 | 25,798.84 | 0.69 |
| MER-6928 | 788 | 5,790.97 | 4,878.47 | 4,078.22 | -6,296.89 | 39,065.03 | 0.70 |
| MER-2976 | 611 | 5,799.52 | 4,828.42 | 4,275.81 | -5,468.27 | 32,605.20 | 0.74 |
| MER-7669 | 686 | 3,580.49 | 3,102.40 | 2,155.82 | 500.00 | 15,769.98 | 0.60 |
| MER-9398 | 684 | 3,597.78 | 3,046.45 | 2,161.02 | 546.48 | 15,798.54 | 0.60 |
| MER-4211 | 564 | 3,566.20 | 3,034.44 | 2,145.77 | 636.92 | 15,533.81 | 0.60 |
| MER-7175 | 1039 | 3,503.09 | 2,978.15 | 2,161.56 | -5,182.46 | 16,944.43 | 0.62 |
| MER-5693 | 625 | 3,549.53 | 2,958.11 | 2,301.36 | -2,990.04 | 19,223.59 | 0.65 |
| MER-6187 | 599 | 3,458.63 | 2,928.57 | 2,165.59 | -7,435.88 | 17,748.52 | 0.63 |
| MER-9151 | 496 | 3,418.42 | 2,916.08 | 1,991.09 | 615.59 | 12,657.03 | 0.58 |
| MER-7916 | 776 | 3,456.61 | 2,885.44 | 2,279.88 | -4,283.22 | 26,593.49 | 0.66 |
| MER-8410 | 576 | 2,928.69 | 2,483.00 | 1,906.66 | 0.00 | 16,015.67 | 0.65 |
| MER-5199 | 915 | 3,005.29 | 2,482.59 | 2,325.34 | -6,522.03 | 36,462.79 | 0.77 |
| MER-8163 | 681 | 2,901.11 | 2,414.73 | 1,927.35 | -3,070.61 | 15,941.28 | 0.66 |
| MER-8904 | 881 | 2,964.84 | 2,369.99 | 2,425.19 | 0.00 | 40,453.97 | 0.82 |

### 4.3 transaction_status

| transaction_status | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| Accepted | 22823 | 13,479.81 | 5,898.93 | 20,800.05 | -49,730.70 | 600,000.00 |
| Cancelled | 441 | 13,095.89 | 6,598.04 | 17,552.39 | 818.09 | 127,457.41 |
| Declined | 700 | 14,739.69 | 6,547.70 | 24,644.55 | -29,028.26 | 336,438.51 |
| Refunded | 465 | 14,331.50 | 5,898.10 | 23,042.73 | 0.00 | 251,704.48 |

![amount_06_by_status.png](figures/amount_06_by_status.png)

Within each merchant, is the amount different for declined vs accepted? (median ratio to the merchant's accepted median)

| transaction_status | ratio_to_merchant_median |
|---|---|
| Accepted | 1.00 |
| Cancelled | 0.94 |
| Declined | 1.04 |
| Refunded | 1.01 |

Status rates by decile of merchant-relative amount (D1 = cheapest for that merchant):

| rel_decile | declined_rate | refunded_rate | cancelled_rate |
|---|---|---|---|
| D1 | 2.87 | 2.21 | 1.68 |
| D2 | 2.38 | 1.68 | 2.05 |
| D3 | 2.99 | 1.97 | 1.85 |
| D4 | 2.75 | 1.85 | 2.38 |
| D5 | 2.71 | 1.76 | 1.72 |
| D6 | 3.16 | 1.93 | 1.72 |
| D7 | 3.16 | 1.76 | 1.72 |
| D8 | 2.83 | 1.80 | 1.48 |
| D9 | 2.87 | 1.72 | 1.48 |
| D10 | 2.99 | 2.38 | 2.01 |

![amount_07_status_vs_decile.png](figures/amount_07_status_vs_decile.png)

### 4.4 payment_channel

| payment_channel | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| Bank Transfer / Virement | 926 | 14,409.85 | 7,252.69 | 21,450.77 | -9,558.52 | 336,438.51 |
| Mobile App | 4217 | 15,152.41 | 6,669.89 | 21,830.85 | -31,840.22 | 265,789.65 |
| E-commerce (CIB / Edahabia) | 8367 | 13,043.19 | 5,936.33 | 19,818.88 | -20,764.99 | 422,678.70 |
| Unknown | 195 | 13,842.11 | 5,721.30 | 20,309.70 | 865.83 | 168,178.15 |
| TPE / POS Terminal | 8178 | 13,131.73 | 5,580.63 | 21,296.61 | -49,730.70 | 600,000.00 |
| Contactless / NFC | 2546 | 13,332.94 | 5,377.26 | 21,317.49 | -14,708.03 | 271,034.02 |

![amount_08_by_channel.png](figures/amount_08_by_channel.png)

Median amount, category × channel (does channel matter *within* a category?):

| merchant_category | Bank Transfer / Virement | Contactless / NFC | E-commerce (CIB / Edahabia) | Mobile App | TPE / POS Terminal | Unknown |
|---|---|---|---|---|---|---|
| Digital Services & Telecom | 2,763.00 | 2,623.00 | 2,403.00 | 2,316.00 | 2,487.00 | 2,207.00 |
| Electronics & Tech | 29,067.00 | 25,465.00 | 27,746.00 | 26,638.00 | 26,421.00 | 23,699.00 |
| Food & Dining | 2,846.00 | 2,965.00 | 3,025.00 | 2,928.00 | 2,994.00 | 3,004.00 |
| Groceries & Supermarkets | 5,269.00 | 5,905.00 | 5,533.00 | 5,504.00 | 5,305.00 | 5,344.00 |
| Healthcare & Pharmacy | 1,988.00 | 4,756.00 | 4,986.00 | 4,365.00 | 4,911.00 | 4,460.00 |
| Retail & Apparel | 8,620.00 | 9,288.00 | 9,121.00 | 9,199.00 | 8,794.00 | 9,320.00 |
| Travel & Hospitality | 37,566.00 | 35,810.00 | 32,214.00 | 33,437.00 | 33,415.00 | 33,779.00 |

### 4.5 Time — hour, weekday, date

| weekday | size | median | mean |
|---|---|---|---|
| Monday | 3003 | 5,775.01 | 13,698.38 |
| Tuesday | 3494 | 5,906.61 | 13,590.81 |
| Wednesday | 3515 | 6,050.96 | 13,069.70 |
| Thursday | 3398 | 6,220.16 | 13,993.35 |
| Friday | 3993 | 5,668.69 | 13,071.22 |
| Saturday | 3999 | 5,922.20 | 13,719.00 |
| Sunday | 3027 | 6,020.08 | 13,623.69 |

![amount_09_by_time.png](figures/amount_09_by_time.png)


![amount_10_over_time.png](figures/amount_10_over_time.png)

### 4.6 Card prefix (first 4 digits of masked_pan — aggregated only)

| card_prefix | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| 4912 | 2361 | 14,192.50 | 6,239.92 | 21,199.51 | -22,158.58 | 265,789.65 |
| 5054 | 8659 | 13,434.38 | 5,974.27 | 20,910.29 | -16,994.01 | 600,000.00 |
| 6280 | 13409 | 13,466.48 | 5,864.49 | 20,860.19 | -49,730.70 | 422,678.70 |

### 4.7 Amount vs labelled anomalies (merchant-day level)

| anomaly_type | total_ratio | median_amt_ratio | max_amt_ratio |
|---|---|---|---|
| ATYPICAL_SURGE | 4.50 | 0.93 | 1.88 |
| DROP_VOLUME | 0.39 | 0.90 | 0.68 |
| INTERRUPTION | nan | nan | nan |
| NORMAL | 1.00 | 1.00 | 1.00 |
| SPIKE_AMOUNT | 3.53 | 3.96 | 3.44 |
| SPIKE_DECLINED | 1.12 | 1.14 | 0.87 |

Ratios are relative to the merchant's own normal-day median (1.0 = normal).


![amount_11_vs_labels.png](figures/amount_11_vs_labels.png)

## 5. Data-quality detail

- **Negative (35)**: statuses {'Accepted': 33, 'Declined': 2}; |amount| median ratio to merchant median = 1.12 → looks like normal tickets with a flipped sign.
- **Zero (32)**: statuses {'Accepted': 30, 'Declined': 1, 'Refunded': 1}.
- **Exactly 500 (12)**: categories {'Digital Services & Telecom': 11, 'Food & Dining': 1}.
- **Missing (44)**: statuses {'Accepted': 44}.
- **600,000 max**: 1 row(s) — round number, robust z = [4.0].
