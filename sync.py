"""Read-only adapters. Run with python3 sync.py direct or bitrix."""
import os,sys,time,json,csv,io,hashlib
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from pathlib import Path
from datetime import datetime
from datetime import date
day=date.fromisoformat
env=os.environ
def post(url,body,headers=None):
    req=Request(url,json.dumps(body).encode(),{'Content-Type':'application/json',**(headers or {})})
    try:
        with urlopen(req,timeout=90) as r:
            return r.status,r.read().decode('utf-8-sig'),r.headers
    except HTTPError as e:
        raise RuntimeError(f'API HTTP {e.code}') from None

def direct():
    start,end=env['FROM'],env['TO']
    if day(start)>day(end): raise ValueError("FROM > TO")
    ids=env['CAMPAIGNS'].split(',')
    if not all(i.isdigit() for i in ids):raise ValueError('CAMPAIGNS')
    vat="YES"
    if vat not in ('YES','NO'):raise ValueError('VAT')
    params=dict(SelectionCriteria=dict(DateFrom=start,DateTo=end,Filter=[dict(Field='CampaignId',Operator='IN',Values=ids)]),
      FieldNames=['Date','CampaignId','Clicks','Cost'],ReportType='CAMPAIGN_PERFORMANCE_REPORT',
      DateRangeType='CUSTOM_DATE',Format='TSV',IncludeVAT=vat,IncludeDiscount='NO')
    params['ReportName']='Studio '+hashlib.sha256(json.dumps(params).encode()).hexdigest()[:16]
    h={'Authorization':'Bearer '+env['DIRECT_TOKEN'],'Accept-Language':'en','returnMoneyInMicros':'false','skipReportHeader':'true','skipReportSummary':'true'}
    if env.get('CLIENT_LOGIN'):h['Client-Login']=env['CLIENT_LOGIN']
    for _ in range(25):
        status,body,headers=post('https://api.direct.yandex.com/json/v5/reports',{'params':params},h)
        if status==200:break
        if status not in (201,202):raise RuntimeError(status)
        time.sleep(max(1,int(headers.get('retryIn',5))))
    else: raise TimeoutError('Повторите запрос позже')
    for r in csv.DictReader(io.StringIO(body),delimiter='\t'):
        yield [r['Date'],'yandex',r['CampaignId'],str(Decimal(r['Cost']).quantize(Decimal('.01'))),r['Clicks']]

from decimal import Decimal
from urllib.parse import urlencode
import re
from data import database, cents

def bitrix():
    hook=env['B24_HOOK'].rstrip('/')
    field=env['STUDIO_EVENT_FIELD']
    if not hook.startswith('https://') or not re.fullmatch('UF_CRM_[A-Z0-9_]+',field):
        raise ValueError('Check webhook and field')
    start=0
    while True:
        params={'filter':{'CATEGORY_ID':env['CATEGORY_ID']},
                'select':['ID','DATE_CREATE','DATE_MODIFY','CONTACT_ID','STAGE_ID','IS_RETURN_CUSTOMER','SOURCE_ID','OPPORTUNITY','CURRENCY_ID',field],
                'order':{'ID':'ASC'},'start':start}
        result=json.loads(post(hook+'/crm.deal.list.json',params)[1])
        if 'error' in result: raise ValueError(result['error'])
        for r in result['result']:
            if r['CURRENCY_ID']!='RUB': raise ValueError('Expected RUB')
            yield (str(r['ID']),r['DATE_CREATE'],str(r.get('CONTACT_ID') or ''),r['STAGE_ID'],
                   cents(r['OPPORTUNITY']),r.get(field) or '',int(r.get('IS_RETURN_CUSTOMER')=='Y'),
                   r.get('SOURCE_ID') or '',r['DATE_MODIFY'])
        if 'next' not in result:break
        start=result['next']
        time.sleep(.6)

def metrika(db):
    counter=env['COUNTER']
    if not counter.isdigit(): raise ValueError('COUNTER')
    url='https://api-metrika.yandex.net/management/v1/counter/'+counter
    def call(path,method='GET'):
        req=Request(url+path,method=method,headers={'Authorization':'OAuth '+env['METRIKA_TOKEN']})
        with urlopen(req,timeout=100) as response:
            return response.read().decode('utf-8-sig')
    fields=['ym:s:visitID','ym:s:clientID','ym:s:dateTime']
    params=urlencode(dict(date1=env['FROM'],date2=env['TO'],source='visits',fields=','.join(fields)))
    job=env.get('LOG_ID') or str(json.loads(call('/logrequests?'+params,'POST'))['log_request']['request_id'])
    if not job.isdigit(): raise ValueError('LOG_ID')
    print('LOG_ID='+job,flush=True)
    path='/logrequest/'+job
    for _ in range(60):
        info=json.loads(call(path))['log_request']
        if info['status']=='processed':break
        if info['status']!='created':raise RuntimeError(info['status'])
        time.sleep(10)
    else: raise TimeoutError('Resume with LOG_ID')
    for part in info['parts']:
        raw=call(path+'/part/'+str(part['part_number'])+'/download')
        for r in csv.DictReader(io.StringIO(raw),delimiter='\t'):
            db.execute('insert or replace into metrika values(?,?,?,?)',[counter]+[r[k] for k in fields])

def sync(db,source):
    with db:
        if source=='direct':
            rows=list(direct())
            for campaign in env['CAMPAIGNS'].split(','):
                db.execute('delete from cost where campaign=? and day between ? and ?',(campaign,env['FROM'],env['TO']))
            for d,_,c,v,n in rows:
                db.execute('insert into cost values(?,?,?,?)',(d,c,cents(v),int(n)))
        elif source=='bitrix':
            rows=list(bitrix())
            if not rows: raise ValueError('Empty CRM snapshot')
            db.execute('delete from deals')
            db.executemany('insert into deals values(?,?,?,?,?,?,?,?,?)',rows)
            db.execute('insert or ignore into history select * from deals')
        elif source=='metrika':metrika(db)
        else:raise ValueError('bitrix | direct | metrika')
        db.execute("insert into runs values(?,datetime('now'))",(source,))

if __name__=='__main__':
    sync(database(),sys.argv[1])
    print('OK')
