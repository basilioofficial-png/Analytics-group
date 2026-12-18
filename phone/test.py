from pilot import *
v=read('example/sessions.csv')
assert replay(v,4)['fallback']==1
assert replay(v,4,5)['fallback']==0
assert replay(v,6)['coverage_pct']==100
e=read('example/events.csv');l=read('example/leases.csv')
a=list(match(e,l))
assert [r['status'] for r in a]==['CANDIDATE','NO_LINE','NO_LEASE','CONFLICT']
assert a[0]['events']==2 and a[0]['session_id']=='s1'
assert list(match([dict(e[0],started=l[0]['end'])],l))[0]['status']=='NO_LEASE'
print('OK')
