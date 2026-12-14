~/myrepo/mailtiday$ python3 scripts/build_resource_bundle.py 
usage: build_resource_bundle.py [-h] --version VERSION [--source-dir SOURCE_DIR] --output OUTPUT --license-file LICENSE_FILE
                                [--key-dir KEY_DIR]
build_resource_bundle.py: error: the following arguments are required: --version, --output, --license-file
(.venv) john@AspireTC780:~/myrepo/mailtiday$ python3 scripts/build_resource_bundle.py --version 1 --output ~/projects --license-file ~/Downloads/license.lic
❌ /home/john/.mailtiday/private_key.pem not found. Run `init` first.
