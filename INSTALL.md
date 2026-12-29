# Publisher and developer installation

This file is for the source checkout and is not included in customer releases.
For customer setup and usage, see [USER_INSTALL.md](USER_INSTALL.md).

## Run from source

Use Python 3.12. Install the dependencies and configure the application as
described in the [README](README.md#run-from-source).

## Build a release

Build natively on each target operating system and architecture. Use a fresh
Python 3.12 environment with `requirements-release.txt`, a complete signed
resource bundle, and a Google Desktop OAuth client JSON. The client secret is
embedded in the executable and can be extracted; never include user tokens,
private signing keys, or a confidential web-client secret.

Follow [docs/RELEASES.md](docs/RELEASES.md) for signing, build, audit, testing,
and publishing instructions. The customer ZIP includes `USER_INSTALL.md` and
does not include this publisher guide.

.venv/bin/python scripts/build_release.py \
  --output-dir build/nuitka-release \
  --artifact-dir dist \
  --clean \
  --clean-artifacts

## train ML public model

# start from a copy of the original
cp gmail/public_emails.csv gmail/public_emails_augmented.csv

# add each AI-drafted file
for f in gmail/public_email_train*.csv; do
  python3 -m gmail.add_training_data --base gmail/public_emails_augmented.csv --import "$f"
done

# rebuild the model once, after all imports
cp gmail/email_classifier_model.json gmail/email_classifier_model.backup.json
python3 -m gmail.public_model --csv gmail/public_emails_augmented.csv --min-domains 1 --out gmail/email_classifier_model.json

###### to add a new category 
To add a new category, say HEALTH:

Create a CSV such as gmail/public_email_train_health.csv, with the header from,subject,body,category. Use at least 20 varied rows (50 is better), and quote any subject or body containing commas.
Add the name to --allow in your shell script. Keep the earlier names and append HEALTH.
Run the shell script, then rebuild the model with the same export command.
Add HEALTH to your app's valid_categories, and to active_categories if it should act on mail.

