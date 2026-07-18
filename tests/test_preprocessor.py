# gmail_agent/tests/test_preprocessor.py

import os
import unittest
from gmail.preprocessor import preprocess_email

class TestFutureProofPreprocessor(unittest.TestCase):
    
    def test_multihop_mime_envelope(self):
        raw_email = "X-Forwarded-To: target@gmail.com\nX-Forwarded-For: user@gmail.com\nContent-Type: text/plain;\n\nTransaction: COSTCO"
        res = preprocess_email(raw_email, "Alert")
        self.assertTrue(res["is_forwarded"])
        self.assertIn("Transaction: COSTCO", res["body"])

    def test_load_and_process_live_input_file(self):
        """Loads configured input file from absolute path and writes output to absolute path."""
        
        # 1. Variables defined explicitly with their full absolute paths in the sanitize project
        input_file = "/home/john/myrepo/sanitize/input/gmail_input.txt"
        output_file = "/home/john/myrepo/sanitize/output/gmail_output_processed.txt"
        
        # 2. Print out the full absolute paths
        print(f"\n\n[INPUT FILE FULL PATH]\n=> {input_file}")
        print(f"[OUTPUT FILE FULL PATH]\n=> {output_file}")
        
        # Guard against missing input files
        self.assertTrue(os.path.exists(input_file), f"Input file not found at: {input_file}")
        
        # Read raw source data
        with open(input_file, "r", encoding="utf-8") as f:
            raw_file_content = f.read()
            
        # Process the content using the preprocessor pipeline
        result = preprocess_email(raw_file_content, subject="Fwd: Target Transaction Log")
        
        # Formulate output text structure
        output_data = (
            f"[PREPROCESSOR RESULT]\n"
            f"Is Forwarded Flag Detected: {result['is_forwarded']}\n"
            f"--- Start Cleaned Body Output ---\n"
            f"{result['body']}\n"
            f"--- End Cleaned Body Output ---\n"
        )
        
        # Display results on terminal console
        print("\n[PREPROCESSOR RESULT SUMMARY]")
        print(output_data)
        
        # Ensure target output directories exist and write to disk
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, "w", encoding="utf-8") as out_f:
            out_f.write(output_data)
            
        print(f"Success: Processed results written to file successfully.\n")
        self.assertTrue(len(result['body'].strip()) > 0)

if __name__ == '__main__':
    import sys
    
    # Create the test execution runner
    runner = unittest.TextTestRunner(verbosity=2)
    suite = unittest.TestSuite()
    
    # Check for specific arguments to run a chosen case
    if len(sys.argv) > 1 and sys.argv[1] == 'mime':
        print("Running: test_multihop_mime_envelope")
        suite.addTest(TestFutureProofPreprocessor('test_multihop_mime_envelope'))
        runner.run(suite)
        
    elif len(sys.argv) > 1 and sys.argv[1] == 'live':
        print("Running: test_load_and_process_live_input_file")
        suite.addTest(TestFutureProofPreprocessor('test_load_and_process_live_input_file'))
        runner.run(suite)
        
    else:
        # If no arguments (or 'all') are passed, run everything standard
        print("Running all test cases...")
        unittest.main()