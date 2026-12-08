"""Bounded local artifact scan. Does not verify permissions or certify absence of secrets."""
from pathlib import Path
import json
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
EXCLUDED={'.git','.venv','__pycache__','.pytest_cache','.ruff_cache','node_modules'}
PATTERNS={
    'google_api_key':r'AIza[0-9A-Za-z_-]{30,}',
    'provider_key':r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{25,}',
    'github_token':r'\b(?:ghp_|github_pat_)[A-Za-z0-9_]{25,}',
    'aws_access_key':r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b',
    'private_key':r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
}
hits=[];files=0
for path in ROOT.rglob('*'):
    rel=path.relative_to(ROOT)
    if not path.is_file() or any(part in EXCLUDED for part in rel.parts):continue
    files+=1
    if (path.name.startswith('.env') and path.name!='.env.example') or path.suffix.lower() in {'.pem','.key','.sqlite','.sqlite3','.dump','.tfstate'} or any(part in {'private','uploads','.runtime'} for part in rel.parts):
        hits.append({'file':rel.as_posix(),'kind':'excluded_material'})
    if path.suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:continue
    content=path.read_text(encoding='utf-8',errors='replace')
    for kind,pattern in PATTERNS.items():
        for match in re.finditer(pattern,content):
            hits.append({'file':rel.as_posix(),'line':content.count('\n',0,match.start())+1,'kind':kind})
    if re.search(r'(?:C:[/\\]Users[/\\]|/Users/|/home/)[A-Za-z가-힣0-9_-]+',content):
        hits.append({'file':rel.as_posix(),'kind':'absolute_user_path'})
report={'checked_files':files,'findings':hits,'scope':'Known token/private-key patterns, unexpected runtime data and absolute user paths. Synthetic credentials in Compose/tests are intentional. No credential validity checks, no legal clearance.'}
print(json.dumps(report,ensure_ascii=False,indent=2))
sys.exit(bool(hits))
