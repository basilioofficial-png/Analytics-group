import {readFile,readdir,unlink,rename,stat} from 'node:fs/promises'
import {isAbsolute,join,resolve} from 'node:path'
import {pathToFileURL} from 'node:url'

export async function deliver(dir,url,key,send=fetch){
  const target=new URL(url)
  if(!isAbsolute(dir)||!key||target.protocol!=='https:'||target.username||target.password||
     target.pathname!=='/api/studio-events'||target.search||target.hash)throw Error('Invalid delivery settings')
  const result={sent:0,waiting:0,rejected:0,stale:0}
  const files=await readdir(dir)
  for(const name of files){
    const path=join(dir,name)
    if(name.endsWith('.bad'))result.rejected++
    if(name.endsWith('.tmp') && (await stat(path).catch(()=>null))?.mtimeMs<Date.now()-60000)result.stale++
    if(!/^[a-f0-9-]{36}\.json$/.test(name))continue
    result.waiting++
  }
  for(const name of files.filter(n=>/^[a-f0-9-]{36}\.json$/.test(n)).slice(0,100)){
    const path=join(dir,name)
    let response
    try{
      response=await send(target,{method:'POST',redirect:'error',signal:AbortSignal.timeout(5000),
        headers:{'Content-Type':'application/json',Authorization:'Bearer '+key},body:await readFile(path,'utf8')})
    }catch{break}
    if([200,201].includes(response.status)){
      await unlink(path);result.sent++
    }else if([400,413,415].includes(response.status)){
      await rename(path,path+'.bad');result.rejected++
    }else break
    result.waiting--
  }
  return result
}
if(process.argv[1] && import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
  const r=await deliver(process.env.STUDIO_OUTBOX,process.env.STUDIO_EVENT_URL,process.env.STUDIO_INGEST_KEY)
  console.log(JSON.stringify(r))
  if(r.waiting||r.rejected||r.stale)process.exitCode=1
}
