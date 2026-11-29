import re, json, sys, unicodedata
raw = open(sys.argv[1], encoding='utf-8').read()
pages = raw.split('\f')
lines = []  # (page, text)
for pi, pg in enumerate(pages, 1):
    for ln in pg.split('\n'):
        s = re.sub(r'\(\d{2,3}\.\d{1,2}\.\d{1,2}更新\)', '', ln).rstrip()
        if re.fullmatch(r'\s*\d{1,3}\s*', s): continue
        lines.append((pi, s))
sec_re = re.compile(r'^\s*第\s*(\d+)\s*節\s*(.*)$')
item_re = re.compile(r'^\s*(\d+)\.(\d+)\.((?:\d+\.)*(?:\d+(?=\s))?)\s*(.*)$')
app_re = re.compile(r'^\s*(附表[一二三四五六七八九十]+(?:之[一二三四五六七八九十]+)?(?:-[A-ZＡ-Ｚ])?)[：:\s]?(.*)$')
entries = []; cur = None; sec = ('0', '藥品給付規定通則'); in_app = False
def start(code, title, page, secv):
    global cur
    cur = {'c': code, 't': title.strip(), 's': secv[0], 'p': page, 'L': []}
    entries.append(cur)
start('通則', '藥品給付規定通則', 1, sec)
for page, s in lines:
    if not in_app and s.strip().startswith('附表一') and '品名表' in s:
        in_app = True; sec = ('A', '附表')
    if not in_app:
        m = sec_re.match(s)
        if m:
            sec = (m.group(1), m.group(2).strip()); start('第%s節' % m.group(1), sec[1], page, sec)
            continue
        m = item_re.match(s)
        if m and m.group(1) == sec[0] and m.group(4).strip():
            code = '%s.%s.%s' % (m.group(1), m.group(2), m.group(3)); code = code.rstrip('.')
            start(code, m.group(4), page, sec); cur['L'].append(s); continue
    else:
        m = app_re.match(s)
        if m and not m.group(2).startswith(')') :
            start(m.group(1), m.group(2) or m.group(1), page, sec); cur['L'].append(s); continue
    cur['L'].append(s)
secs = {}
for ln in raw.split('\f'): pass
out = []
for e in entries:
    L = e.pop('L')
    while L and not L[0].strip(): L.pop(0)
    while L and not L[-1].strip(): L.pop()
    ind = min([len(x) - len(x.lstrip()) for x in L if x.strip()] or [0])
    txt = '\n'.join(x[ind:] for x in L)
    txt = re.sub(r'\n{3,}', '\n\n', txt)
    e['x'] = txt
    if e['c'].startswith('附表') and len(e['t']) > 60: e['t'] = e['t'][:60]
    e['t'] = re.sub(r'\s{2,}', ' ', e['t'])
    out.append(e)
# section names
names = {'0': '藥品給付規定通則', 'A': '附表'}
for page, s in lines:
    m = sec_re.match(s)
    if m and m.group(1) not in names: names[m.group(1)] = m.group(2).strip()
with open(sys.argv[2], 'w', encoding='utf-8') as f:
    f.write('[\n' + ',\n'.join(json.dumps(e, ensure_ascii=False) for e in out) + '\n]\n')
json.dump(names, open(sys.argv[3], 'w', encoding='utf-8'), ensure_ascii=False)
print(len(out), names)
from collections import Counter; print(Counter(e['s'] for e in out))
