@echo off
"%~dp0.venv\Scripts\python.exe" -I -X utf8 -c "from edem_mcp.core import doctor;import json;print(json.dumps(doctor(),ensure_ascii=False,indent=2))"

