from __future__ import annotations
import keyring
kr = keyring.get_keyring()
print(type(kr))
# For keyrings.alt file backends, the file is INI-style: service sections, username keys
print(kr.file_path)