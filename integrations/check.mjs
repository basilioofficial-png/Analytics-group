import {readFileSync as read} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import assert from 'node:assert/strict'
const [front,back]=process.argv.slice(2)
const source=p=>read(p,'utf8')
const moduleOf=s=>import('data:text/javascript;base64,'+Buffer.from(stripTypeScriptTypes(s)).toString('base64'))
const schema=source(back+'/src/utils/studio-touch.ts')
assert.equal(schema,source(front+'/src/app/api/orders/_lib/studio-touch.ts'))
const docs=new Map()
globalThis.mongoose={connection:{db:{collection:()=>({insertOne:async row=>{if(docs.has(row._id))throw {code:11000};docs.set(row._id,row)}})}}}
const {studioEvent,studioFields,limitStudio}=await moduleOf(schema+'\nconst CORS_ORIGINS=["https://studio.pnhd.ru"];\n'+source(back+'/src/utils/studio-events.ts').replace(/^import .*$/gm,''))
const call=(body,key='')=>studioEvent({is:()=>true,body,headers:{origin:'https://studio.pnhd.ru',authorization:key}},{sendStatus:n=>n})
Object.assign(process.env,{STUDIO_CAPTURE:'1',STUDIO_INGEST_KEY:'test',STUDIO_EVENT_FIELD:'UF_CRM_TEST',NEXT_PUBLIC_STUDIO_CAPTURE:'1'})
const values=new Map()
globalThis.window={addEventListener(){},setInterval(){}}
globalThis.document={referrer:'https://example.org/private?test=123',addEventListener(){}}
globalThis.location={pathname:'/shop',search:'?utm_source=yandex&campaign_id=101&group_id=20&network=context&link_id=qr_001&phone=hidden'}
globalThis.sessionStorage=globalThis.localStorage={getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)}
globalThis.fetch=async (url,opts)=>({ok:(await call(JSON.parse(opts.body)))<300})
const browser=await moduleOf("const apiBaseUrl='',analyticsAllowed=()=>true,getClientId=async()=>'123456';\n"+source(front+'/src/components/site/studio-touch.ts').replace(/^import .*$/gm,''))
assert.deepEqual(await browser.studioPayload('cart'),{})
values.set('COOKIE_AGREEMENT','AGREED')
browser.captureStudioVisit()
const {studio}=await browser.studioPayload('cart')
await new Promise(r=>setTimeout(r,10))
assert.equal(docs.size,2)
const [visit,attempt]=[...docs.values()]
assert.equal(visit.props.referrer,'example.org')
assert.equal(visit.props.campaign_id,'101')
assert.equal(visit.props.group_id,"20");assert.equal(visit.props.network,"context");assert.equal(visit.props.link_id,"qr_001")
assert.equal(attempt.requestId,studio.requestId)
assert.equal(studioFields(studio).UF_CRM_TEST,studio.requestId)
assert.equal(JSON.stringify(visit).includes('hidden'),false)
const body={...studio,channel:'design',orderId:'ST-1000',dealId:'20',kind:'deal_linked',eventId:crypto.randomUUID(),at:Date.now()}
assert.equal(await call(body),400)
assert.equal(await call(body,'Bearer test'),201)
assert.equal(await call(body,'Bearer test'),200)
assert.equal(docs.size,3)
window.__analyticsRefused=true
assert.deepEqual(await browser.studioPayload('cart'),{})
console.log('OK: browser, consent, request linkage, trusted events, deduplication (mocks)')
const mock={setHeader(){},sendStatus(n){this.status=n}}
let allowed=0
for(let n=0;n<121;n++)limitStudio({ip:'example'},mock,()=>allowed++)
assert.equal(allowed,120)
assert.equal(mock.status,429)
const {sanitize}=await moduleOf(schema)
const clean=sanitize({...visit,utm_campaign:'buyer@example.org',utm_term:'89991234567',utm_source:'vk'},false)
assert.deepEqual(clean.props,{utm_source:'vk'})
assert.equal(await call(body,'Bearer invalid'),403)
console.log('OK: rate limit, credentials, data minimisation')
const {mkdtemp,readdir,readFile,rm}=await import('node:fs/promises')
const {tmpdir}=await import('node:os')
const {join}=await import('node:path')
const outbox=source(back+'/src/utils/studio-outbox.ts')
assert.equal(outbox,source(front+'/src/app/api/orders/_lib/studio-outbox.ts'))
const {observe}=await moduleOf(schema+'\n'+outbox.replace(/^import .*studio-touch.*$/gm,''))
const dir=await mkdtemp(join(tmpdir(),'queue-'))
try{
  process.env.STUDIO_OUTBOX=dir
  await observe('catalog','123',studio,55)
  const files=await readdir(dir)
  assert.equal(files.length,1)
  assert.ok(files[0].endsWith('.json'))
  const row=JSON.parse(await readFile(join(dir,files[0]),'utf8'))
  assert.equal(row.requestId,studio.requestId)
  assert.equal(await call(row,'Bearer test'),201)
  assert.equal(await call(row,'Bearer test'),200)
  assert.equal(docs.get('studio:deal_linked:catalog:123:55').at,row.at)
  console.log('OK: disk queue to mock Mongo, original timestamp, replay')
}finally{await rm(dir,{recursive:true})}
