# `amount` — deep-dive EDA

Data: training transactions, **159 exact duplicates removed** → 24,315 rows. Missing `merchant_category` imputed from the merchant (each merchant has one category); missing `payment_channel` set to `Unknown`.

## 1. Summary statistics

| index | amount |
|---|---|
| count | 24,315.00 |
| mean | 13,568.46 |
| std | 20,897.49 |
| min | -29,028.26 |
| 1% | 893.02 |
| 5% | 1,442.37 |
| 10% | 1,853.13 |
| 25% | 3,023.10 |
| 50% | 5,949.74 |
| 75% | 14,700.48 |
| 90% | 34,500.95 |
| 95% | 52,181.28 |
| 99% | 103,422.28 |
| 99.9% | 180,975.81 |
| max | 600,000.00 |
| missing | 0.00 |
| negative (<0) | 2.00 |
| zero (=0) | 1.00 |
| exactly 500 | 12.00 |
| skewness | 4.85 |
| kurtosis | 52.40 |
| skewness of log10 (positive) | 0.45 |

The raw distribution is very right-skewed. On a log scale it is close to symmetric, so **log10(amount)** is the right scale for plots, baselines and outlier rules.

## 2. Distribution


![amount_01_distribution.png](figures/amount_01_distribution.png)


![amount_02_boxplot_global.png](figures/amount_02_boxplot_global.png)

## 3. Outliers — several definitions

The number of 'outliers' depends on the definition. A global rule flags every expensive category (travel, electronics), so per-merchant rules are the meaningful ones for anomaly work.

| method | rule | count | % of rows |
|---|---|---|---|
| Global IQR on raw amount | > 32,217 or < -14,493 | 2672 | 10.99 |
| Global IQR on log10 (amount>0) | > 157,684 or < 282 | 46 | 0.19 |
| Global z-score |z|>3 on raw | mean ± 3·std | 520 | 2.14 |
| Per-merchant IQR on log10 | each merchant's own Q1/Q3 | 218 | 0.90 |
|   – of which high |  | 109 | 0.45 |
|   – of which low |  | 109 | 0.45 |
| Per-merchant robust z (MAD) |z|>3.5 | median/MAD of log10 per merchant | 18 | 0.07 |
| Invalid: negative | amount < 0 | 2 | 0.01 |
| Invalid: zero | amount = 0 | 1 | 0.00 |
| Missing | NaN | 0 | 0.00 |

Global-IQR outliers by category (shows why a global rule is misleading):

| merchant_category | outliers | share |
|---|---|---|
| Travel & Hospitality | 920 | 0.52 |
| Electronics & Tech | 1526 | 0.41 |
| Retail & Apparel | 189 | 0.04 |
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
| MER-8657 | Travel & Hospitality | 2026-09-10 00:26:45 | 422,678.70 | Accepted | E-commerce (CIB / Edahabia) | 3.62 |
| MER-7422 | Travel & Hospitality | 2026-10-19 13:33:00 | 336,438.51 | Declined | Bank Transfer / Virement | 3.31 |
| MER-3964 | Electronics & Tech | 2026-09-03 03:31:51 | 271,034.02 | Accepted | Contactless / NFC | 3.16 |
| MER-8657 | Travel & Hospitality | 2026-09-24 20:40:29 | 265,789.65 | Accepted | Mobile App | 2.96 |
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
| Travel & Hospitality | 1775 | 42,349.12 | 33,426.62 | 32,899.10 | -16,994.01 | 422,678.70 |
| Electronics & Tech | 3729 | 35,574.01 | 26,786.74 | 31,102.70 | -29,028.26 | 600,000.00 |
| Retail & Apparel | 5067 | 11,622.99 | 9,000.34 | 9,467.53 | 620.89 | 121,095.18 |
| Groceries & Supermarkets | 3342 | 7,121.16 | 5,497.72 | 6,144.94 | 550.58 | 84,101.50 |
| Healthcare & Pharmacy | 1919 | 5,817.10 | 4,873.43 | 4,078.55 | 527.43 | 39,065.03 |
| Food & Dining | 5442 | 3,530.80 | 2,989.80 | 2,159.01 | 500.00 | 26,593.49 |
| Digital Services & Telecom | 3041 | 2,966.70 | 2,444.58 | 2,186.20 | 0.00 | 40,453.97 |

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
| MER-8657 | 960 | 41,882.61 | 33,071.79 | 32,954.76 | 3,595.59 | 422,678.70 | 0.79 |
| MER-1247 | 501 | 36,326.97 | 28,760.82 | 32,347.92 | 2,949.65 | 252,507.13 | 0.89 |
| MER-3964 | 756 | 35,976.81 | 27,294.28 | 29,280.61 | 3,100.09 | 271,034.02 | 0.81 |
| MER-4952 | 817 | 35,076.92 | 26,987.88 | 29,489.09 | 2,487.71 | 256,700.18 | 0.84 |
| MER-6681 | 464 | 36,070.53 | 26,441.19 | 31,415.04 | 1,687.98 | 231,780.81 | 0.87 |
| MER-2235 | 625 | 35,987.12 | 25,950.22 | 36,895.68 | 1,565.26 | 600,000.00 | 1.03 |
| MER-1000 | 566 | 34,223.84 | 25,902.23 | 27,201.14 | -29,028.26 | 194,468.54 | 0.79 |
| MER-2482 | 554 | 11,600.33 | 9,532.11 | 8,236.04 | 834.22 | 77,375.41 | 0.71 |
| MER-1494 | 719 | 11,598.38 | 9,208.82 | 8,636.59 | 1,231.66 | 60,804.78 | 0.74 |
| MER-5446 | 936 | 11,641.59 | 9,079.67 | 9,807.02 | 783.77 | 86,351.89 | 0.84 |
| MER-4705 | 694 | 12,323.29 | 9,045.50 | 10,580.54 | 884.69 | 102,219.27 | 0.86 |
| MER-3470 | 545 | 11,428.56 | 9,000.34 | 8,439.11 | 988.60 | 66,932.75 | 0.74 |
| MER-6434 | 955 | 11,386.18 | 8,781.87 | 9,569.14 | 620.89 | 121,095.18 | 0.84 |
| MER-5940 | 664 | 11,410.57 | 8,623.56 | 10,199.24 | 942.26 | 98,619.89 | 0.89 |
| MER-1741 | 967 | 8,323.06 | 5,961.48 | 8,489.74 | 738.00 | 84,101.50 | 1.02 |
| MER-3717 | 540 | 6,522.26 | 5,379.54 | 4,590.02 | 550.58 | 30,786.08 | 0.70 |
| MER-4458 | 499 | 6,860.50 | 5,369.53 | 5,001.19 | 819.00 | 35,985.84 | 0.73 |
| MER-1988 | 415 | 6,731.47 | 5,315.60 | 5,211.86 | 637.60 | 34,933.40 | 0.77 |
| MER-2729 | 921 | 6,527.21 | 5,282.42 | 4,599.41 | 798.34 | 45,481.17 | 0.70 |
| MER-6928 | 785 | 5,816.12 | 4,912.08 | 4,051.25 | 702.95 | 39,065.03 | 0.70 |
| MER-3223 | 525 | 5,817.49 | 4,910.88 | 3,914.80 | 528.63 | 25,798.84 | 0.67 |
| MER-2976 | 609 | 5,818.03 | 4,828.57 | 4,254.82 | 527.43 | 32,605.20 | 0.73 |
| MER-7669 | 685 | 3,580.49 | 3,102.40 | 2,155.82 | 500.00 | 15,769.98 | 0.60 |
| MER-9398 | 682 | 3,597.78 | 3,046.45 | 2,161.02 | 546.48 | 15,798.54 | 0.60 |
| MER-4211 | 562 | 3,566.20 | 3,034.44 | 2,145.77 | 636.92 | 15,533.81 | 0.60 |
| MER-7175 | 1031 | 3,530.61 | 2,992.22 | 2,125.78 | 575.95 | 16,944.43 | 0.60 |
| MER-5693 | 623 | 3,560.03 | 2,958.11 | 2,288.21 | 527.56 | 19,223.59 | 0.64 |
| MER-6187 | 594 | 3,491.19 | 2,950.16 | 2,109.54 | 634.87 | 17,748.52 | 0.60 |
| MER-9151 | 495 | 3,418.42 | 2,916.08 | 1,991.09 | 615.59 | 12,657.03 | 0.58 |
| MER-7916 | 770 | 3,480.85 | 2,891.44 | 2,250.92 | 571.12 | 26,593.49 | 0.65 |
| MER-8410 | 573 | 2,939.27 | 2,485.29 | 1,903.74 | 500.00 | 16,015.67 | 0.65 |
| MER-5199 | 911 | 3,019.05 | 2,483.99 | 2,304.18 | 500.00 | 36,462.79 | 0.76 |
| MER-8163 | 677 | 2,921.88 | 2,419.27 | 1,904.13 | 500.00 | 15,941.28 | 0.65 |
| MER-8904 | 880 | 2,964.84 | 2,369.99 | 2,425.19 | 0.00 | 40,453.97 | 0.82 |

### 4.3 transaction_status

| transaction_status | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| Accepted | 22710 | 13,525.32 | 5,918.15 | 20,784.72 | 500.00 | 600,000.00 |
| Cancelled | 441 | 13,095.89 | 6,598.04 | 17,552.39 | 818.09 | 127,457.41 |
| Declined | 700 | 14,739.69 | 6,547.70 | 24,644.55 | -29,028.26 | 336,438.51 |
| Refunded | 464 | 14,362.39 | 5,926.89 | 23,057.96 | 565.79 | 251,704.48 |

![amount_06_by_status.png](figures/amount_06_by_status.png)

Within each merchant, is the amount different for declined vs accepted? (median ratio to the merchant's accepted median)

| transaction_status | ratio_to_merchant_median |
|---|---|
| Accepted | 1.00 |
| Cancelled | 0.94 |
| Declined | 1.03 |
| Refunded | 1.01 |

Status rates by decile of merchant-relative amount (D1 = cheapest for that merchant):

| rel_decile | declined_rate | refunded_rate | cancelled_rate |
|---|---|---|---|
| D1 | 2.88 | 2.22 | 1.73 |
| D2 | 2.51 | 1.69 | 2.06 |
| D3 | 2.96 | 1.97 | 1.89 |
| D4 | 2.76 | 1.93 | 2.34 |
| D5 | 2.67 | 1.64 | 1.73 |
| D6 | 3.13 | 1.97 | 1.73 |
| D7 | 3.21 | 1.73 | 1.69 |
| D8 | 2.84 | 1.81 | 1.56 |
| D9 | 2.88 | 1.73 | 1.40 |
| D10 | 2.96 | 2.38 | 2.01 |

![amount_07_status_vs_decile.png](figures/amount_07_status_vs_decile.png)

### 4.4 payment_channel

| payment_channel | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| Bank Transfer / Virement | 956 | 14,485.21 | 7,167.65 | 21,356.95 | 620.89 | 336,438.51 |
| Mobile App | 4240 | 15,176.74 | 6,704.88 | 21,724.04 | 0.00 | 265,789.65 |
| E-commerce (CIB / Edahabia) | 8358 | 13,058.75 | 5,951.12 | 19,773.80 | -16,994.01 | 422,678.70 |
| TPE / POS Terminal | 8167 | 13,183.63 | 5,598.05 | 21,309.21 | -29,028.26 | 600,000.00 |
| Contactless / NFC | 2594 | 13,455.75 | 5,502.05 | 21,432.39 | 500.00 | 271,034.02 |

![amount_08_by_channel.png](figures/amount_08_by_channel.png)

Median amount, category × channel (does channel matter *within* a category?):

| merchant_category | Bank Transfer / Virement | Contactless / NFC | E-commerce (CIB / Edahabia) | Mobile App | TPE / POS Terminal |
|---|---|---|---|---|---|
| Digital Services & Telecom | 2,846.00 | 2,639.00 | 2,404.00 | 2,293.00 | 2,488.00 |
| Electronics & Tech | 29,082.00 | 24,923.00 | 27,840.00 | 26,559.00 | 26,511.00 |
| Food & Dining | 2,903.00 | 2,973.00 | 3,027.00 | 2,919.00 | 3,001.00 |
| Groceries & Supermarkets | 5,287.00 | 6,017.00 | 5,510.00 | 5,526.00 | 5,306.00 |
| Healthcare & Pharmacy | 2,650.00 | 4,656.00 | 4,996.00 | 4,382.00 | 4,929.00 |
| Retail & Apparel | 8,599.00 | 9,444.00 | 9,132.00 | 9,217.00 | 8,818.00 |
| Travel & Hospitality | 38,046.00 | 35,810.00 | 32,066.00 | 33,339.00 | 33,460.00 |

### 4.5 Time — hour, weekday, date

| weekday | size | median | mean |
|---|---|---|---|
| Monday | 2994 | 5,776.78 | 13,691.28 |
| Tuesday | 3477 | 5,928.11 | 13,674.56 |
| Wednesday | 3498 | 6,058.66 | 13,111.34 |
| Thursday | 3381 | 6,245.42 | 14,047.64 |
| Friday | 3973 | 5,683.31 | 13,113.02 |
| Saturday | 3980 | 5,949.98 | 13,744.38 |
| Sunday | 3012 | 6,026.66 | 13,685.20 |

![amount_09_by_time.png](figures/amount_09_by_time.png)


![amount_10_over_time.png](figures/amount_10_over_time.png)

### 4.6 Card prefix (first 4 digits of masked_pan — aggregated only)

| card_prefix | count | mean | median | std | min | max |
|---|---|---|---|---|---|---|
| 4912 | 2350 | 14,220.82 | 6,249.56 | 21,151.27 | 0.00 | 265,789.65 |
| 5054 | 8619 | 13,467.21 | 5,993.09 | 20,890.39 | -16,994.01 | 600,000.00 |
| 6280 | 13346 | 13,518.98 | 5,882.83 | 20,856.64 | -29,028.26 | 422,678.70 |

### 4.7 Amount vs labelled anomalies (merchant-day level)

| anomaly_type | total_ratio | median_amt_ratio | max_amt_ratio |
|---|---|---|---|
| ATYPICAL_SURGE | 4.43 | 0.93 | 1.88 |
| DROP_VOLUME | 0.39 | 0.90 | 0.68 |
| INTERRUPTION | nan | nan | nan |
| NORMAL | 1.00 | 1.00 | 1.00 |
| SPIKE_AMOUNT | 3.53 | 3.96 | 3.44 |
| SPIKE_DECLINED | 1.12 | 1.14 | 0.87 |

Ratios are relative to the merchant's own normal-day median (1.0 = normal).


![amount_11_vs_labels.png](figures/amount_11_vs_labels.png)

## 5. Data-quality detail

- **Negative (2)**: statuses {'Declined': 2}; |amount| median ratio to merchant median = 0.81 → looks like normal tickets with a flipped sign.
- **Zero (1)**: statuses {'Declined': 1}.
- **Exactly 500 (12)**: categories {'Digital Services & Telecom': 11, 'Food & Dining': 1}.
- **Missing (0)**: statuses {}.
- **600,000 max**: 1 row(s) — round number, robust z = [4.0].
