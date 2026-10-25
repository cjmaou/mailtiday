from __future__ import annotations
# ai_agent/tests/test_utils.py
import unittest
import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.file_utils import FileManager
from utils.email_utils import EmailProcessor

class TestUtils(unittest.TestCase):
    """Unit tests for utility classes"""
    
    def setUp(self):
        """Set up test environment"""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.file_manager = FileManager(self.temp_dir.name)
        
        # Create mock settings for email processor
        class MockSettings:
            pass
        
        self.mock_settings = MockSettings()
        self.email_processor = EmailProcessor(self.mock_settings)
    
    def tearDown(self):
        """Clean up test environment"""
        self.temp_dir.cleanup()
    
    def test_file_manager_write_read(self):
        """Test file write and read operations"""
        test_file = Path(self.temp_dir.name) / "test.txt"
        test_content = "Hello, World!"
        
        # Write file
        self.file_manager.write_text_file(test_file, test_content)
        self.assertTrue(test_file.exists())
        
        # Read file
        content = self.file_manager.read_text_file(test_file)
        self.assertEqual(content, test_content)
    
    def test_file_manager_json_operations(self):
        """Test JSON operations"""
        test_file = Path(self.temp_dir.name) / "test.json"
        test_data = {"name": "test", "value": 123}
        
        # Write JSON
        self.file_manager.write_json_file(test_file, test_data)
        
        # Read JSON
        data = self.file_manager.read_json_file(test_file)
        self.assertEqual(data, test_data)
    
    def test_file_manager_get_file_info(self):
        """Test file info extraction"""
        test_file = Path(self.temp_dir.name) / "info.txt"
        self.file_manager.write_text_file(test_file, "test content")
        
        info = self.file_manager.get_file_info(test_file)
        self.assertEqual(info['name'], "info.txt")
        self.assertTrue(info['size_bytes'] > 0)
        self.assertTrue(info['is_file'])
    
    def test_email_utils_newsletter_detection(self):
        """Test newsletter detection"""
        # Test newsletter email
        is_newsletter = self.email_processor.is_newsletter(
            "newsletter@example.com", 
            "Weekly Newsletter"
        )
        self.assertTrue(is_newsletter)
        
        # Test normal email
        is_newsletter = self.email_processor.is_newsletter(
            "john@example.com",
            "Meeting tomorrow"
        )
        self.assertFalse(is_newsletter)
    
    def test_email_utils_promotion_detection(self):
        """Test promotion detection"""
        is_promotion = self.email_processor.is_promotion(
            "store@example.com",
            "50% OFF Sale Today!"
        )
        self.assertTrue(is_promotion)
    
    def test_email_utils_sender_categorization(self):
        """Test sender categorization"""
        # Personal email
        category = self.email_processor.categorize_sender_type("user@gmail.com")
        self.assertEqual(category, "personal")
        
        # Business email
        category = self.email_processor.categorize_sender_type("contact@company.com")
        self.assertEqual(category, "business")
        
        # System email
        category = self.email_processor.categorize_sender_type("noreply@google.com")
        self.assertEqual(category, "system")
    
    def test_email_utils_urgency_score(self):
        """Test urgency score calculation"""
        # Urgent email
        score = self.email_processor.calculate_urgency_score(
            "URGENT: Need response ASAP!",
            "This is critical and time sensitive"
        )
        self.assertGreater(score, 0.5)
        
        # Normal email
        score = self.email_processor.calculate_urgency_score(
            "Weekly update",
            "Here's what happened this week"
        )
        self.assertLess(score, 0.3)

if __name__ == "__main__":
    unittest.main()