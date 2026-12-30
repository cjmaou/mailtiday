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

### acl
sudo chmod 600 /etc/mailtiday-pro/keys/private_key.pem
sudo chmod +a "maoc allow read" /etc/mailtiday-pro/keys/private_key.pem

First generate the signed Pro bundle using the release signing key:

.venv/bin/python scripts/build_resource_bundle.py --edition pro --version 2026.12.29.1 --source-dir config --key-dir /etc/mailtiday-pro/keys --output build/issuer/resources.bundle

Then build with that bundle and the OAuth client:

If linking fails with `tapi error: unknown architecture` in `MacOSX27.0.sdk`, reducing `--jobs` will not fix it; the linker cannot parse that SDK's stub files. This machine has an older SDK available, so select it for the build. Clean the incomplete output first, then rebuild:

```sh
.venv/bin/python scripts/build_release.py --output-dir build/nuitka-release --clean
SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk .venv/bin/python scripts/build_release.py \
  --output-dir build/nuitka-release --artifact-dir dist \
  --resource-bundle build/issuer/resources.bundle \
  --oauth-client google-oauth-client.json --jobs 1 --no-lto
```

`--jobs 1 --no-lto` can reduce memory use, but `SDKROOT` is the part that addresses the malformed SDK stubs. Use a compatible full Xcode installation or a newer linker instead if the build must use the macOS 27 SDK.

The key directory must contain the release `private_key.pem` that matches the app’s verification key. The bundle check is in [scripts/build_release.py](scripts/build_release.py#L207-L208).

## train ML public model

Training is deliberately split into two explicit steps. Both scripts default to
dry-run; use `--execute` to make changes or train:

```sh
# 1. Rebuild the augmented CSV from the baseline and supplemental samples.
./training/prepare_training_data.sh --execute

# 2. Train the model from that prepared CSV and run both holdout suites.
./training/train_model.sh --execute
```

`training/public_emails.csv` is the durable baseline. The reviewed
`ACCOUNT_SECURITY` samples have been added there. For a future category, first
review and label its source CSV, then add it to the baseline using the extension
utility (repeat `--source` for additional files):

```sh
python3 training/add_category_to_baseline.py \
  --category NEW_CATEGORY \
  --source training/public_email_train_new_category.csv

# After reviewing the dry-run summary, persist the category and back up the baseline.
python3 training/add_category_to_baseline.py \
  --category NEW_CATEGORY \
  --source training/public_email_train_new_category.csv \
  --execute
```

Then run the prepare and train steps above. The extension utility validates
labels and duplicate conflicts and creates a timestamped baseline backup before
writing.



