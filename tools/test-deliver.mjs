import assert from 'node:assert/strict'
import {mkdtemp,rm,writeFile,readdir} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {deliver} from './deliver.mjs'
const dir=await mkdtemp(join(tmpdir(),'studio-'))
const run=status=>deliver(dir,'https://example.invalid/api/studio-events','test',async()=>({status}))
try{
  const path=join(dir,crypto.randomUUID()+'.json')
  await writeFile(path,'{}')
  assert.equal((await run(503)).waiting,1)
  assert.equal((await run(429)).waiting,1)
  assert.equal((await run(200)).sent,1)
  assert.equal((await readdir(dir)).length,0)
  await writeFile(path,'{}')
  assert.equal((await run(400)).rejected,1)
  assert.equal((await run(201)).sent,0)
  console.log('OK: retry, replay, rejection quarantine')
}finally{await rm(dir,{recursive:true})}
