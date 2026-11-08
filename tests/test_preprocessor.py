from __future__ import annotations
# gmail_agent/tests/test_preprocessor.py

import os
import sys
import unittest
from email.message import Message
from email.header import Header
from gmail.preprocessor import preprocess_email

class TestFutureProofPreprocessor(unittest.TestCase):

    def test_classifier_inputs_preserve_decoded_subject_and_clean_body(self):
        msg = Message()
        msg["From"] = "Calgary Co-op <no-reply@links.mycalgarycoop.com>"
        msg["Subject"] = Header("Earn 3% on your prescriptions", "utf-8").encode()
        msg["Content-Type"] = "text/html; charset=utf-8"
        msg.set_payload("<p>Membership &amp; patronage</p>")
        result = preprocess_email(
            msg=msg, raw_sender=msg["From"],
            raw_subject="Earn 3% on your prescriptions",
            raw_body="Membership &amp; patronage",
        )
        self.assertEqual(result["subject"], "Earn 3% on your prescriptions")
        self.assertEqual(result["body"], "Membership & patronage")
        self.assertEqual(result["sender"], msg["From"])

    def test_explicit_empty_classifier_inputs_are_not_replaced(self):
        msg = Message()
        msg["From"] = "Original <sender@example.com>"
        msg["Subject"] = "Original subject"
        msg.set_payload("Original body")
        result = preprocess_email(msg=msg, raw_sender="", raw_subject="", raw_body="")
        self.assertEqual(result["sender"], "")
        self.assertEqual(result["subject"], "")
        self.assertEqual(result["body"], "")
    
    def test_interface_contract_with_string_input(self):
        """Verifies that all 6 required keys are returned when input is a raw string."""
        raw_input = "Transaction: AMZN Digital Services"
        result = preprocess_email(raw_input, subject="Your Receipt")
        
        # Verify complete dict structure contract
        self.assertIn("body", result)
        self.assertIn("is_forwarded", result)
        self.assertIn("sender", result)
        self.assertIn("subject", result)
        self.assertIn("date", result)
        self.assertIn("attachments", result)
        
        # Verify expected type output defaults
        self.assertEqual(result["body"], "Transaction: AMZN Digital Services")
        self.assertFalse(result["is_forwarded"])
        self.assertEqual(result["sender"], "")
        self.assertEqual(result["subject"], "Your Receipt")
        self.assertEqual(result["date"], "")
        self.assertEqual(result["attachments"], [])

    def test_interface_contract_with_message_object(self):
        """Verifies parsing, structure unpacking, and key collection from a native Message object."""
        # Construct a simulated native Email object layout
        msg = Message()
        msg["From"] = "Costco Wholesale <receipts@costco.ca>"
        msg["Subject"] = "Fwd: Your Warehouse Receipt"
        msg["Date"] = "Sat, 18 Jul 2026 09:12:00 -0400"
        msg.set_payload("Total Amount: $142.11")
        
        result = preprocess_email(msg)
        
        # Verify dictionary schema compliance
        self.assertEqual(result["sender"], "Costco Wholesale <receipts@costco.ca>")
        self.assertEqual(result["subject"], "Fwd: Your Warehouse Receipt")
        self.assertEqual(result["date"], "Sat, 18 Jul 2026 09:12:00 -0400")
        self.assertTrue(result["is_forwarded"])
        self.assertEqual(result["body"], "Total Amount: $142.11")
        self.assertEqual(result["attachments"], [])

    def test_multihop_mime_envelope(self):
        """Validates systemic auto-forward extraction matching legacy rules."""
        raw_email = "X-Forwarded-To: target@gmail.com\nX-Forwarded-For: user@gmail.com\nContent-Type: text/plain;\n\nTransaction: COSTCO"
        res = preprocess_email(raw_email, "Alert")
        self.assertTrue(res["is_forwarded"])
        self.assertIn("Transaction: COSTCO", res["body"])

    def test_load_and_process_live_input_file(self):
        """Loads configured input file from absolute path and writes output to absolute path."""
        input_file = "/home/john/myrepo/sanitize/input/gmail_input.txt"
        output_file = "/home/john/myrepo/sanitize/output/gmail_output_processed.txt"
        
        print(f"\n\n[INPUT FILE FULL PATH]\n=> {input_file}")
        print(f"[OUTPUT FILE FULL PATH]\n=> {output_file}")
        
        self.assertTrue(os.path.exists(input_file), f"Input file not found at: {input_file}")
        
        with open(input_file, "r", encoding="utf-8") as f:
            raw_file_content = f.read()
            
        result = preprocess_email(raw_file_content, subject="Fwd: Target Transaction Log")
        
        output_data = (
            f"[PREPROCESSOR RESULT]\n"
            f"Is Forwarded Flag Detected: {result['is_forwarded']}\n"
            f"--- Start Cleaned Body Output ---\n"
            f"{result['body']}\n"
            f"--- End Cleaned Body Output ---\n"
        )
        
        print("\n[PREPROCESSOR RESULT SUMMARY]")
        print(output_data)
        
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, "w", encoding="utf-8") as out_f:
            out_f.write(output_data)
            
        print(f"Success: Processed results written to file successfully.\n")
        self.assertTrue(len(result['body'].strip()) > 0)

if __name__ == '__main__':
    runner = unittest.TextTestRunner(verbosity=2)
    suite = unittest.TestSuite()
    
    # Keyword arguments parsing matrix
    if len(sys.argv) > 1 and sys.argv[1] == 'mime':
        suite.addTest(TestFutureProofPreprocessor('test_multihop_mime_envelope'))
        runner.run(suite)
    elif len(sys.argv) > 1 and sys.argv[1] == 'interface':
        suite.addTest(TestFutureProofPreprocessor('test_interface_contract_with_string_input'))
        suite.addTest(TestFutureProofPreprocessor('test_interface_contract_with_message_object'))
        runner.run(suite)
    elif len(sys.argv) > 1 and sys.argv[1] == 'live':
        suite.addTest(TestFutureProofPreprocessor('test_load_and_process_live_input_file'))
        runner.run(suite)
    else:
        print("Executing Master Verification Suite...")
        unittest.main()