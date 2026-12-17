# Categories Definition Review & Updates

**Date**: 2026-11-28  
**Scope**: Canada/USA user email classification  
**File Updated**: `secret/categories.yaml`

## Summary of Changes

This update addresses five key classification issues and adds comprehensive category improvements for North American users.

---

## 1. NEW CATEGORY: CLOUD_POLICY

**Problem**: No dedicated category for cloud provider policy updates (Google Cloud, AWS, Azure).

**Solution**: Added new `CLOUD_POLICY` category to classify cloud service provider communications.

### Category Details
- **Name**: `CLOUD_POLICY`
- **Default Action**: `READ`
- **Requires Action**: `false`
- **Is Purchase**: `false`
- **Keywords**: `CLOUD`, `GOOGLE_CLOUD`, `AWS`, `AZURE`, `GCP`, `CLOUDPLATFORM`, `POLICY`, `PRICING`

### Covers
- Google Cloud Platform (GCP) policy and pricing updates
- Amazon Web Services (AWS) service discontinuation and terms changes
- Microsoft Azure region availability and feature announcements
- Cloud provider security advisories and compliance updates

### Examples
```
Sender: Google Cloud Policy <noreply@google.com>
Subject: Updates to Cloud Storage pricing policy effective next month
Category: CLOUD_POLICY
Confidence: 0.90
Reason: Cloud provider policy or terms update

Sender: AWS Support
Subject: EC2 service deprecation notice for instance type t2.micro
Category: CLOUD_POLICY
Confidence: 0.90
Reason: AWS service lifecycle notification

Sender: Azure Notifications
Subject: Azure region expansion - new data center available
Category: CLOUD_POLICY
Confidence: 0.90
Reason: Azure infrastructure availability update
```

---

## 2. GOVERNMENT - Municipal Services Clarification

**Problem**: City services like Calgary garbage collection weren't clearly classified; could be mistaken for other categories.

**Solution**: Enhanced `GOVERNMENT` category with explicit municipal service examples and keywords.

### Updates to GOVERNMENT Category
- Added municipal service examples (garbage collection, water utilities, transit updates)
- Explicitly clarifies that local government emails are **GOVERNMENT**, never MARKETING or SPAM
- Specifically names Canadian cities (Calgary, Toronto, Vancouver, Edmonton)
- Added keywords: `MUNICIPAL`, `MUNICIPALITY`, `CALGARY`, `TORONTO`, `VANCOUVER`, `EDMONTON`, `GARBAGE`, `COLLECTION`

### Examples Added
```
Sender: City of Calgary <noreply@calgary.ca>
Subject: Garbage collection schedule update for your neighbourhood
Body: Your garbage collection day has changed. New schedule starts [date].
Category: GOVERNMENT
Confidence: 0.95
Reason: Municipal service update from local government

Sender: City of Toronto <notifications@toronto.ca>
Subject: Water main flush notification
Body: Water main flushing is scheduled for your area this week.
Category: GOVERNMENT
Confidence: 0.95
Reason: Municipal utility service update
```

---

## 3. MARKETING - Shopping Centre & Retail Improvements

**Problem**: Shopping centre promotions (CF Chinook Centre) and major retail chains (Walmart Canada, trip.com) needed clarification.

**Solution**: Enhanced `MARKETING` category with explicit examples and keywords for North American retailers.

### Updates to MARKETING Category
- Added CF Chinook Centre shopping centre promotions example
- Added Walmart Canada retail marketing example
- Added trip.com travel deals example
- Explicit guidance: "Shopping centre promotions featuring store offers, event announcements and exclusive deals are MARKETING"
- Explicit guidance: "Retail chain marketing emails from Walmart Canada, Best Buy Canada and similar major retailers offering discounts, flash sales or promotional events are MARKETING"
- Added keywords: `WALMART`, `TRIP`, `CHINOOK`, `EDMONTON_MALL`

### Examples Added to Classification Guidance
```
Sender: CF Chinook Centre
Subject: Exclusive offers and new stores coming soon
Body: Take advantage of this weekend sale.
Category: MARKETING
Confidence: 0.95
Reason: Shopping centre promotional email with retail offers and exclusive deals

Sender: Walmart Canada <promotion@walmart.ca>
Subject: Flash sale today! Save 30% on electronics
Body: Use code WMKEARLY at checkout.
Category: MARKETING
Confidence: 0.95
Reason: Retail promotion with discounts and limited-time offer

Sender: trip.com <deals@trip.com>
Subject: Last-minute hotel deals! Book now and save up to 50%
Body: Exclusive travel offers for your next trip.
Category: MARKETING
Confidence: 0.95
Reason: Travel platform promotional offer with discounted rates
```

---

## 4. WALMART CANADA - Explicitly Set to MARKETING

**Problem**: Walmart Canada marketing emails weren't correctly classified; needed explicit guidance.

**Solution**: Retail chain promotions from major North American retailers are explicitly classified as MARKETING.

### Impact
- Emails from Walmart Canada with discount codes, flash sales, or promotional events → `MARKETING`
- Action: `READ` (not kept, not deleted)
- Added `WALMART` keyword to MARKETING rules
- Example: "Flash sale today! Save 30% on electronics" → MARKETING (0.95 confidence)

---

## 5. TRIP.COM - Explicitly Set to MARKETING

**Problem**: Travel booking site promotions (trip.com) weren't clearly distinguished from actual bookings.

**Solution**: Travel site promotional offers for discounted rates are classified as MARKETING, not TRAVEL_BOOKING.

### Impact
- Emails from trip.com offering discounted rates and travel packages → `MARKETING`
- Emails from trip.com confirming actual bookings (with payment) → `TRAVEL_BOOKING` or `FINANCE_EXPENSE`
- Action: `READ` (not kept, not deleted)
- Added `TRIP` keyword to MARKETING rules
- Example: "Last-minute hotel deals! Book now and save up to 50%" → MARKETING (0.95 confidence)

### Key Distinction
- **trip.com promotion**: "Save 50% on hotels!" → MARKETING
- **trip.com confirmation**: "Booking confirmed. Charged $450 to your card" → FINANCE_EXPENSE

---

## Updated Classification Guidance Examples

The classification_guidance section now includes examples for:
1. CF Chinook Centre shopping centre promotion → MARKETING
2. Walmart Canada flash sale → MARKETING
3. trip.com travel deals → MARKETING
4. Google Cloud policy update → CLOUD_POLICY
5. City of Calgary garbage collection schedule → GOVERNMENT

---

## Keyword Rule Additions

Updated `category_keyword_rules` section:

### CLOUD_POLICY (NEW)
```yaml
- category: CLOUD_POLICY
  keywords: [CLOUD, GOOGLE_CLOUD, AWS, AZURE, GCP, CLOUDPLATFORM, POLICY, PRICING]
```

### GOVERNMENT (ENHANCED)
```yaml
- category: GOVERNMENT
  keywords: [GOVERNMENT, GOVT, GOV, MINISTRY, FEDERAL, PROVINCIAL, MUNICIPAL, MUNICIPALITY, CALGARY, TORONTO, VANCOUVER, EDMONTON, GARBAGE, COLLECTION]
```

### MARKETING (ENHANCED)
```yaml
- category: MARKETING
  keywords: [PROMOTION, PROMOTIONAL, PROMO, ADVERTISING, ADS, OFFER, OFFERS, SALE, DEAL, DEALS, MARKETING, WALMART, TRIP, CHINOOK, EDMONTON_MALL]
```

---

## North America Specific Improvements

This update prioritizes Canada and USA classification scenarios:

### Canadian Examples
- **City of Calgary** garbage collection
- **City of Toronto** water utilities
- **City of Vancouver** transit/community updates
- **City of Edmonton** municipal services
- **Walmart Canada** retail promotions
- **Government of Alberta** (provincial services)
- **GC.ca / Canada.ca** federal services

### USA Examples
- Google Cloud Platform (US-based company)
- AWS (US-based company)
- Microsoft Azure (US-based company)
- Social Security Administration (SSA)
- Local city services (applicable across US)

### Regional Retailers
- Walmart Canada (added)
- Best Buy Canada (mentioned in MARKETING guidance)
- Major mall promotions (CF Chinook Centre, West Edmonton Mall)
- Trip.com (international travel site serving North America)

---

## Validation Results

✓ YAML syntax valid  
✓ 35 total categories (added 1 new)  
✓ CLOUD_POLICY category properly configured  
✓ MARKETING category updated with retail examples  
✓ GOVERNMENT category updated with municipal examples  
✓ Keyword rules enhanced for CLOUD_POLICY, GOVERNMENT, MARKETING  
✓ All examples load and validate correctly  

---

## Migration Notes

- **Backward Compatible**: Existing categories unchanged (except MARKETING and GOVERNMENT descriptions)
- **No Schema Changes**: All new content fits existing category structure
- **Resources**: Rebuild plaintext policy with `scripts/build_prompts.py`; sign a format-3 bundle for production
- **Testing**: Review any previously misclassified emails in these scenarios:
  - Cloud provider policy emails (now have dedicated category)
  - Shopping centre promotions (should be MARKETING)
  - Walmart/retail promotions (should be MARKETING)
  - trip.com deals (should be MARKETING, not TRAVEL_BOOKING)
  - Municipal garbage/utility notices (should be GOVERNMENT, not OTHER)

---

## Files Modified

- `secret/categories.yaml` - Main category definitions file
  - Added `CLOUD_POLICY` category (lines ~505-520)
  - Enhanced `GOVERNMENT` category with municipal examples (lines ~495-510)
  - Enhanced `MARKETING` category with retail examples (lines ~350-365)
  - Updated `classification_guidance` with new examples (lines ~1-70)
  - Updated `category_keyword_rules` with new keywords (lines ~590-620)

## Future Enhancements

Consider adding:
1. Similar categories for other cloud providers (Oracle Cloud, DigitalOcean, Linode)
2. More specific retail chain keywords as needed
3. Provincial government keywords (e.g., SERVICE_ALBERTA, SERVICE_BC)
4. Utility company keywords (hydro, gas, internet providers)
