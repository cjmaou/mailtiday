#.venv/bin/python scripts/build_resource_bundle.py --edition pro --version 2026.12.20.1 --source-dir config  --key-dir  /etc/mailtiday-pro/keys/  --output build/issuer/resources.bundle 
.venv/bin/python scripts/build_release.py   --output-dir build/nuitka-release --clean
.venv/bin/python scripts/build_release.py --output-dir build/nuitka-release --resource-bundle build/issuer/resources.bundle --oauth-client google-oauth-client.json
