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
cp training/public_emails.csv training/public_emails_augmented.csv

# add each AI-drafted file
for f in training/public_email_train*.csv; do
  python3 -m gmail.add_training_data --base training/public_emails_augmented.csv --import "$f" --allow ACCOUNT_SECURITY 

# rebuild the model once, after all imports

##python3 -m gmail.public_model --csv training/public_emails_augmented.csv --min-domains 1 --out gmail/email_classifier_model.json
python3 -m gmail.embed_model train --csv training/public_emails_augmented.csv


## testing
python3 -m gmail.embed_model test --csv training/holdout/holdout.csv



