"""Restore wheel containers from uv's unpacked cache without changing it."""
import hashlib,base64,csv,zipfile,sys,re,os
from pathlib import Path
root=Path(os.environ['LOCALAPPDATA'])/'uv/cache'
dest=Path('.wheels')
dest.mkdir(exist_ok=True)
names=[v.split('==')[0] for v in Path('requirements.lock').read_text('utf8').splitlines() if '==' in v]+['setuptools','wheel','packaging']
for name in names:
 for f in (root/'wheels-v6/pypi'/name).glob('*'):
  if f.stat().st_size!=27 or 'cp314' in f.name: continue
  folder=root/f.read_text()
  info=next(folder.glob('*.dist-info'))
  target=dest/(info.name.split('-')[0]+'-'+f.name+'.whl')
  if target.exists() and zipfile.is_zipfile(target):continue
  with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
   for rel,digest,size in csv.reader((info/'RECORD').read_text('utf-8').splitlines()):
    assert '..' not in Path(rel).parts and not Path(rel).is_absolute()
    data=(folder/rel).read_bytes()
    if digest:
     algo,h=digest.split('=')
     assert base64.urlsafe_b64encode(hashlib.new(algo,data).digest()).decode().rstrip('=')==h
    z.writestr(rel,data)

