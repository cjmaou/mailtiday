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
- Routine **Google Cloud**, **AWS**, and **Microsoft Azure** policy notices → PERSONAL
- Paid renewals → FINANCE_EXPENSE; unpaid bills → FINANCE_ALERT
- Required confirmation or service expiration → URGENT_ACTION_REQUIRED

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
│  └─ Is it legal/court/regulatory, health authority, or tax? → GOVERNMENT
├─ NO: Continue...

Is it a promotional offer or discount?
├─ YES: MARKETING
│  └─ Routine personal software/service policy? → PERSONAL
├─ NO: Continue...

Is it a completed purchase/payment?
├─ YES: FINANCE_EXPENSE
├─ NO: Continue...

Is it an outstanding bill/invoice or financial account alert?
├─ YES: FINANCE_ALERT
├─ NO: Continue...

Is it a travel/hotel booking confirmation?
├─ YES: TRAVEL_BOOKING (if no payment proof)
│  └─ Has payment proof? → FINANCE_EXPENSE
├─ NO: Continue...

Is it a shipping/delivery update?
├─ YES: ORDER_CONFIRMATION
├─ NO: Continue...

Is it work or direct hiring correspondence?
├─ YES: CAREER (job-board recommendations remain JOB_SEARCH)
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
| Google Cloud pricing update | OTHER | PERSONAL | Routine service policy notice |
| City of Toronto water alert | OTHER | GOVERNMENT | Municipal service |
| trip.com booking confirmation | MARKETING | FINANCE_EXPENSE* | Actual purchase with payment |

*Only if payment confirmation is included; without payment → TRAVEL_BOOKING

---

## Action by Category

| Category | Default Action | Keep? | Delete? |
|---|---|---|---|
| MARKETING | READ | ❌ | ❌ |
| GOVERNMENT | KEEP | ✅ | ❌ |
| FINANCE_EXPENSE | GENERATE | ✅ | ❌ |
| TRAVEL_BOOKING | KEEP | ✅ | ❌ |
| ORDER_CONFIRMATION | KEEP | ✅ | ❌ |
| CAREER | KEEP | ✅ | ❌ |
| FINANCE_ALERT | KEEP | ✅ | ❌ |
| PERSONAL | KEEP | ✅ | ❌ |
| JOB_SEARCH | READ | ❌ | ❌ |

---

## Keyword Triggers

### PERSONAL
- Personal administrative notices, routine software/cloud service policies, and personal medical care notices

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
Expected: PERSONAL ✓
```

---

## For LLM Classification Prompts

When updating prompts, emphasize:
1. **Shopping centres** are commercial establishments → classify their promotions as MARKETING
2. **Retail chains** (Walmart, Best Buy, etc.) → promotions are MARKETING
3. **Travel sites** (trip.com, booking.com) → promotions are MARKETING, confirmations with payment are FINANCE_EXPENSE
4. **Cloud providers** (Google, AWS, Azure) → routine policy updates are PERSONAL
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
- IRS / Tax Authority → GOVERNMENT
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
- Routine cloud-service policy = PERSONAL; paid renewals, unpaid bills, and required action use FINANCE_EXPENSE, FINANCE_ALERT, and URGENT_ACTION_REQUIRED respectively
