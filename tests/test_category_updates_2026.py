"""
Test cases for category updates (2026-11-28)

Tests the following improvements:
1. Cloud-provider policy labels normalize to PERSONAL
2. GOVERNMENT category clarifications for municipal services (Calgary garbage collection)
3. MARKETING clarifications for shopping centres (CF Chinook) and retail (Walmart Canada)
4. MARKETING clarifications for travel sites (trip.com)
5. Enhanced keyword rules for all updated categories
"""

import pytest


class TestCloudPolicyCategory:
    """Legacy cloud policy labels normalize into the smaller taxonomy."""

    def test_cloud_policy_exists(self):
        """CLOUD_POLICY category should be defined"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        assert config.get_category('CLOUD_POLICY') is not None

    def test_cloud_policy_default_action(self):
        """Cloud policy labels use the surviving PERSONAL action."""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        assert config.get_default_action('CLOUD_POLICY') == 'KEEP'

    def test_cloud_policy_requires_action(self):
        """Cloud policy labels normalize to personal account notices."""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        assert config.get_requires_action('CLOUD_POLICY') is True

    def test_cloud_policy_not_purchase(self):
        """CLOUD_POLICY should not be marked as purchase"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        assert config.get_is_purchase('CLOUD_POLICY') is False

    def test_cloud_policy_keyword_rule(self):
        """CLOUD_POLICY should have keyword rules"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        rules = config.get_category_keyword_rules()
        cloud_rule = next((r for r in rules if r['category'] == 'PERSONAL'), None)
        
        assert cloud_rule is not None
        assert 'CLOUD' in cloud_rule['keywords']
        assert 'AWS' in cloud_rule['keywords']
        assert 'AZURE' in cloud_rule['keywords']
        assert 'GCP' in cloud_rule['keywords']
        assert 'POLICY' in cloud_rule['keywords']
        assert 'PRICING' in cloud_rule['keywords']

    def test_cloud_policy_examples_in_category(self):
        """CLOUD_POLICY is accepted as a legacy name for PERSONAL."""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('CLOUD_POLICY')

        assert category is not None
        assert 'cloud' in str(category.get('description', '')).lower()

    def test_cloud_policy_description_keywords(self):
        """PERSONAL includes routine software and cloud-service notices."""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('CLOUD_POLICY')

        assert category is not None
        assert 'cloud' in str(category.get('description', '')).lower()


class TestGovernmentMunicipalServices:
    """Tests for GOVERNMENT category municipal service improvements"""

    def test_government_mentions_municipal(self):
        """GOVERNMENT description should mention municipal services"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('GOVERNMENT')
        description = category['description']
        
        assert 'municipal' in description.lower()
        assert 'garbage collection' in description.lower()

    def test_government_mentions_calgary(self):
        """GOVERNMENT description should mention Canadian cities"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('GOVERNMENT')
        description = category['description']
        
        assert 'Calgary' in description
        assert 'Toronto' in description
        assert 'Vancouver' in description

    def test_government_calgary_garbage_example(self):
        """GOVERNMENT examples should include Calgary garbage collection"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('GOVERNMENT')
        
        examples = category.get('examples', [])
        calgary_garbage_ex = next(
            (ex for ex in examples if 'Calgary' in ex and 'garbage' in ex.lower()),
            None
        )
        assert calgary_garbage_ex is not None

    def test_government_keyword_rule_updated(self):
        """GOVERNMENT keyword rule should include municipal keywords"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        rules = config.get_category_keyword_rules()
        govt_rule = next((r for r in rules if r['category'] == 'GOVERNMENT'), None)
        
        assert govt_rule is not None
        keywords = govt_rule['keywords']
        assert 'MUNICIPAL' in keywords or 'MUNICIPALITY' in keywords
        assert 'CALGARY' in keywords
        assert 'GARBAGE' in keywords or 'COLLECTION' in keywords

    def test_government_toronto_water_example(self):
        """GOVERNMENT examples should include Toronto water utilities"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('GOVERNMENT')
        
        examples = category.get('examples', [])
        toronto_water_ex = next(
            (ex for ex in examples if 'Toronto' in ex and 'water' in ex.lower()),
            None
        )
        assert toronto_water_ex is not None


class TestMarketingRetailImprovements:
    """Tests for MARKETING category improvements for retail/shopping"""

    def test_marketing_mentions_shopping_centre(self):
        """MARKETING description should mention shopping centres"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('MARKETING')
        description = category['description']
        
        assert 'shopping centre' in description.lower()

    def test_marketing_mentions_walmart_canada(self):
        """MARKETING description should mention Walmart Canada"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('MARKETING')
        description = category['description']
        
        assert 'Walmart Canada' in description

    def test_marketing_mentions_trip_com(self):
        """MARKETING description should mention trip.com"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('MARKETING')
        description = category['description']
        
        assert 'trip.com' in description

    def test_marketing_mentions_cf_chinook(self):
        """MARKETING description should mention CF Chinook Centre"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        category = config.get_category('MARKETING')
        description = category['description']
        
        assert 'CF Chinook' in description or 'Chinook' in description

    def test_marketing_keyword_rule_includes_walmart(self):
        """MARKETING keyword rule should include WALMART"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        rules = config.get_category_keyword_rules()
        marketing_rule = next((r for r in rules if r['category'] == 'MARKETING'), None)
        
        assert marketing_rule is not None
        assert 'WALMART' in marketing_rule['keywords']

    def test_marketing_keyword_rule_includes_trip(self):
        """MARKETING keyword rule should include TRIP"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        rules = config.get_category_keyword_rules()
        marketing_rule = next((r for r in rules if r['category'] == 'MARKETING'), None)
        
        assert marketing_rule is not None
        assert 'TRIP' in marketing_rule['keywords']

    def test_marketing_keyword_rule_includes_chinook(self):
        """MARKETING keyword rule should include CHINOOK"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        rules = config.get_category_keyword_rules()
        marketing_rule = next((r for r in rules if r['category'] == 'MARKETING'), None)
        
        assert marketing_rule is not None
        assert 'CHINOOK' in marketing_rule['keywords']

    def test_marketing_walmart_example_in_guidance(self):
        """Classification guidance should include Walmart Canada example"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        guidance = config.config.get('classification_guidance', '')
        
        assert 'Walmart Canada' in guidance
        assert 'MARKETING' in guidance

    def test_marketing_trip_example_in_guidance(self):
        """Classification guidance should include trip.com example"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        guidance = config.config.get('classification_guidance', '')
        
        assert 'trip.com' in guidance
        assert 'MARKETING' in guidance

    def test_marketing_chinook_example_in_guidance(self):
        """Classification guidance should include CF Chinook example"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        guidance = config.config.get('classification_guidance', '')
        
        assert 'CF Chinook' in guidance or 'Chinook Centre' in guidance
        assert 'MARKETING' in guidance


class TestClassificationGuidanceExamples:
    """Tests for classification guidance examples"""

    def test_guidance_includes_cloud_policy_example(self):
        """Guidance should route routine Google Cloud policy mail to PERSONAL."""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        guidance = config.config.get('classification_guidance', '')
        
        assert 'Google Cloud Policy' in guidance
        assert 'PERSONAL' in guidance

    def test_guidance_includes_calgary_garbage_example(self):
        """Guidance should include Calgary garbage collection example"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        guidance = config.config.get('classification_guidance', '')
        
        assert 'City of Calgary' in guidance
        assert 'garbage collection' in guidance.lower()
        assert 'GOVERNMENT' in guidance

    def test_guidance_examples_all_valid_categories(self):
        """All examples in guidance should reference valid categories"""
        from gmail.category_config import CategoryConfig
        import re
        
        config = CategoryConfig('secret')
        guidance = config.config.get('classification_guidance', '')
        valid_categories = set(config.get_categories().keys())
        
        # Extract all category mentions
        category_matches = re.findall(r'"category":\s*"([A-Z_]+)"', guidance)
        
        for cat in category_matches:
            assert cat in valid_categories, f"Unknown category in examples: {cat}"


class TestCategoryValidation:
    """Tests for overall category validation"""

    def test_all_categories_valid(self):
        """All categories should pass validation"""
        from gmail.category_config import CategoryConfig
        
        config = CategoryConfig('secret')
        # If we got here, validation passed
        assert config.get_categories() is not None

    def test_category_count_is_smaller_after_consolidation(self):
        """The consolidated category taxonomy omits retired category names."""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        categories = config.get_categories()
        assert len(categories) == 12
        assert set(categories) == {
            'FINANCE_EXPENSE', 'FINANCE_ALERT', 'ACCOUNT_SECURITY',
            'URGENT_ACTION_REQUIRED', 'ORDER_CONFIRMATION', 'TRAVEL_BOOKING',
            'PERSONAL', 'CAREER', 'JOB_SEARCH', 'MARKETING', 'GOVERNMENT',
            'NEEDS_REVIEW',
        }
        assert not ({
            'FINANCE_BILL', 'FINANCE_TAX', 'PERSONAL_ADMIN', 'WORK_IMPORTANT',
            'JOB', 'SOFTWARE_SUBSCRIPTIONS', 'HEALTHCARE',
        } & set(categories))

    def test_no_conflicting_overrides(self):
        """No conflicting READ/KEEP overrides"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        
        read = set(config.get_force_read_categories())
        keep = set(config.get_force_keep_categories()) | set(config.get_never_read_categories())
        
        # Should have no overlap
        assert len(read & keep) == 0

    def test_all_keyword_rules_valid(self):
        """All keyword rules should reference valid categories"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        
        valid_categories = set(config.get_categories().keys())
        rules = config.get_category_keyword_rules()
        
        for rule in rules:
            category = rule.get('category')
            assert category in valid_categories, f"Unknown category in rules: {category}"


class TestClassificationDecisions:
    """Integration-style tests for classification decisions"""

    def test_cloud_policy_uses_personal_after_category_removal(self):
        """Routine cloud-provider policy notices use the surviving PERSONAL category."""
        # This documents the decision: a Google Cloud pricing email
        # announcing changes is PERSONAL, not MARKETING,
        # even if it has promotional language
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        
        # The removed category remains accepted as a legacy input only.
        cloud_policy = config.get_category('CLOUD_POLICY')
        marketing = config.get_category('MARKETING')
        personal = config.get_category('PERSONAL')
        
        assert cloud_policy == personal
        assert marketing is not None
        assert cloud_policy['default_action'] == 'KEEP'
        assert marketing['default_action'] == 'READ'

    def test_municipal_service_distinct_from_marketing(self):
        """Municipal garbage collection is GOVERNMENT, not MARKETING"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        
        govt = config.get_category('GOVERNMENT')
        marketing = config.get_category('MARKETING')
        
        assert govt is not None
        assert marketing is not None
        
        # Both require action, but are distinct categories
        assert govt['default_action'] == 'KEEP'
        assert marketing['default_action'] == 'READ'

    def test_retail_marketing_distinct_from_other(self):
        """Walmart/trip.com promotions are MARKETING, not OTHER"""
        from gmail.category_config import CategoryConfig
        config = CategoryConfig('secret')
        
        marketing = config.get_category('MARKETING')
        other = config.get_category('OTHER')
        
        assert marketing is not None
        assert other is not None
        
        # Both have descriptions
        assert marketing['description']
        assert other['description']
        
        # MARKETING should explicitly mention Walmart and trip.com
        marketing_desc = marketing['description']
        assert 'Walmart' in marketing_desc
        assert 'trip.com' in marketing_desc


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
