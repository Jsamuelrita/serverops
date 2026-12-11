import os

os.environ["SERVEROPS_LOG"] = "off"
os.environ.pop("SERVEROPS_ENABLE_DOCS", None)