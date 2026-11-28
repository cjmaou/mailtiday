# Quick Reference: Email Classification for Canada/USA Users

## Major Retailers & Services

### Shopping & Malls 🛍️
- **CF Chinook Centre** (Calgary) → MARKETING
- **West Edmonton Mall** → MARKETING
- **Walmart Canada** → MARKETING
- **Best Buy Canada** → MARKETING
- Any mall promotions with store offers → MARKETING

### Travel & Booking ✈️
- **trip.com deals** (discounted rates, flash offers) → MARKETING
- **trip.com confirmation** (actual booking with payment) → TRAVEL_BOOKING or FINANCE_EXPENSE
- **IHG promotions** (bonus points, discounts) → MARKETING
- **IHG confirmation** (reservation details without payment proof) → TRAVEL_BOOKING

### Cloud Services ☁️
- **Google Cloud Platform** policy updates → CLOUD_POLICY
- **AWS** (Amazon Web Services) announcements → CLOUD_POLICY
- **Microsoft Azure** infrastructure updates → CLOUD_POLICY
- **GCP** pricing changes → CLOUD_POLICY

### Municipal Services 🏛️
- **City of Calgary** garbage collection → GOVERNMENT
- **City of Toronto** water main updates → GOVERNMENT
- **City of Vancouver** transit alerts → GOVERNMENT
- **City of Edmonton** community notices → GOVERNMENT
- Any local city service from `.ca` domain → GOVERNMENT

### Retail Promotions 🎯
- Flash sales → MARKETING
- Discount codes → MARKETING
- Loyalty rewards offers → MARKETING
- Seasonal sales → MARKETING

---

## Classification Decision Tree

```
Is it from a government body?
├─ YES: GOVERNMENT
│  └─ Is it legal/court/regulatory? → GOVERNMENT_LEGAL
│  └─ Is it health authority? → GOVERNMENT_HEALTH
│  └─ Is it tax? → FINANCE_TAX
├─ NO: Continue...

Is it a promotional offer or discount?
├─ YES: MARKETING
│  └─ Cloud provider policy (not promotional)? → CLOUD_POLICY
├─ NO: Continue...

Is it a completed purchase/payment?
├─ YES: FINANCE_EXPENSE
├─ NO: Continue...

Is it an outstanding bill/invoice?
├─ YES: FINANCE_BILL
├─ NO: Continue...

Is it a travel/hotel booking confirmation?
├─ YES: TRAVEL_BOOKING (if no payment proof)
│  └─ Has payment proof? → FINANCE_EXPENSE
├─ NO: Continue...

Is it a shipping/delivery update?
├─ YES: SHIPPING_UPDATE
├─ NO: Continue...

Is it work-related?
├─ YES: WORK_NOTIFICATION or JOB (if interview/hiring)
├─ NO: Continue...

Default → KEEP or READ depending on importance
```

---

## Common Misclassifications (BEFORE / AFTER)

| Email Type | Before | After | Reason |
|---|---|---|---|
| CF Chinook Centre sale | OTHER | MARKETING | Added shopping centre examples |
| Walmart Canada discount | OTHER | MARKETING | Added Walmart keyword |
| trip.com flash deal | TRAVEL_BOOKING | MARKETING | Promotional offer, not booking |
| Calgary garbage schedule | OTHER | GOVERNMENT | Municipal service |
| Google Cloud pricing update | OTHER | CLOUD_POLICY | New category for cloud policies |
| City of Toronto water alert | OTHER | GOVERNMENT | Municipal service |
| trip.com booking confirmation | MARKETING | FINANCE_EXPENSE* | Actual purchase with payment |

*Only if payment confirmation is included; without payment → TRAVEL_BOOKING

---

## Action by Category

| Category | Default Action | Keep? | Delete? |
|---|---|---|---|
| MARKETING | READ | ❌ | ❌ |
| GOVERNMENT | KEEP | ✅ | ❌ |
| CLOUD_POLICY | READ | ❌ | ❌ |
| FINANCE_EXPENSE | GENERATE | ✅ | ❌ |
| TRAVEL_BOOKING | KEEP | ✅ | ❌ |
| SHIPPING_UPDATE | READ | ❌ | ❌ |
| WORK_NOTIFICATION | READ | ❌ | ❌ |

---

## Keyword Triggers

### CLOUD_POLICY
- Cloud Platform, GCP, AWS, Azure, Pricing Policy

### GOVERNMENT
- Calgary, Toronto, Vancouver, Edmonton, Garbage, Municipal, Provincial

### MARKETING
- Walmart, trip.com, Chinook, Sale, Promotion, Discount, Offer

### FINANCE_EXPENSE
- Purchase confirmation, Payment, Charged, Merchant, Amount, Card

---

## Examples for Testing

### Test Case 1: Shopping Centre
```
From: CF Chinook Centre <marketing@cfchinook.com>
Subject: Exclusive Boxing Day Sale - Up to 70% Off
Body: This weekend only! Visit our partner stores for amazing deals...
Expected: MARKETING ✓
```

### Test Case 2: Walmart Promotion
```
From: Walmart Canada <deals@walmart.ca>
Subject: Flash Sale - 50% Off Electronics Today Only
Body: Use code FLASH50 at checkout. Offer ends tonight at 11:59 PM.
Expected: MARKETING ✓
```

### Test Case 3: trip.com Deal
```
From: trip.com <deals@trip.com>
Subject: Last-Minute Flight Deals - Save 40%
Body: Book now and save on flights to Mexico. Limited seats available.
Expected: MARKETING ✓
```

### Test Case 4: trip.com Booking Confirmation
```
From: trip.com <confirmation@trip.com>
Subject: Booking Confirmed - Flight CA-123456
Body: Your flight is confirmed. Charged $750.00 to Visa ending in 1234.
Expected: FINANCE_EXPENSE ✓
```

### Test Case 5: Calgary Garbage
```
From: City of Calgary <noreply@calgary.ca>
Subject: Your Garbage Collection Schedule Has Changed
Body: Starting next month, your garbage collection day moves from Thursday to Tuesday.
Expected: GOVERNMENT ✓
```

### Test Case 6: Cloud Policy
```
From: Google Cloud <noreply@google.com>
Subject: Important: Cloud Storage Pricing Changes
Body: Effective next quarter, storage pricing will update. See details...
Expected: CLOUD_POLICY ✓
```

---

## For LLM Classification Prompts

When updating prompts, emphasize:
1. **Shopping centres** are commercial establishments → classify their promotions as MARKETING
2. **Retail chains** (Walmart, Best Buy, etc.) → promotions are MARKETING
3. **Travel sites** (trip.com, booking.com) → promotions are MARKETING, confirmations with payment are FINANCE_EXPENSE
4. **Cloud providers** (Google, AWS, Azure) → policy updates are CLOUD_POLICY, not MARKETING
5. **Local cities** (Calgary, Toronto, Vancouver, Edmonton) → service updates are GOVERNMENT, never MARKETING or OTHER
6. **Garbage collection** schedules from municipalities → GOVERNMENT

---

## Regional Focus: Canada 🇨🇦

### Cities Explicitly Supported
- Calgary, Alberta
- Toronto, Ontario
- Vancouver, British Columbia
- Edmonton, Alberta
- Other major Canadian cities via pattern matching

### Domains
- `.ca` (Canada-specific)
- `gc.ca` (Government of Canada)
- `canada.ca` (Federal services)
- `gov.ab.ca` (Alberta government)
- `calgary.ca` (City of Calgary)
- etc.

---

## Regional Focus: USA 🇺🇸

### Federal Agencies
- Social Security (SSA) → GOVERNMENT
- IRS / Tax Authority → FINANCE_TAX
- Local city services → GOVERNMENT

### Major Retailers
- Walmart (US locations) → MARKETING
- Best Buy → MARKETING
- Local shopping centers → MARKETING

### Cloud Providers (All USA-based)
- Google Cloud Platform
- Amazon Web Services (AWS)
- Microsoft Azure

---

## Notes

- Always check **exact domain** when available
- Promotional content = MARKETING (even from travel/retail sites)
- Booking confirmation = TRAVEL_BOOKING (unless payment confirmed)
- Actual purchase = FINANCE_EXPENSE (payment + merchant + amount)
- Government service = GOVERNMENT (regardless of topic)
- Cloud policy = CLOUD_POLICY (not MARKETING, even if sales-y)
