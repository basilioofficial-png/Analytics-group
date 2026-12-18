// Run from a clean prod branch. Never print the old URL.
const fs=require('node:fs')
const edits=['lead','orders'].map(name=>{
 const path='src/controllers/'+name+'.ts'
 const raw=fs.readFileSync(path,'utf8')
 const pattern=/https?:\/\/[^\s`?$]+?\/rest\/\d+\/\w+\/*/g
 if((raw.match(pattern)||[]).length!==2)throw Error('Unexpected webhook layout: '+path)
 return [path,raw.replace(pattern,'https://bitrix.invalid/')]
})
for(const [file,data] of edits)fs.writeFileSync(file,data)
