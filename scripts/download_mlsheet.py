import csv
from datasets import load_dataset

data = load_dataset("djeungafrank/email-classification-single-label")
with open("public_emails.csv", "w", newline="", encoding="utf-8") as f:
    out = csv.writer(f)
    out.writerow(["sender", "subject", "body", "category"])
    for split in data.values():
        for row in split:
            out.writerow(["", row["subject"], row["body"], row["labels"]])