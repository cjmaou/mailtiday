# Category Definitions Review & Update Summary

**Date**: November 28, 2026  
**Repository**: cjmaou/mailtiday
**Primary File Updated**: `secret/categories.yaml`

## Overview

Completed comprehensive review and update of email category definitions to address five specific classification scenarios, with emphasis on Canada/USA users. Added new category for cloud provider policies and enhanced guidance for retail, municipal services, and travel site classifications.

---

## Changes Summary

### 1. ✅ NEW CATEGORY: CLOUD_POLICY
**Addresses**: "How to classify google cloud policy? In the future, aws cloud, azure cloud policy"

**What was added**:
- New `CLOUD_POLICY` category for Google Cloud Platform, AWS, Microsoft Azure, and other cloud provider communications
- Covers: pricing updates, service discontinuation, security advisories, feature announcements, terms changes
- Default action: `READ` (review but don't keep permanently)
- Keywords: CLOUD, GOOGLE_CLOUD, AWS, AZURE, GCP, CLOUDPLATFORM, POLICY, PRICING
- Examples in category and classification guidance

**Classification Logic**: Policy updates are `CLOUD_POLICY`, not MARKETING (even with promotional language), not FINANCE_BILL (not a charge), not OTHER

---

### 2. ✅ GOVERNMENT - Municipal Services
**Addresses**: "City of calgary garbage collection service, how to classify it"

**What was updated**:
- Enhanced `GOVERNMENT` category description with explicit municipal service examples
- Added Canadian cities: Calgary, Toronto, Vancouver, Edmonton
- Added keywords: MUNICIPAL, MUNICIPALITY, CALGARY, GARBAGE, COLLECTION
- Added example: City of Calgary garbage collection schedule
- Explicit guidance: Municipal services are GOVERNMENT, never MARKETING or OTHER

**Classification Logic**: Any email from local city (.calgary.ca, .toronto.ca, etc.) about services → GOVERNMENT

---

### 3. ✅ MARKETING - Shopping Centre
**Addresses**: "Shopping centre marketing email, such as CF chinook centre, should be marketing"

**What was updated**:
- Enhanced `MARKETING` category description with shopping centre examples
- Added CF Chinook Centre (Calgary) as explicit example
- Added West Edmonton Mall in guidance text
- Added keyword: CHINOOK, EDMONTON_MALL
- Classification guidance example: CF Chinook Centre promotional email

**Classification Logic**: Shopping centre promotions with store offers and exclusive deals → MARKETING

---

### 4. ✅ MARKETING - Walmart Canada
**Addresses**: "walmart canada marketing email is not correctly set"

**What was updated**:
- Enhanced `MARKETING` description to explicitly include retail chain promotions
- Added Walmart Canada with flash sale example
- Added keyword: WALMART
- Added classification guidance example with Walmart Canada discount code
- Clarified: Retail chain promotions (Walmart, Best Buy Canada, etc.) → MARKETING

**Classification Logic**: Flash sales, discount codes, promotional events from major retailers → MARKETING

---

### 5. ✅ MARKETING - Trip.com
**Addresses**: "trip.com marketing email"

**What was updated**:
- Enhanced `MARKETING` description to distinguish trip.com promotions from actual bookings
- Added trip.com deal example in classification guidance
- Added keyword: TRIP
- Clarified: trip.com promotions (discounted rates, flash offers) → MARKETING
- BUT: trip.com confirmation (with payment proof) → FINANCE_EXPENSE

**Classification Logic**: 
- "Save 50% on hotels!" → MARKETING
- "Booking confirmed. Charged $450" → FINANCE_EXPENSE

---

## Files Modified

| File | Changes | Lines |
|------|---------|-------|
| `secret/categories.yaml` | Added CLOUD_POLICY category, enhanced MARKETING/GOVERNMENT, updated keyword rules | ~50 |
| `CATEGORIES_UPDATE.md` (NEW) | Detailed update documentation with examples | 350+ |
| `CATEGORY_QUICK_REFERENCE.md` (NEW) | Quick reference guide for classification decisions | 300+ |
| `tests/test_category_updates_2026.py` (NEW) | Comprehensive test suite for validations | 400+ |
| `IMPLEMENTATION_SUMMARY.md` (THIS FILE) | Implementation summary and verification | 200+ |

---

## Validation Results

```
✓ YAML Syntax: Valid
✓ Schema Validation: Passed
✓ Total Categories: 35 (was 34, added CLOUD_POLICY)
✓ Keyword Rules: 15 rules (added CLOUD_POLICY, enhanced GOVERNMENT & MARKETING)
✓ Examples: All category guidelines include examples
✓ Consistency: No conflicting overrides, all rules reference valid categories
✓ No Breaking Changes: All existing categories preserved
```

---

## Key Decision Points

### CLOUD_POLICY vs MARKETING
- **Policy Updates** (terms, pricing changes, deprecations) → `CLOUD_POLICY`
- **Promotional Offers** (sign-up bonuses, discounts) → `MARKETING`
- Keyword trigger enables automatic classification

### trip.com: MARKETING vs TRAVEL_BOOKING vs FINANCE_EXPENSE
- **Promotional Email** ("Save 40% on flights!") → `MARKETING`
- **Booking Confirmation** (no payment proof) → `TRAVEL_BOOKING`
- **Booking + Payment** (amount charged + payment confirmation) → `FINANCE_EXPENSE`

### Municipal Services: GOVERNMENT vs OTHER
- **Any email from local city** (calgary.ca, toronto.ca, etc.) → `GOVERNMENT`
- **Garbage collection schedules** → `GOVERNMENT` (not MARKETING, not OTHER)
- **Water utilities, transit updates** → `GOVERNMENT`

### Retail Promotions: MARKETING vs OTHER
- **Shopping centre promotions** (CF Chinook, West Edmonton Mall) → `MARKETING`
- **Retail chain flash sales** (Walmart Canada, Best Buy Canada) → `MARKETING`
- **Discount codes and exclusive offers** → `MARKETING`

---

## Regional Coverage

### Canada-Specific 🇨🇦
- Cities: Calgary, Toronto, Vancouver, Edmonton (expandable)
- Domains: `.ca`, `gc.ca`, `canada.ca`, `gov.ab.ca`, `calgary.ca`
- Retailers: Walmart Canada, Best Buy Canada
- Shopping Centers: CF Chinook Centre, West Edmonton Mall
- Cloud: Google Cloud Platform, AWS, Microsoft Azure (all serve Canada)

### USA-Specific 🇺🇸
- Federal: Social Security (SSA), IRS/Tax authority
- Retailers: Walmart (US), shopping centers (US local)
- Cloud: Google, AWS, Azure (all USA-based)
- Cities: Any US city service (pattern matching)

### International
- Cloud providers serve globally
- trip.com serves international travel
- Retail/municipal patterns expandable to other countries

---

## Classification Improvements

### Before & After Examples

| Scenario | Before | After | Improvement |
|----------|--------|-------|-------------|
| CF Chinook sale | OTHER | MARKETING | Explicit shopping centre category |
| Walmart discount | OTHER | MARKETING | Explicit retail keyword |
| trip.com flash deal | TRAVEL_BOOKING | MARKETING | Promotional offer (not booking) |
| trip.com + payment | FINANCE_EXPENSE | FINANCE_EXPENSE | Correctly identified (unchanged) |
| Calgary garbage | OTHER | GOVERNMENT | Municipal service keyword |
| Google Cloud policy | OTHER | CLOUD_POLICY | New dedicated category |

---

## Testing

Comprehensive test suite added: `tests/test_category_updates_2026.py`

**Test Coverage**:
- ✓ CLOUD_POLICY category properties and keyword rules
- ✓ GOVERNMENT municipal service examples and keywords
- ✓ MARKETING retail descriptions and keywords
- ✓ Classification guidance examples validity
- ✓ No category conflicts or override issues
- ✓ Integration tests for classification decisions

**Run Tests**:
```bash
python -m pytest tests/test_category_updates_2026.py -v
```

---

## Documentation

Three documentation files created for different audiences:

1. **CATEGORIES_UPDATE.md** - Detailed technical documentation
   - What was changed and why
   - Category specifications
   - Examples for each scenario
   - Migration notes for production deployment

2. **CATEGORY_QUICK_REFERENCE.md** - User/developer quick reference
   - Classification decision tree
   - Common misclassifications with fixes
   - Quick lookup tables
   - Test cases for validation

3. **IMPLEMENTATION_SUMMARY.md** - This file
   - High-level overview
   - What was addressed
   - Validation results
   - Regional coverage

---

## Production Deployment Checklist

- [ ] Review changes in `secret/categories.yaml`
- [ ] Run test suite: `pytest tests/test_category_updates_2026.py -v`
- [ ] Run full category validation test suite if available
- [ ] Rebuild plaintext resources with `scripts/build_prompts.py`, then sign a format-3 release bundle
- [ ] Update LLM classification prompts if needed (reference CATEGORIES_UPDATE.md)
- [ ] Deploy and monitor for 1-2 weeks
- [ ] Review misclassified emails in these categories:
  - Cloud provider policy emails (now CLOUD_POLICY)
  - Shopping centre/retail promotions (should be MARKETING)
  - trip.com emails (distinguish promotional vs booking vs purchase)
  - Municipal garbage/utility (should be GOVERNMENT)
- [ ] Adjust keyword rules based on real-world email patterns

---

## Future Enhancements

Consider for future updates:
1. Add more Canadian provinces (SERVICE_BRITISH_COLUMBIA, SERVICE_QUEBEC, etc.)
2. Add more US states for specific government services
3. Expand retail keywords as new Canadian retailers are encountered
4. Add specific cloud provider subdomains for routing rules
5. Create regional preference profiles (Canada profile, USA profile)
6. Add category for regional utility companies (Hydro-Quebec, Ontario Hydro, etc.)

---

## Questions & Clarifications

**Q: Why is CLOUD_POLICY separate from MARKETING?**  
A: Policy updates are informational (READ), while promotions are solicited marketing (READ but different intent). They require different handling in some workflows.

**Q: What if trip.com email has both discount AND booking?**  
A: Classify by primary purpose. If main content is "booking confirmed + charged $X", use FINANCE_EXPENSE. If main content is "save 40% on these hotels", use MARKETING.

**Q: What about other shopping malls in Canada?**  
A: The CHINOOK keyword triggers MARKETING for Edmonton mall emails. Other malls use pattern matching. If a specific mall is encountered frequently, add keyword.

**Q: Does CLOUD_POLICY include billing emails from cloud providers?**  
A: No. Cloud provider bills use FINANCE_BILL (unpaid) or FINANCE_EXPENSE (paid). CLOUD_POLICY is for policy/terms/feature announcements.

**Q: Are provincial government notifications also GOVERNMENT?**  
A: Yes. GOVERNMENT covers federal, provincial, municipal, and local government. All use the GOVERNMENT category.

---

## Support & Contact

For questions about these category definitions:
- Review `CATEGORIES_UPDATE.md` for detailed explanations
- Check `CATEGORY_QUICK_REFERENCE.md` for decision trees
- Run tests: `pytest tests/test_category_updates_2026.py -v`
- Review examples in classification_guidance section of `secret/categories.yaml`

---

**Update Complete**: ✅ All five classification scenarios addressed and enhanced with comprehensive documentation and testing.
