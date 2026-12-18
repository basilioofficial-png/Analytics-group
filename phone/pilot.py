"""Offline number pool simulation and normalized inbound MANGO events."""
import csv,sys,json,heapq
from datetime import datetime
from pathlib import Path
from collections import defaultdict
def ts(s):
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None:raise ValueError('Нужен часовой пояс')
    return d.timestamp()
def read(path):
    with open(path,encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f,delimiter=';'))
def replay(rows,n,hold=10,guard=5):
    intervals={}
    for r in rows:
        a,b=ts(r['shown']),ts(r['last_seen'])
        k=r['session_id']
        if not k or b<a or k in intervals:raise ValueError('Проверьте интервал и уникальность сессии')
        intervals[k]=(a,b+60*(hold+guard))
    if not intervals:raise ValueError('Нет данных')
    busy=[];total=[];lost=peak=0
    for a,b in sorted(intervals.values()):
        for q in [busy,total]:
            while q and q[0]<=a:heapq.heappop(q)
        heapq.heappush(total,b)
        peak=max(peak,len(total))
        if len(busy)>=n:lost+=1
        else:heapq.heappush(busy,b)
    return dict(numbers=n,hold_min=hold,guard_min=guard,requests=len(rows),peak=peak,fallback=lost,coverage_pct=round(100*(1-lost/len(rows)),2))
def match(events,leases):
    groups=defaultdict(dict)
    for r in events:
        k=r['entry_id']; sub=(r['call_id'],r['seq'])
        if not k or not all(sub):raise ValueError('Нет ID события')
        if sub in groups[k] and groups[k][sub]!=r:raise ValueError('Конфликт дублей')
        groups[k][sub]=r
    for k,items in groups.items():
        first=min(ts(e['started']) for e in items.values())
        lines={e['line_number'] for e in items.values() if e['line_number']}
        state='NO_LINE' if not lines else 'CONFLICT'
        sid=''
        if len(lines)==1:
            options=[l for l in leases if l['line_number'] in lines and ts(l['start'])<=first<ts(l['end'])]
            if not options:state='NO_LEASE'
            elif len(options)==1 and options[0]['session_id']:
                state='CANDIDATE'
                sid=options[0]['session_id']
        yield dict(entry_id=k,session_id=sid,status=state,events=len(items))
if __name__=='__main__':
    root=Path(sys.argv[1] if len(sys.argv)>1 else 'example')
    sessions=read(root/'sessions.csv')
    stats=[replay(sessions,n,h) for h in (5,10,20) for n in (2,4,6,8,12)]
    calls=list(match(read(root/'events.csv'),read(root/'leases.csv'))) if (root/'events.csv').exists() else []
    print(json.dumps(dict(pool=stats,calls=calls),ensure_ascii=False,indent=2))
