# start from a copy of the original
cp gmail/public_emails.csv gmail/public_emails_augmented.csv

# add each AI-drafted file
for f in gmail/public_email_train_*.csv; do
  echo "Importing $f"
  python3 -m gmail.add_training_data --base gmail/public_emails_augmented.csv --import "$f" \
    --allow ACCOUNT_SECURITY FINANCE_ACCOUNT_ACTIVITY FINANCE_BILL FINANCE_OBLIGATION FINANCE_REPORT
done

# step 3
# rebuild the model once, after all imports
#python3 -m gmail.public_model --csv gmail/public_emails_augmented.csv --min-domains 1 --out gmail/email_classifier_model.json