# -*- coding: utf-8 -*-
"""Namsung Operations Board - 터미널 공개 화면을 10분마다 모아 보여주는 프로그램 (파이썬 기본 기능만 사용)"""
import datetime as dt, glob, html, http.cookiejar, json, os, re, ssl, sys, threading, time, traceback, webbrowser, zipfile
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
KST = dt.timezone(dt.timedelta(hours=9))
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36'
REG = {'신선대': '부산', '감만': '부산', '허치슨': '부산', 'HJNC': '부산신항', 'UNCT': '울산', '정일': '울산', '한진신항': '인천',
       '선광신항': '인천', 'E1CT': '인천', 'PCTC': '평택', 'GCT': '군산', 'GWCT': '광양', '허치슨 광양': '광양'}
TCODE = {'K03': '신선대·감만', 'BIT': '감만', 'HBT': '허치슨', 'KUN': 'UNCT', 'KUJ': '정일', 'IHN': '한진신항', 'KSN': '선광신항',
         'KE1': 'E1CT', 'ICT': '인천 ICT', 'PCT': 'PCTC', 'PNC': '평택 PNC', 'K80': '군산 GCT', 'K31': 'GWCT', 'KIT': '허치슨 광양',
         'K86': 'HJNC', 'DGT': 'DGT', 'KDS': '대산'}


def now():
    return dt.datetime.now(KST).replace(tzinfo=None, second=0, microsecond=0)


def load_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def log(msg):
    line = f"{now():%Y-%m-%d %H:%M} {msg}"
    print(line, flush=True)
    path = os.path.join(DATA, 'log.txt')
    if os.path.exists(path) and os.path.getsize(path) > 2_000_000:
        os.replace(path, path + '.old')
    with open(path, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


# ------------------------------------------------------------------ 공통 도구
class Web:
    """쿠키를 유지하는 간단한 조회 도구. 인증서 검증은 끄지 않는다."""

    def __init__(self):
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(os.path.join(HERE, 'e1ct_ca.pem'))      # E1CT 서버가 빠뜨리는 중간 인증서
        self.op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                              urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def raw(self, url, form=None, js=None, headers=None):
        h = {'User-Agent': UA, 'Accept-Language': 'ko-KR,ko;q=0.9'}
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
        if js is not None:
            body = json.dumps(js).encode()
            h['Content-Type'] = 'application/json'
        h.update(headers or {})
        with self.op.open(urllib.request.Request(url, data=body, headers=h), timeout=30) as r:
            return r.read()

    def text(self, url, **k):
        b = self.raw(url, **k)
        try:
            return b.decode('utf-8')
        except UnicodeDecodeError:
            return b.decode('cp949', 'replace')

    def json(self, url, **k):
        k['headers'] = dict({'X-Requested-With': 'XMLHttpRequest'}, **(k.get('headers') or {}))
        return json.loads(self.text(url, **k))


def clean(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


def table(page):
    """가장 안쪽 표의 줄들을 [칸, 칸, ...] 목록으로."""
    page = re.sub(r'<!--.*?-->|<script.*?</script>', '', page, flags=re.S | re.I)
    out = []
    for tr in re.findall(r'<tr\b[^>]*>((?:(?!<tr\b).)*?)</tr>', page, re.S | re.I):
        out.append([clean(c) for c in re.split(r'<t[dh]\b[^>]*>', tr, flags=re.I)[1:]])
    return out


def when(s):
    m = re.search(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\s+(\d{1,2}):(\d{2})', s or '')
    if not m:
        return None
    y, mo, d, h, mi = map(int, m.groups())
    try:
        return dt.datetime(y, mo, d, 0, mi) + dt.timedelta(hours=h)
    except ValueError:
        return None


def num(s):
    m = re.search(r'\d[\d,]*', str(s if s is not None else ''))
    return int(m.group(0).replace(',', '')) if m else 0


def row(term, berth, voy, ship, line, lane, eta, etd, **extra):
    return dict(term=term, berth=berth.strip(), voy=voy.strip(), ship=re.sub(r'\s+', ' ', ship).strip().upper(),
                line=line.strip(), tl=lane.strip(), eta=eta, etd=etd, **extra)


def inf(io='', side='', bitt='', op='', cl='', d=None, l=None, s=None):
    """커서를 올렸을 때 보여줄 간략 정보. 터미널이 주지 않는 항목은 넣지 않는다."""
    io = '/'.join(x.strip() if (x or '').strip() not in ('', '-', 'None') else '-' for x in str(io or '').split('/'))
    zero = not re.search(r'[1-9]', str(bitt or ''))
    x = dict(io='' if set(io) <= set('-/') else io, side=(side or '').strip()[:1], bitt='' if zero else str(bitt).strip(),
             op=fmt(when(op)), cl=fmt(when(cl)))
    if d is not None:
        x.update(d=num(d), l=num(l), s=None if s is None else num(s))
    return {k: v for k, v in x.items() if v not in ('', None)}


def side_of(berth):
    m = re.search(r'\(([SP])\)', berth or '')
    return m.group(1) if m else ''


def cranes_from_note(note):
    """'1G(3):21시->2G(3,5):01시', '2>3G', '3' 같은 표기에서 대수를 읽는다."""
    note = (note or '').strip()
    if re.fullmatch(r'\d(\s*>\s*\d)*\s*G?', note):
        n = re.findall(r'\d', note)
    else:
        n = re.findall(r'(\d)G\s*\(', note)
    return ' → '.join(f'{x}대' for x in n) if n else None


# ------------------------------------------------------------------ 터미널별 선석 일정
def s_bptc(w, a, b):
    out = {}
    for span in ('3days', 'month'):
        page = w.text('https://info.bptc.co.kr/Berth_status_text_servlet_sw_kr',
                      form={'v_time': span, 'ROCD': 'ALL', 'ORDER': 'item1', 'v_gu': 'A', 'v_oper_cd': ''})
        for c in table(page):
            if len(c) >= 16 and c[0] in ('신선대', '감만'):
                out[c[0], c[2]] = row(c[0], c[1], c[2], c[3], c[5], c[15], when(c[7]) or when(c[6]), when(c[9]),
                                      x=inf('', c[4], '', '', c[10], c[11], c[12], c[13]))
    return list(out.values())


def hutchison(w, base, term, terminal, a):
    out, page, pages = {}, 1, 1
    while page <= min(pages, 12):
        t = w.raw(f'{base}/T01/sunsuk.jsp', form={
            'year': a.year, 'month': f'{a.month:02d}', 'day': f'{a.day:02d}', 'vessel': '', 'langType': 'K', 'mainType': 'T01',
            'subType': '01', 'optType': 'T', 'terminal': terminal, 'startPage': 1, 'currentPage': page}).decode('cp949', 'replace')
        if page == 1:
            m = re.search(r'(?:건수|Total)\s*:\s*(?:<[^>]+>\s*|&nbsp;|\s)*(\d+)', t)
            pages = -(-int(m.group(1)) // 20) if m else 1
        for c in table(t):
            if term == '허치슨' and len(c) == 14 and when(c[4]):
                out[c[0]] = row(term, c[2], c[0], c[11], c[12], c[13], when(c[4]), when(c[6]), qc=cranes_from_note(c[10]),
                                x=inf(c[1], c[8], c[3], '', c[7], *(c[9] + '/').split('/')[:2]))
            elif term != '허치슨' and 13 <= len(c) <= 15 and when(c[4]):
                out[c[0]] = row(term, c[2], c[0], c[10], c[11], c[12], when(c[4]), when(c[5]), qc=cranes_from_note(c[9]),
                                x=inf(c[1], c[7], c[3], '', c[6], *(c[8] + '/').split('/')[:2]))
        page += 1
    return list(out.values())


def s_hbct(w, a, b):
    return hutchison(w, 'https://custom.hktl.com/jsp', '허치슨', 'HBCTLIB', a)


def s_kit(w, a, b):
    return hutchison(w, 'https://info.kitl.com/jsp', '허치슨 광양', 'KITLIB', a)


def s_hjnc(w, a, b):
    j = w.json('https://www.hjnc.co.kr/esvc/vessel/berthScheduleT/data?' + urllib.parse.urlencode({
        'startDate': f'{a:%Y-%m-%d}', 'endDate': f'{b:%Y-%m-%d}', 'sort': 'ETB', 'dateType': 'direct', 'route': '', 'oper': '',
        'amount': 1000, 'page': 1}))
    return [row('HJNC', v['BERTH_NO'] or '', v['VOY_NO'], v['VSL_NM'] or '', v['PTNR_CODE'] or '', v['OUT_LANE'] or '',
                when(v['ATA'] or v['ETB']), when(v['ATD']),
                x=inf('', v.get('ALONGSIDE'), '', '', v.get('YARD_CLOSE'), v.get('DIS_QTY'), v.get('LOAD_QTY'), v.get('SHIFT_QTY'))) for v in json.loads(j['stringContent'])]


def s_unct(w, a, b):
    j = w.json('http://www.unct.co.kr/json/comm/commonSelect.do?sqlId=es010_100Qry.selectBerthScheduleList'
               f'&from={a:%Y%m%d}&to={b:%Y%m%d}')
    out = []
    for v in j['queryResult']:
        note = v.get('vsbVoyRemarks') or ''
        out.append(row('UNCT', re.sub(r'\(.*', '', v.get('position') or ''), v['vsbVoy'], v.get('cdvVslName') or '',
                       v.get('cdvVslOperator') or '', v.get('vsbVoyOutservice') or '', when(v.get('etb')), when(v.get('etd')),
                       skip='SKIP' in note.upper(), qc=cranes_from_note(note),
                       x=inf(f"{v.get('vsbVoyEvoyagein') or ''}/{v.get('vsbVoyEvoyageout') or ''}", v.get('vsbVoyBerthside'), '', '',
                             v.get('cct'), v.get('vsbVoyDisvan'), v.get('vsbVoyLoadvan'), v.get('vsbVoyShiftvan'))))
    return out


def s_juct(w, a, b):
    page = w.raw('https://www.juct.co.kr/web/NEW/schedule/index.asp').decode('cp949', 'replace')
    rows = [c for c in table(page) if len(c) == 7 and when(c[1])]
    return [row('정일', '-', c[0], c[5], 'NSL' if c[0].startswith('NS') else '-', c[6], when(c[1]), when(c[2]),
                x=inf(d=c[3], l=c[4])) for c in rows]


def hjit_login(w):
    page = w.text('https://esvc2.hjit.co.kr/HJIT/esvc/vessel/vesselStatus')
    tag = re.search(r'<meta[^>]*name="_csrf"[^>]*>', page)
    return {'X-CSRF-TOKEN': re.search(r'content="([^"]+)"', tag.group(0)).group(1)}


def s_hjit(w, a, b):
    h = hjit_login(w)
    j = w.json('https://esvc2.hjit.co.kr/HJIT/berth/vesselSchedule', headers=h, js={
        'fromDate': f'{a:%Y%m%d}', 'toDate': f'{b:%Y%m%d}', 'statusCodes': ['A', 'B', 'W', 'D', 'P']})
    return [row('한진신항', v.get('berthNo') or '', v['vesselCode'] + v['voyageSeq'], v.get('vesselName') or '', v.get('carrier') or '',
                v.get('serviceLane') or '', when(v.get('atb') or v.get('etb')), when(v.get('atd') or v.get('etd')),
                year=v.get('voyageYear'), qc=cranes_from_note(v.get('remark')),
                x=inf(f"{v.get('inVoyage') or ''}/{v.get('outVoyage') or ''}", v.get('alongSide'), v.get('bridgeBittNo'), '',
                      v.get('cctDate'), v.get('dischargeQty'), v.get('loadQty'), v.get('shiftQty'))) for v in j.get('vesselSchedules') or []]


SNCT = 'https://snct.sun-kwang.co.kr/infoservice/webpage/vessel/'


def s_snct(w, a, b):
    out = {}
    for page in range(1, 16):
        t = w.raw(SNCT + 'vslScheduleText.jsp', form={'isSearch': 'Y', 'page': page, 'ROUTE': '', 'strdStDate': f'{a:%Y-%m-%d}',
                                                    'strdEdDate': f'{b:%Y-%m-%d}'}).decode('cp949', 'replace')
        new = 0
        for c in table(t):
            m = re.match(r'([A-Z0-9]{4}-\d{3})', c[2]) if len(c) >= 11 else None
            if not m or m.group(1) in out:
                continue
            new += 1
            ship = re.sub(r'\s*\d+\s*\(-?\d+\)\s*$', '', c[5])
            out[m.group(1)] = row('선광신항', re.sub(r'\(.*', '', c[1]), m.group(1), ship, c[10], c[4], when(c[6]), when(c[9]),
                                  x=inf(c[2][8:], side_of(c[1]), (re.search(r'(\d+)\s*\(', c[5]) or [0, ''])[1], c[7], c[8],
                                        *(c[11:14] if len(c) >= 14 else ())))
        if not new:
            break
    return list(out.values())


def s_e1ct(w, a, b):
    out = []
    for c in table(w.text('https://www.e1ct.co.kr/info/terminal/berthText')):
        m = re.match(r'([A-Z0-9]{4})\s*-\s*(\d+)\s*(.*)', c[2]) if len(c) >= 12 and c[0].isdigit() else None
        if m:                                                     # 선박명 뒤에 붙는 Bitt '05(+8m)' 를 떼어낸다
            ship = re.match(r'(.*?)\s*(\d+)\s*\([^)]*\)$', c[4])
            closing = '' if c[6].startswith('(') else c[6]         # 괄호가 있으면 반입마감이 아니라 작업완료 시각
            out.append(row('E1CT', re.sub(r'\(.*', '', c[1]), f'{m[1]}-{m[2]}', ship[1] if ship else c[4], c[8], '', when(c[5]),
                           when(c[7]), x=inf(m[3], side_of(c[1]), ship[2] if ship else '', '', closing, c[9], c[10], c[11])))
    return out


def s_pctc(w, a, b):
    out, page = [], 1
    while page <= 20:
        j = w.json('https://www.pctc21.com/esvc/vessel/berthScheduleT/data?'
                   f'startDate={a:%Y-%m-%d}&endDate={b:%Y-%m-%d}&sort=ETB&page={page}')
        for v in j.get('content') or []:
            out.append(row('PCTC', v['BERTH_NO'] or '', v['OPR_VOY'] or v['VOY_NO'], v['VSL_NM'] or '', v['PTNR_CODE'] or '',
                           v['IN_LANE'] or '', when(v['ATA']), when(v['ATD']), code=v['VOY_NO'],
                           x=inf('', v.get('ALONGSIDE'), '', '', v.get('YARD_CLOSE'), v.get('DIS_QTY'), v.get('LOAD_QTY'), v.get('SHIFT_QTY'))))
        if page >= (j.get('totalPages') or 1):
            break
        page += 1
    return out


def term_form(a, b):
    return {'v_time': 'term', 'range': 'ETB', 'fromY': a.year, 'fromM': f'{a.month:02d}', 'fromD': f'{a.day:02d}',
            'toY': b.year, 'toM': f'{b.month:02d}', 'toD': f'{b.day:02d}'}


def s_gct(w, a, b):
    t = w.text('http://www.igct.co.kr/e-service/', form=dict(term_form(a, b), m='B', s='2', screenPath='', callType=''))
    return [row('GCT', c[0], c[1], c[2], c[4], c[14], when(c[5]), when(c[6]),
                x=inf('', c[3], '', '', c[9], c[10], c[11], c[12])) for c in table(t) if len(c) >= 15 and when(c[5])]


def s_gwct(w, a, b):
    page = w.text('http://www.gwct.co.kr/sub/sub_B2')
    tag = re.search(r'<(?:input|meta)[^>]*name="_csrf"[^>]*>', page).group(0)
    csrf = re.search(r'(?:value|content)="([^"]+)"', tag).group(1)
    t = w.text('http://www.gwct.co.kr/sub/sub_B2/search', form=dict(term_form(a, b), _csrf=csrf, page=1, pageSize=300),
               headers={'X-CSRF-TOKEN': csrf, 'X-Requested-With': 'XMLHttpRequest'})
    return [row('GWCT', c[1], c[2], c[3], c[6], c[-1], when(c[7]), when(c[8]),
                x=inf(c[4], c[5], '', '', c[11], c[12], c[13], c[14])) for c in table(t) if len(c) >= 16 and c[0].isdigit()]


SCHEDULE = {'신선대·감만': s_bptc, '허치슨': s_hbct, 'HJNC': s_hjnc, 'UNCT': s_unct, '정일': s_juct, '한진신항': s_hjit,
            '선광신항': s_snct, 'E1CT': s_e1ct, 'PCTC': s_pctc, 'GCT': s_gct, 'GWCT': s_gwct, '허치슨 광양': s_kit}
TERMS = {'신선대·감만': ('신선대', '감만')}


# ------------------------------------------------------------------ 본선 작업현황 (크레인 포함)
def work(d, l, gc=None, n=None, pct=None):
    return dict(d=d, l=l, gc=gc or [], n=n, pct=pct)


def from_cranes(gc4, n=None):
    """[번호, 양하완료, 양하합계, 적하완료, 적하합계] 목록 -> 작업현황"""
    gc4 = [g for g in gc4 if g[2] + g[4] > 0]
    if not gc4:
        return None
    return work([sum(g[1] for g in gc4), sum(g[2] for g in gc4)], [sum(g[3] for g in gc4), sum(g[4] for g in gc4)],
                [dict(no=g[0], done=g[1] + g[3], total=g[2] + g[4]) for g in gc4], n)


def w_bptc(w, ships):
    page, out = w.text('https://info.bptc.co.kr/content/index.jsp'), {}
    for code, year, seq in sorted(set(re.findall(r'v_ship=((?:SIN|GAM)[A-Z0-9]{4})-(\d{4})-(\d+)', page))):
        voy = f'{code[3:]}-{int(seq)}'
        for s in ships:
            if s['voy'] == voy:
                t = w.text(f'https://info.bptc.co.kr/content/sw/jsp/work_status_popup_cc_sw_kr.jsp?v_ship={code}-{year}-{seq}')
                g = [[c[0], num(c[6]), num(c[3]), num(c[15]), num(c[12])] for c in table(t) if len(c) == 19 and c[0].isdigit()]
                out[s['term'], voy] = from_cranes(g)
    return out


def w_hutchison(w, ships, base, terminal):
    out = {}
    for s in ships:
        q = {'langType': 'K', 'mainType': 'T03', 'subType': '00', 'optType': 'T', 'terminal': terminal, 'bvvd': s['voy'],
             'bnum': 4 if '감만' in s['berth'] else (re.sub(r'\D', '', s['berth']) or 1), 'byear': s['eta'].year}
        t = w.raw(f'{base}/T03/bonsundetail.jsp?' + urllib.parse.urlencode(q)).decode('cp949', 'replace')
        g = [[re.sub(r'^\D+', '', c[0]), num(c[2]), num(c[1]), num(c[5]), num(c[4])] for c in table(t)
             if len(c) >= 7 and re.fullmatch(r'[GQ]C\d+', c[0])]
        out[s['term'], s['voy']] = from_cranes(g, s.get('qc') if '→' in (s.get('qc') or '') else None)
    return out


def w_hbct(w, ships):
    return w_hutchison(w, ships, 'https://custom.hktl.com/jsp', 'HBCTLIB')


def w_kit(w, ships):
    return w_hutchison(w, ships, 'https://info.kitl.com/jsp', 'KITLIB')


def w_hjit(w, ships):
    out, h = {}, hjit_login(w) if ships else None
    for s in ships:
        j = w.json('https://esvc2.hjit.co.kr/HJIT/document/vesselContainer', headers=h, js={
            'vessel': s['voy'][:4], 'voyage': f"{s['voy'][4:]}/{s['year']}", 'inOutCodes': ['D', 'L']})
        g = {}
        for c in j.get('containers') or []:
            no = (c.get('craneNo') or '').strip()
            if no:
                x = g.setdefault(no, [re.sub(r'^\D+', '', no) or no, 0, 0, 0, 0])
                i = 1 if c.get('disLoad') == 'D' else 3
                x[i + 1] += 1
                x[i] += c.get('psituation') == 'C'
        out[s['term'], s['voy']] = from_cranes([g[k] for k in sorted(g)])
    return out


def snct_plan(w):
    """그래픽 화면의 모선별 크레인 투입 시간: {모선항차: [크레인...]}"""
    t = w.raw(SNCT + 'vslScheduleChart.jsp').decode('cp949', 'replace')
    out = {}
    for block in re.split(r'id="vsl_info_', t)[1:]:
        x = clean('<i ' + block)
        m = re.search(r'Terminal Code\s*([A-Z0-9]{4}-\d{3})', x)
        if m:
            stamp = r'(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d'
            out[m.group(1)] = [dict(no=n[2:], **{'from': a, 'to': b}) for n, a, b in re.findall(rf'(QC\d+)\s+{stamp}\s+{stamp}', x)]
    return out


def w_snct(w, ships):
    t, plan, out = w.raw(SNCT + 'vslWorkStatus.jsp').decode('cp949', 'replace'), snct_plan(w), {}
    for card in re.split(r'<div class="vessel-card', t)[1:]:
        x = clean('<i ' + card)
        m = re.search(r'([A-Z0-9]{4}-\d{3})-\d{4}', x)
        q = re.search(r'양하\s*(\d+)\s*/\s*(\d+)\s*적하\s*(\d+)\s*/\s*(\d+)', x)
        for s in ships:
            if m and q and s['voy'] == m.group(1):
                dd, dt_, ld, lt = map(int, q.groups())
                out[s['term'], s['voy']] = work([dd, dt_], [ld, lt], plan.get(s['voy']))
    return out


def w_e1ct(w, ships):
    out, cur = {}, None
    data = {}
    for c in table(w.text('https://www.e1ct.co.kr/info/terminal/vesselWork')):
        if len(c) >= 2 and c[0] == '모선항차':
            m = re.match(r'([A-Z0-9]{4})\s*-\s*(\d+)', c[1])
            cur = data.setdefault(f'{m.group(1)}-{m.group(2)}', dict(gc=[])) if m else None
        elif cur is not None and len(c) >= 3 and c[0] in ('작업량', '완료량'):
            cur[c[0]] = (num(c[1]), num(c[2]))
        elif len(c) >= 6 and c[1].isdigit():
            m = re.match(r'([A-Z0-9]{4})\s*-\s*(\d+)\s*-\s*\d{4}', c[0])
            if m:
                data.setdefault(f'{m.group(1)}-{m.group(2)}', dict(gc=[]))['gc'].append(dict(no=c[1], left=num(c[5])))
    for s in ships:
        v = data.get(s['voy'])
        if v and '작업량' in v and '완료량' in v:
            out[s['term'], s['voy']] = work([v['완료량'][0], v['작업량'][0]], [v['완료량'][1], v['작업량'][1]], v['gc'])
    return out


def w_pctc(w, ships):
    out = {}
    for v in w.json('https://www.pctc21.com/esvc/vessel/vesselStatus/data') or []:
        for s in ships:
            if s['ship'] == (v.get('VSL_NM') or '').strip().upper():
                g = [dict(no=x['EQU_NO'], done=num(x['T_DISQTY']) + num(x['T_LOADQTY']) - num(x['R_DISQTY']) - num(x['R_LOADQTY']),
                          total=num(x['T_DISQTY']) + num(x['T_LOADQTY'])) for x in v.get('jobList') or []]
                out[s['term'], s['voy']] = work([num(v['C_DISQTY']), num(v['TT_DISQTY'])], [num(v['C_LOADQTY']), num(v['TT_LOADQTY'])],
                                                [x for x in g if x['total'] > 0])
    return out


def w_gwct(w, ships):
    t, out = w.text('http://www.gwct.co.kr/sub/sub_B1'), {}
    heads = re.findall(r'vslcd="([^"]*)"\s+callyear="[^"]*"\s+callseq="([^"]*)"', t, re.I)
    rows = [c for c in table(t) if len(c) == 1 + 6 * len(heads) and re.fullmatch(r'\d+', c[0])]
    for i, (code, seq) in enumerate(heads):
        g = []
        for c in rows:
            x = c[1 + 6 * i:7 + 6 * i]                    # 양하 잔량·완료·합계, 적하 잔량·완료·합계
            g.append([c[0], num(x[1]), num(x[2]), num(x[4]), num(x[5])])
        out['GWCT', f'{code}-{seq}'] = from_cranes(g)
    return out


def w_gct(w, ships):
    out = {}
    for c in table(w.text('http://www.igct.co.kr/e-service/', form={'m': 'B', 's': '1'})):
        for s in ships:
            if len(c) == 8 and c[1].upper() == s['ship'] and re.search(r'\d', c[7]):
                out[s['term'], s['voy']] = work(None, None, pct=min(100, round(float(re.search(r'[\d.]+', c[7]).group(0)))))
    return out


WORK = {'신선대·감만': w_bptc, '허치슨': w_hbct, '허치슨 광양': w_kit, '한진신항': w_hjit, '선광신항': w_snct, 'E1CT': w_e1ct,
        'PCTC': w_pctc, 'GWCT': w_gwct, 'GCT': w_gct}


# ------------------------------------------------------------------ 공컨테이너 재고 (Empty Container Stock)
SIZES = ['20GP', '40GP', '40HC', '45HC', '20RF', '40RF', '특수']


def stock(term, code, qty, bad=None):
    """qty: SIZES 순서의 사용 가능 수량, bad: 손상(Damage) 수량. 터미널이 나눠 주지 않는 칸은 None"""
    return dict(term=term, reg=REG[term], code=code, q=[None if x is None else num(x) for x in qty], bad=bad)


def e_bptc(w, codes):
    out = []
    page = w.text('https://info.bptc.co.kr/content/od/frame/yard_new_empty_frame_od_kr.jsp?p_id=EMPT_NE_KR&snb_num=8&snb_div=service&pop_ok=Y')
    if '신선대' not in page:
        raise ValueError('공컨 표를 찾지 못함')
    for c in table(page):
        for term, x in (('신선대', c[:10]), ('감만', c[10:20])) if len(c) >= 20 else ():
            if x[0] in codes:                                     # GP20 GP40 OT20 OT40 FL20 FL40 HQ20 HQ40 HQ45
                q = [num(v) for v in x[1:]]
                out.append(stock(term, x[0], [q[0], q[1], q[7], q[8], None, None, sum(q[2:7])]))
    return out


def e_simple(term, url, order):
    """한 줄에 선사와 규격별 수량이 있는 화면"""
    def go(w, codes):
        rows = [c for c in table(w.text(url)) if len(c) > max(i for i in order if i is not None)]
        if not rows:
            raise ValueError('공컨 표를 찾지 못함')
        return [stock(term, c[0], [c[i] if i else None for i in order]) for c in rows if c[0] in codes]
    return go


def e_snct(w, codes):
    w.raw(SNCT + 'vslWorkStatus.jsp')
    rows = [c for c in table('<table>' + w.text(SNCT.replace('/vessel/', '/main/') + '_fetchEmptyData_new.jsp')) if len(c) >= 13]
    if not rows:
        raise ValueError('공컨 표를 찾지 못함')
    return [stock('선광신항', c[0], [c[1], c[2], c[3], c[4], c[5], c[6], sum(num(x) for x in c[7:13])]) for c in rows if c[0] in codes]


def e_hjit(w, codes):
    L = w.json('https://www.hjit.co.kr/kor/main/prg2/getPrg2.json')['result']['data_list']
    return [stock('한진신항', v['opr'], [v['m20'], v['m40'], v['m40hc'], v['m45'], None, None, None]) for v in L if v['opr'] in codes]


def e_pctc(w, codes):
    out = []
    w.raw('https://www.pctc21.com/esvc/yard/emptyStatus')
    for code in codes:
        q, bad = [0] * 7, 0
        for v in w.json(f'https://www.pctc21.com/esvc/yard/emptyStatus/data?shippingCode={code}') or []:
            size = str(v.get('CON_SIZE') or '')
            i = 0 if size[:1] == '2' else 1 if size == '42' else 2
            if v.get('DMG_COND') not in ('S', None):
                bad += num(v['CNT'])
            else:
                q[{'G0': (0, 1, 2), 'R0': (4, 5, 5)}.get(v.get('CON_TYPE'), (6, 6, 6))[i]] += num(v['CNT'])
        if sum(q) + bad:
            out.append(stock('PCTC', code, q, bad))
    return out


def e_hjnc(w, codes):
    out, base = [], 'https://www.hjnc.co.kr/esvc/onDock/emptyStatus'
    w.raw(base)
    for code in codes:
        got = w.json(f'{base}/data?shippingCode={code}') or []
        q = [0] * 7
        if got:                                                   # 화면과 같이 두 번째 자료가 있으면 그 값을 쓴다
            cnt = {(v['CON_TYPE'], v['CON_SIZE']): num(v['CNT']) for v in got + (w.json(f'{base}/dataCMS?PTNR_CODE={code}') or [])}
            for (kind, size), n in cnt.items():
                i = 0 if size == '20' else 3 if size == '45' else 2 if size in ('40HC', '4HSR') else 1
                q[i if kind == 'G' else 4 if kind == 'R' and i == 0 else 5 if kind == 'R' else 6] += n
        if sum(q):
            out.append(stock('HJNC', code, q))
    return out


def yard_rows(term, code, page):
    """GP/RF/OT... 줄마다 뒤쪽에 20' S·D, 40' S·D, 40'HC S·D 가 있는 화면 (S=정상, D=손상)"""
    rows = {c[0]: c for c in table(page) if len(c) >= 27}
    if 'GP' not in rows:
        raise ValueError('공컨 표를 찾지 못함')
    s = {k: [num(x) for x in c[19:25]] for k, c in rows.items() if k != '계'}
    g, r = s['GP'], s.get('RF', [0] * 6)
    etc = [v for k, v in s.items() if k not in ('GP', 'RF')]
    q = [g[0], g[2], g[4], 0, r[0], r[2] + r[4], sum(v[0] + v[2] + v[4] for v in etc)]
    bad = sum(v[1] + v[3] + v[5] for v in s.values())
    return [stock(term, code, q, bad)] if sum(q) + bad else []


def e_gwct(w, codes):
    out, page = [], w.text('http://www.gwct.co.kr/sub/sub_F1')
    csrf = re.search(r'content="([^"]+)"', re.search(r'<meta[^>]*name="_csrf"[^>]*>', page).group(0)).group(1)
    for code in codes:
        out += yard_rows('GWCT', code, w.text('http://www.gwct.co.kr/sub/sub_F1/search', form={'ptnrCd': code},
                                              headers={'X-CSRF-TOKEN': csrf, 'X-Requested-With': 'XMLHttpRequest'}))
    return out


def e_gct(w, codes):
    out = []
    for code in list(codes) + ['DYS']:                            # 군산은 DYS 명의도 함께 본다
        out += yard_rows('GCT', code, w.text('http://www.igct.co.kr/e-service/', form={
            'm': 'F', 's': '1', 'xls_mode': '', 'ptnr_code': code, 'screenPath': '', 'callType': ''}))
    return out


EMPTY = {'신선대·감만': e_bptc, 'HJNC': e_hjnc, '한진신항': e_hjit, '선광신항': e_snct,
         'E1CT': e_simple('E1CT', 'https://www.e1ct.co.kr/info/terminal/emptyContainer', [1, 2, 3, 4, None, None, None]),
         'PCTC': e_pctc, 'GCT': e_gct, 'GWCT': e_gwct,
         '허치슨 광양': e_simple('허치슨 광양', 'https://info.kitl.com/jsp/T05/banchul_allow.jsp', [1, 2, 3, 4, None, None, None])}


# ------------------------------------------------------------------ 선사 e-service 의 항구별 ETB (로그인 없이 공개된 선박별 스케줄)
CARRIER = {'남성': 'https://ebiz.namsung.co.kr', '동영': 'https://ebiz.pcsline.co.kr'}
CAR_TERM = {'K03': '신선대', 'BIT': '감만', 'HBT': '허치슨', 'K86': 'HJNC', 'KUN': 'UNCT', 'KUJ': '정일', 'IHN': '한진신항', 'KSN': '선광신항',
            'KE1': 'E1CT', 'PCT': 'PCTC', 'K80': 'GCT', 'K31': 'GWCT', 'KIT': '허치슨 광양'}
CAR_ETC = {'ICT': ('인천', 'ICT'), 'PNC': ('평택', 'PNCT'), 'KDS': ('대산', '대산')}


def carrier(w, site, ships, a, b):
    """{모선명: [기항 ...]} 한 척의 a~b 사이 국내 기항만"""
    base, uno = CARRIER[site], 'UIE0225'
    w.raw(base + '/')
    try:
        w.raw(base + '/main/hom/init', js={'dma_search': {}})
    except urllib.error.HTTPError:
        pass
    ask = lambda path, **k: w.json(base + '/sch/' + path, js={'dma_search': dict(uiNo=uno, **k)})
    codes = {}
    for v in ask('selectVslList')['dlt_vsl']:
        codes.setdefault(re.sub(r'\s+', ' ', v['VSLDES']).strip().upper(), []).append(v['VSLCOD'])
    if not codes:
        raise ValueError('선박 목록이 비어 있음')
    day = lambda d: d.strftime('%Y%m%d')
    tm = lambda r, k: when(re.sub(r'(\d{4})(\d\d)(\d\d)(\d\d)(\d\d).*', r'\1-\2-\3 \4:\5', (r.get(k + 'T') or '') + (r.get(k + 'H') or '')))

    def one(ship):
        calls = {}
        for code in codes.get(ship, []):
            for y in ask('selectVoyList', vsl=code).get('dlt_voy') or []:
                if not (y.get('ETD', '') <= day(b) and (y.get('ETA') or '9') >= day(a)):
                    continue
                for r in ask('selectVslSch', vsl=code, voy=y['VOYD'], vslvoy=code + y['VOYD']).get('dlt_result') or []:
                    etb, etd = tm(r, 'CEB') or tm(r, 'CEA'), tm(r, 'CED')
                    term = CAR_TERM.get(r.get('TMNL'))
                    if not (r.get('PORT') or '').startswith('KR') or not etb or not a <= etb <= b:
                        continue
                    reg, name = (REG[term], term) if term else CAR_ETC.get(r['TMNL'], ('', (r.get('TDES') or r['TMNL']).strip()[:20]))
                    if any(k[0] == name and abs(k[1] - etb) < dt.timedelta(hours=6) for k in calls):
                        continue                                  # 앞뒤 항차 양쪽에 같은 기항이 들어 있다
                    calls[name, etb] = dict(reg=reg, term=name, etb=fmt(etb), atb=fmt(tm(r, 'AEB')), skip=etb == etd)
        return sorted(calls.values(), key=lambda c: c['etb'])
    with ThreadPoolExecutor(4) as pool:
        return dict(zip(ships, pool.map(one, ships)))


def carriers(rows, cache, t):
    """화면에 보이는 기간의 모선만 조회해 터미널 일정과 짝짓는다."""
    a, b = t - dt.timedelta(days=3), t + dt.timedelta(days=9)
    near = [r for r in rows if r['etd'] >= t - dt.timedelta(days=1) and r['eta'] <= t + dt.timedelta(days=8)]
    dy = {r['ship'] for r in near if r['line'] == 'DYS'}
    want = {'동영': sorted(dy), '남성': sorted({r['ship'] for r in near} - dy)}
    out = {}
    with ThreadPoolExecutor(2) as pool:
        jobs = {n: pool.submit(attempt, carrier, n, L, a, b) for n, L in want.items() if L}
        for n, j in jobs.items():
            got, err = j.result()
            if err:
                log(f'  선사 일정 실패 {n}: {err}')
            else:
                cache['선사 ' + n] = dict(t=fmt(t), ships=got)
            old = cache.get('선사 ' + n) or dict(t=None, ships={})
            for ship in want[n]:
                out[ship] = dict(site=n, t=old['t'], ok=not err, calls=[dict(c) for c in old['ships'].get(ship, [])])
    for ship, v in out.items():                                   # 같은 터미널끼리, 남으면 같은 항구끼리 가까운 순서로
        mine = [r for r in rows if r['ship'] == ship and r['eta'] >= a]
        used = set()
        for key, limit in (('term', 5), ('reg', 3)):
            pair = sorted((abs(when(c['etb']) - r['eta']), i, k) for i, c in enumerate(v['calls']) for k, r in enumerate(mine)
                          if c[key] == (r['term'] if key == 'term' else REG[r['term']]) and (not c['skip'] or r.get('skip')))
            for gap, i, k in pair:
                if gap <= dt.timedelta(days=limit) and 'voy' not in v['calls'][i] and k not in used:
                    used.add(k)
                    v['calls'][i].update(voy=mine[k]['voy'], tt=mine[k]['term'], eta=fmt(mine[k]['eta']))
    return out


# ------------------------------------------------------------------ 엑셀(Proforma) 읽기
def read_xlsx(path):
    N = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    z = zipfile.ZipFile(path)
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).iter(N + 'si'):
            shared.append(''.join(t.text or '' for t in si.iter(N + 't')))
    rel = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    out = {}
    for sh in ET.fromstring(z.read('xl/workbook.xml')).iter(N + 'sheet'):
        target = rel[sh.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')]
        cells = {}
        for c in ET.fromstring(z.read('xl/' + target.lstrip('/').removeprefix('xl/'))).iter(N + 'c'):
            m = re.match(r'([A-Z]+)(\d+)', c.get('r'))
            col = 0
            for ch in m.group(1):
                col = col * 26 + ord(ch) - 64
            v = c.find(N + 'v')
            if c.get('t') == 'inlineStr':
                val = ''.join(t.text or '' for t in c.iter(N + 't'))
            elif v is None or v.text is None:
                continue
            else:
                val = shared[int(v.text)] if c.get('t') == 's' else v.text
            cells[int(m.group(2)), col] = val
        out[sh.get('name')] = cells
    return out


def load_routes():
    files = [f for f in glob.glob(os.path.join(HERE, '엑셀', '*.xlsx')) if not os.path.basename(f).startswith('~$')]
    if not files:
        raise RuntimeError("'엑셀' 폴더에 Vessel Proforma Schedules 파일이 없습니다")
    path = max(files, key=os.path.getmtime)
    routes = []
    for sheet, cells in read_xlsx(path).items():
        slot = 'slot' in sheet.lower()
        if not slot and 'own' not in sheet.lower():
            continue
        for (r, c) in sorted(cells):
            if c != 1 or cells[r, c].strip() != 'Route':
                continue
            v = [x.strip() for x in ' \n'.join(cells.get((r + i, 2), '') for i in range(1, 4)).split('\n') if x.strip()]
            kr = [cells.get((r + 1, k), '') for k in range(4, 40) if cells.get((r, k), '').startswith('KR')]
            nss = any(re.search(r'\(NSS\)\s*$', x) for x in v)
            routes.append(dict(cat='slot' if slot else 'joint' if nss else 'swap', route=cells[r + 1, 1].strip(), v=v,
                               kr=list(dict.fromkeys(TCODE.get(x, x) for x in kr if x))))
    return routes, os.path.basename(path)


def classify(rows, routes, cfg):
    """터미널 항로명을 엑셀 항로명으로 바꾸고, 보드에 넣을 모선만 남긴다."""
    names, own = {r['route'] for r in routes}, set(cfg['남성코드'])
    out = []
    for r in rows:
        if not (r['eta'] and r['etd'] and r['voy']):
            continue
        alias = cfg['항로별칭'].get(r['term'], {})
        r['own'] = r['line'] in own
        blank = cfg['항로칸이_없는_터미널'].get(r['term'])
        lane = r['tl']
        route = alias.get(f"{lane}@{r['ship']}", alias.get(lane))
        if route is None:
            tagged = any(k.startswith(lane + '@') for k in alias)
            route = blank.get(r['line']) if blank else lane if lane in names and not tagged else None
        if route is None and r['own']:
            route = lane or '미확인'                     # 남성 모선은 항로를 몰라도 빠뜨리지 않는다
        if route:
            r['route'] = route
            r['cats'] = list(dict.fromkeys(x['cat'] for x in routes if x['route'] == route)) or ['joint']
            r['reg'] = REG[r['term']]
            out.append(r)
    return out


# ------------------------------------------------------------------ 변경 이력
def fmt(d):
    return d.strftime('%Y-%m-%d %H:%M') if d else None


def minutes(a, b):
    return abs((when(a) - when(b)).total_seconds()) / 60


def update_history(hist, rows, ok_terms, t):
    """hist: {'터미널|항차': {first, last, log, gone, miss}}"""
    seen = set()
    for r in rows:
        k = f"{r['term']}|{r['voy']}"
        seen.add(k)
        cur = dict(berth=r['berth'], eta=fmt(r['eta']), etd=fmt(r['etd']))
        info = {x: r[x] for x in ('term', 'reg', 'voy', 'ship', 'line', 'route', 'tl', 'cats', 'own')}
        h = hist.get(k)
        if h is None:
            hist[k] = dict(info, first=dict(cur, t=fmt(t)), last=cur, log=[], miss=0, gone=None)
            continue
        h.update(info, miss=0)
        if h.get('gone'):
            h['log'].append(dict(t=fmt(t), kind='back', a=h['last'], b=cur))
            h['gone'] = None
        a = h['last']
        if a['berth'] != cur['berth'] or minutes(a['eta'], cur['eta']) >= 30 or minutes(a['etd'], cur['etd']) >= 60:
            h['log'].append(dict(t=fmt(t), kind='change', a=a, b=cur))
            h['last'] = cur
    for k, h in list(hist.items()):
        if when(h['last']['etd']) < t - dt.timedelta(days=60):
            del hist[k]                                   # 오래된 항차는 정리 (모선항차 번호가 해마다 반복됨)
        elif k not in seen and h['term'] in ok_terms and not h.get('gone') and when(h['last']['eta']) > t:
            h['miss'] = h.get('miss', 0) + 1
            if h['miss'] >= 2:                            # 두 번 연속 안 보일 때만 '사라짐'
                h['gone'] = fmt(t)
                h['log'].append(dict(t=fmt(t), kind='gone', a=h['last'], b=None))


# ------------------------------------------------------------------ 한 번 수집
LOCK = threading.Lock()


def attempt(fn, *args):
    for i in range(2):
        try:
            return fn(Web(), *args), None
        except Exception as e:
            err = f'{type(e).__name__}: {e}'
            if i == 0:
                time.sleep(3)
    return None, err


def collect():
    with LOCK:
        return _collect()


def _collect():
    t = now()
    cfg = load_json(os.path.join(HERE, 'config.json'), {})
    routes, excel = load_routes()
    a, b = t - dt.timedelta(days=2), t + dt.timedelta(days=30)
    cache = load_json(os.path.join(DATA, 'cache.json'), {})
    status, rows, ok_terms = {}, [], set()
    with ThreadPoolExecutor(6) as pool:
        jobs = {n: pool.submit(attempt, f, a, b) for n, f in SCHEDULE.items()}
        for n, j in jobs.items():
            got, err = j.result()
            if got is not None and not got:
                got, err = None, '빈 목록'
            if err:
                old = cache.get(n)
                status[n] = dict(ok=False, t=old and old['t'], err=err)
                log(f'  일정 실패 {n}: {err}')
                if old:
                    rows += [dict(r, eta=when(r['eta']), etd=when(r['etd'])) for r in old['rows']]
            else:
                status[n] = dict(ok=True, t=fmt(t))
                ok_terms.update(TERMS.get(n, (n,)))
                rows += got
                cache[n] = dict(t=fmt(t), rows=[dict(r, eta=fmt(r['eta']), etd=fmt(r['etd'])) for r in got])
    rows = classify([r for r in rows if r['etd'] and r['etd'] > a], routes, cfg)

    works = {}
    active = [r for r in rows if r['eta'] <= t <= r['etd'] + dt.timedelta(hours=3) and not r.get('skip')]
    with ThreadPoolExecutor(5) as pool:
        jobs = {}
        for n, f in WORK.items():
            mine = [r for r in active if r['term'] in TERMS.get(n, (n,))]
            if mine:
                jobs[n] = pool.submit(attempt, f, mine)
        for n, j in jobs.items():
            got, err = j.result()
            if err:
                log(f'  작업현황 실패 {n}: {err}')
                status[n]['work'] = err
            works.update(got or {})
    snct, err = attempt(snct_plan)

    empty = []
    with ThreadPoolExecutor(4) as pool:
        jobs = {n: pool.submit(attempt, f, cfg['남성코드']) for n, f in EMPTY.items()}
        for n, j in jobs.items():
            got, err = j.result()
            if err:
                log(f'  공컨 실패 {n}: {err}')
            else:
                cache['공컨 ' + n] = dict(t=fmt(t), rows=got)
            old = cache.get('공컨 ' + n) or dict(t=None, rows=[])
            for term in TERMS.get(n, (n,)):                       # 재고가 없는 터미널도 0으로 보여준다
                mine = [r for r in old['rows'] if r['term'] == term]
                empty += [dict(r, t=old['t'], ok=not err) for r in mine or [stock(term, '-', [0] * 7)]]

    car = carriers(rows, cache, t)

    hist = load_json(os.path.join(DATA, 'history.json'), {})
    update_history(hist, rows, ok_terms, t)

    def out(r, **k):
        return dict({x: r[x] for x in ('reg', 'term', 'berth', 'voy', 'ship', 'line', 'route', 'tl', 'cats', 'own')},
                    eta=fmt(r['eta']), etd=fmt(r['etd']), skip=bool(r.get('skip')), x=r.get('x') or {}, **k)
    working, plan = [], []
    for r in sorted(rows, key=lambda r: r['eta']):
        v = works.get((r['term'], r['voy']))
        if r in active:
            done = v and v['d'] and v['d'][0] + v['l'][0] >= v['d'][1] + v['l'][1]
            if t <= r['etd'] or (v and not done):         # 출항 시각이 지났고 작업도 끝났으면 뺀다
                working.append(out(r, **(v or work(None, None, n=r.get('qc')))))
        elif t < r['eta'] <= t + dt.timedelta(hours=48) and not r.get('skip'):
            gc = (snct or {}).get(r['voy']) if r['term'] == '선광신항' else None
            if gc or r.get('qc'):
                plan.append(out(r, gc=gc or [], n=None if gc else r['qc']))
    db = dict(t=fmt(t), every=cfg.get('갱신간격_분', 10), excel=excel, status=status, work=working, plan=plan, empty=empty, car=car,
              rows=[out(r, n=r.get('qc'), gc=(snct or {}).get(r['voy']) if r['term'] == '선광신항' else None) for r in rows],
              routes=routes, hist=[h for h in hist.values()])
    save_json(os.path.join(DATA, 'cache.json'), cache)
    save_json(os.path.join(DATA, 'history.json'), hist)
    save_json(os.path.join(DATA, 'data.json'), db)
    bad = [n for n, s in status.items() if not s['ok']]
    log(f"수집 완료: 일정 {len(rows)}건, 작업 중 {len(working)}척, 성공 {len(status) - len(bad)}/{len(status)}곳"
        + (f" (실패: {', '.join(bad)})" if bad else ''))
    return db


# ------------------------------------------------------------------ 화면 서버
WAKE = threading.Event()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        name = {'/': 'page.html', '/data.json': os.path.join('data', 'data.json')}.get(self.path.split('?')[0])
        try:
            with open(os.path.join(HERE, name), 'rb') as f:
                self.send(200, f.read(), 'application/json' if name.endswith('json') else 'text/html; charset=utf-8')
        except (TypeError, FileNotFoundError):
            self.send(404, b'{}', 'application/json')

    def do_POST(self):
        if self.path == '/refresh':
            WAKE.set()
            return self.send(202, b'{}', 'application/json')
        self.send(404, b'{}', 'application/json')

    def log_message(self, *a):
        pass


def loop(every):
    while True:
        start = time.time()
        WAKE.clear()
        try:
            collect()
        except Exception:
            log('수집 중 오류\n' + traceback.format_exc())
        time.sleep(60)                                    # 연달아 눌러도 1분에 한 번만
        WAKE.wait(max(0, every * 60 - (time.time() - start)))


def main():
    os.makedirs(DATA, exist_ok=True)
    if '--once' in sys.argv:
        collect()
        return
    cfg = load_json(os.path.join(HERE, 'config.json'), {})
    port, every = cfg.get('포트', 8765), max(5, cfg.get('갱신간격_분', 10))
    url = f'http://localhost:{port}/'
    try:
        srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)     # 이 PC에서만 열린다
    except OSError:
        print('이미 실행 중입니다. 화면만 엽니다.')
        webbrowser.open(url)
        return
    log(f'시작: {url} , {every}분마다 갱신')
    threading.Thread(target=loop, args=(every,), daemon=True).start()
    if '--no-browser' not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
