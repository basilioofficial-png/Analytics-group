// mongosh, read-only. Use the Studio database.
const since = new Date(Date.now()-7*86400000);
const until = new Date(Date.now()-30*60000);
const log = db.getCollection('studio_events_v1');
const groups=log.aggregate([
 {$match:{receivedAt:{$gte:since},kind:{$in:['submit_attempt','received','deal_linked']},requestId:{$ne:''}}},
 {$group:{_id:'$requestId',first:{$min:'$receivedAt'},steps:{$addToSet:'$kind'},deals:{$addToSet:'$dealId'}}},
 {$match:{first:{$lt:until}}}
]);
for(const r of groups){
 const missing=['submit_attempt','received','deal_linked'].filter(k=>!r.steps.includes(k));
 if(missing.length||r.deals.filter(Boolean).length>1)printjson({requestId:r._id,missing,deals:r.deals.filter(Boolean)});
}
printjson({serverWithoutRequest:log.countDocuments({producer:'backend',requestId:'',receivedAt:{$gte:since,$lt:until}})});
