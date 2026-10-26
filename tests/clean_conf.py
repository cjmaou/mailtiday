from __future__ import annotations
# cleanup_config.py
import os
import re

def clean_env():
    env_path = "config.env"
    if os.path.exists(env_path):
        with open(env_path, "r") as f:
            lines = f.readlines()
        
        # Filter out LLM_CONTEXT_LENGTH lines
        new_lines = [line for line in lines if "LLM_CONTEXT_LENGTH" not in line]
        
        with open(env_path, "w") as f:
            f.writelines(new_lines)
        print("✅ Removed LLM_CONTEXT_LENGTH from config.env")

def clean_python_files():
    # Scan files for any references to llm_context_length and remove/bypass them
    for root, _, files in os.walk("."):
        for file in files:
            if file.endswith(".py") and file != "cleanup_config.py":
                path = os.path.join(root, file)
                with open(path, "r") as f:
                    content = f.read()
                
                if "LLM_CONTEXT_LENGTH" in content or "llm_context_length" in content:
                    # Replace with default or clean up the references
                    cleaned = re.sub(r'int\(os\.getenv\("LLM_CONTEXT_LENGTH".*?\)\)', '4096', content)
                    with open(path, "w") as f:
                        f.write(cleaned)
                    print(f"🧹 Cleaned up context length references in {path}")

if __name__ == "__main__":
    clean_env()
    clean_python_files()