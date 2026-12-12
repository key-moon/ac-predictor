import os
from typing import Union

def write(path: str, content: Union[str, bytes]):
  os.makedirs(os.path.dirname(path), exist_ok=True)
  if isinstance(content, bytes):
    with open(path, "wb") as stream:
      stream.write(content)
  if isinstance(content, str):
    with open(path, "w") as stream:
      stream.write(content)
