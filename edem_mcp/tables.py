"""只接收本地有限大小的 CSV 或 XLSX 数据。拒绝公式、外链和宏。"""
import csv,re,zipfile,io
from pathlib import Path
from xml.etree import ElementTree as ET
from .core import safe,require,sha
def excel(z):
    require(len(z.infolist())<=512 and sum(i.file_size for i in z.infolist())<=24*2**20,'工作簿解压预算超限')
    require(not any(n.endswith('.bin') or 'externalLinks/' in n for n in z.namelist()),'拒绝宏或外链')
    def xml(n):
        raw=z.read(n)
        require(b'<!' not in raw and b'\0' not in raw,'只接受不含声明实体的 UTF8 XML')
        return ET.fromstring(raw)
    paths=[n for n in z.namelist() if re.fullmatch('xl/worksheets/sheet[0-9]+.xml',n)]
    require(len(paths)==1,'请提供只有一张数据表的工作簿')
    def string(c):return ''.join(i.text or '' for i in c.findall('.//{*}t'))
    ss=[string(c) for c in xml('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in z.namelist() else []
    for i,r in enumerate(xml(paths[0]).findall('.//{*}row'),1):
        require(int(r.get('r',i))==i,'Excel 存在空行')
        row=[]
        for c in r.findall('{*}c'):
            require(c.find('{*}f') is None,'不执行 Excel 公式')
            col=0
            for a in re.match('[A-Z]+',c.attrib['r'])[0]:col=col*26+ord(a)-64
            require(len(row)<col<=128,'无效列号')
            row+=['']*(col-len(row)-1)
            t=c.get('t','n');v=c.findtext('{*}v','')
            require(t in ('s','n','inlineStr','str'),'非文本或数值单元格')
            if t=='s':require(v.isdigit() and int(v)<len(ss),'共享字符串索引无效')
            row.append(string(c) if t=='inlineStr' else ss[int(v)] if t=='s' else v)
        yield row
def read_table(path):
    p=safe(Path(path))
    require(p.suffix.lower() in ('.csv','.xlsx') and 0<p.stat().st_size<=8*2**20,'本地 CSV/XLSX 最大 8 MiB')
    fp=sha(p)
    def collect(rows):
        header=[x.strip() for x in next(rows,[])]
        require(header and all(header) and len(header)==len(set(header))<=128,'表头缺失或重名')
        data=[]
        for n,row in enumerate(rows,2):
            require(n<=50001 and len(row)==len(header) and all(x.strip() for x in row),'表中缺点、列数异常或行数超限，行 '+str(n))
            data.append(dict(zip(header,row)))
        require(data,'空表')
        return data
    if p.suffix.lower()=='.xlsx':
        with zipfile.ZipFile(p) as z:data=collect(excel(z))
    else:
        with p.open(encoding='utf-8-sig',newline='') as file:data=collect(csv.reader(file,strict=True))
    require(sha(p)==fp,'表格读取期间发生变化')
    return data,fp
