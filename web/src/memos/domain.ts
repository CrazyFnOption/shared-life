import { currentOccurrenceAt, occurrenceAt, reminderInstances, legacyReminderHistory } from './reminderSlots'
import type { BlobRestoreAudit } from '../blobRestoreReview'
import type { MemoCalendarCache } from './calendarCache'
import type { Account, AccountContext, Source, User } from '../types'
import { sameSource, sourceKey, sourceValid } from '../sources'
export interface MemoFileManifest {id:string;kind:'photo'|'file';name:string;mime_type:string;size_bytes:number;sha256:string}
export interface MemoCategory {id:string;scope:'private'|'shared';family_id:string|null;creator_id:string;name:string;version:number;deleted?:boolean}
export interface MemoSchedule {start_date:string;end_date:string|null;start_time:string|null;end_time:string|null}
export interface MemoReminder {id:string;mode:'absolute'|'relative';at:string|null;offset_minutes:number;recipient_ids:string[];all_members:boolean}
export interface MemoRecurrence {frequency:'daily'|'weekly'|'monthly'|'yearly';interval:number;calendar:'solar'|'lunar';start_date:string;until:string|null;lunar_month:number|null;lunar_day:number|null;lunar_leap:boolean;weekdays?:number[];month_days?:number[]}
export interface FocusTarget {kind:'memo'|'plan_task';id:string}
export interface MemoFocus {id:string;version:number;targets:FocusTarget[]}
export interface MemoCategoryOrder {id:string;version:number;category_ids:string[]}
export interface MemoDeletionRequest {id:string;memo_id:string;requester_id:string;author_id:string;target_version:number;reason:string;status:'pending'|'accepted'|'rejected'|'stale';version:number;created_at:string;decided_at:string|null}
export interface ChecklistItem {id:string;text:string}
export interface ChecklistState {checked_ids:string[];items_snapshot?:ChecklistItem[]}
export interface MemoChecklist {items:ChecklistItem[];states:Record<string,ChecklistState>}
export function copyChecklist(value?:MemoChecklist):MemoChecklist{return{items:(value?.items??[]).map(item=>({...item})),states:Object.fromEntries(Object.entries(value?.states??{}).map(([key,entry])=>[key,{checked_ids:[...entry.checked_ids],...(entry.items_snapshot?{items_snapshot:entry.items_snapshot.map(item=>({...item}))}:{})}]))}}
export function legacyChecklistKey(record:MemoRecord,day?:string){if(!day||!record.recurrence||!record.reminders?.length)return 'whole';const rule=record.reminders[0]!,origin=rule.mode==='relative'?record.schedule!.start_date:record.recurrence.start_date,initial=rule.mode==='relative'?Date.parse(`${record.schedule!.start_date}T${record.schedule!.start_time??'00:00'}:00+08:00`)-rule.offset_minutes*60000:Date.parse(rule.at!);return occurrenceAt(new Date(initial+Date.parse(day+'T00:00:00Z')-Date.parse(origin+'T00:00:00Z')).toISOString())}
export function completionScope(record:{completed?:boolean;reminders?:MemoReminder[];recurrence?:MemoRecurrence|null}){return !record.completed&&record.reminders?.length&&(record.recurrence||record.reminders.length>1)?'occurrence':'whole'}
export function checklistView(record:{checklist?:MemoChecklist;archived?:boolean;occurrence_at?:string;current_occurrence_at?:string|null;completed?:boolean;reminders?:MemoReminder[];recurrence?:MemoRecurrence|null}){const key=record.occurrence_at??(completionScope(record)==='occurrence'?record.current_occurrence_at:null)??'whole',entry=record.checklist?.states[key],items=entry?.items_snapshot??(record.archived?[]:record.checklist?.items??[]),checked=new Set(entry?.checked_ids??[]);return{key,items,checked,count:items.filter(item=>checked.has(item.id)).length}}
export interface MemoRotation {starts_at:string;members:[string,string];through:string[];suspended:boolean;nudged:string[]}
export interface MemoMessage {nudged?:boolean;occurrence_at?:string;reminder_id?:string;record_version?:number;is_recurring?:boolean;completion_scope?:'whole'|'occurrence';delivery_at?:string;delivery_revision?:number;id:string;kind:'reminder'|'monthly_report'|'weekly_review'|'memo_deletion_request'|'plan_deletion_request'|'expense_change_request'|'expense_category_change'|'family_invite';target_type:'memo'|'monthly_report'|'weekly_review'|'deletion_request'|'plan_deletion_request'|'expense_change_request'|'expense_category_change'|'family_invite';target_id:string;record_id:string;title:string;created_at:string;source:Source;ignored?:boolean}
export function messageOccurrenceAt(message:MemoMessage):string|undefined{return message.completion_scope==='occurrence'?message.occurrence_at:undefined}
export interface MemoData {rotation_first_id?:string|null;checklist_items?:ChecklistItem[];checklist_checks?:{item_id:string;checked:boolean}[];checklist_occurrence_at?:string;category_id:string|null;title:string;body_markdown:string;attachments:MemoFileManifest[];kind?:'memo'|'schedule';schedule?:MemoSchedule|null;reminders?:MemoReminder[];recurrence?:MemoRecurrence|null}
export interface MemoOccurrenceState {start_date:string;archived_at:string|null;completed:boolean;suppressed?:boolean;schedule?:MemoSchedule}
export interface MemoReminderOccurrence {occurrence_at:string;reminder_id:string;archived_at:string|null;completed:boolean}
export type PastMemoRotation=MemoRotation & {ends_at:string}
export interface MemoRecord extends MemoData {past_rotations?:PastMemoRotation[];excluded_occurrences?:string[];rotation?:MemoRotation;recipient_occurrence?:Pick<MemoReminderOccurrence,'occurrence_at'|'reminder_id'>|null;snoozed_occurrences?:{occurrence_at:string;delivery_at:string}[];checklist?:MemoChecklist;id:string;scope:'private'|'shared';family_id:string|null;author_id:string;updated_by:string;completed:boolean;completed_at?:string|null;version:number;created_at:string;updated_at:string;archived?:boolean;archived_at?:string|null;auto_archive_suppressed?:boolean;archived_occurrences?:MemoOccurrenceState[];reminder_occurrences?:MemoReminderOccurrence[];current_occurrence_at?:string|null;deleted?:boolean}
export interface MemoAttachment extends MemoFileManifest {memo_id:string;created_by:string;state:'pending'|'uploaded'|'deleted'}
export interface MemoOperation {op_id:string;entity_type:'category'|'memo'|'focus'|'category_order'|'deletion_request';entity_id:string;kind:string;base_version:number;data:MemoData|{name:string}|{completed:boolean;occurrence_date?:string;occurrence_at?:string;message_id?:string}|{archived:boolean;occurrence_date?:string;occurrence_at?:string}|{targets:FocusTarget[]}|{category_ids:string[]}|{target_category_id:string|null}|{memo_id:string;target_version:number;reason:string}|{accepted:boolean}|{item_id:string;checked:boolean;occurrence_at?:string}|{message_id:string;occurrence_at:string;until:string}|Record<string,never>}
export type MemoEntity=MemoCategory|MemoRecord|MemoFocus|MemoCategoryOrder|MemoDeletionRequest
export interface MemoReceipt {op_id:string;entity_type:MemoOperation['entity_type'];entity_id:string;version:number;record:MemoEntity;effects?:{memos?:MemoRecord[];categories?:MemoCategory[];category_order?:MemoCategoryOrder}}
export interface MemoSnapshot {source:Source;categories:MemoCategory[];memos:MemoRecord[];attachments:MemoAttachment[];users:User[];focus?:MemoFocus;category_order?:MemoCategoryOrder;deletion_requests?:MemoDeletionRequest[];messages?:MemoMessage[]}
export interface MemoPending {operation:MemoOperation;source:Source;frozen?:boolean;restore_review?:boolean;local_at?:string;error?:string;error_code?:string;conflict?:MemoEntity}
export interface MemoBlob extends MemoFileManifest {original_source?:Source;restore_binding?:BlobRestoreAudit;memo_id:string;source:Source;blob:Blob;pending:boolean;frozen?:boolean;restore_review?:boolean;error?:string}
export interface MemoPartition {calendar?:Record<string,MemoCalendarCache>;key:string;user_id:string;source:Source;categories:MemoCategory[];local_categories:MemoCategory[];snapshot:MemoRecord[];local:MemoRecord[];attachments:MemoAttachment[];blobs:MemoBlob[];queue:MemoPending[];users:User[];synced_at:string|null;focus?:MemoFocus;local_focus?:MemoFocus;category_order?:MemoCategoryOrder;local_category_order?:MemoCategoryOrder;deletion_requests?:MemoDeletionRequest[];local_deletion_requests?:MemoDeletionRequest[];messages?:MemoMessage[]}
export function newMemoPartition(source:Source):MemoPartition{return{key:sourceKey(source),user_id:source.user_id,source:{...source},categories:[],local_categories:[],snapshot:[],local:[],attachments:[],blobs:[],queue:[],users:[],synced_at:null,calendar:{},deletion_requests:[],local_deletion_requests:[],messages:[]}}
export function applyMemoOperation(p:MemoPartition,op:MemoOperation,userId:string,timestamp=new Date().toISOString()):void{
 if(op.entity_type==='focus'){if(!p.local_focus||p.local_focus.id!==op.entity_id||p.local_focus.version!==op.base_version)throw new Error('focus_conflict');p.local_focus={id:op.entity_id,version:op.base_version+1,targets:(op.data as {targets:FocusTarget[]}).targets.map(t=>({...t}))};return}
 if(op.entity_type==='category_order'){if(!p.local_category_order||p.local_category_order.id!==op.entity_id||p.local_category_order.version!==op.base_version)throw new Error('category_order_conflict');p.local_category_order={id:op.entity_id,version:op.base_version+1,category_ids:[...(op.data as {category_ids:string[]}).category_ids]};return}
 if(op.entity_type==='deletion_request'){
  p.local_deletion_requests??=[]
  if(op.kind==='create'){const d=op.data as {memo_id:string;target_version:number;reason:string},memo=p.local.find(m=>m.id===d.memo_id);if(!memo)throw new Error('memo_not_found');p.local_deletion_requests.push({id:op.entity_id,...d,requester_id:userId,author_id:memo.author_id,status:'pending',version:1,created_at:new Date().toISOString(),decided_at:null})}
  else{const request=p.local_deletion_requests.find(r=>r.id===op.entity_id);if(!request||request.version!==op.base_version)throw new Error('request_conflict');request.version++;request.status=(op.data as {accepted:boolean}).accepted?'accepted':'rejected';request.decided_at=new Date().toISOString();if(request.status==='accepted'){const memo=p.local.find(m=>m.id===request.memo_id);if(memo){memo.deleted=true;memo.version++}}}return
 }
 if(op.entity_type==='category'){
  const before=p.local_categories.find(c=>c.id===op.entity_id)
  if((before?.version??0)!==op.base_version)throw new Error('category_conflict')
  if(op.kind==='create'){if(before)throw new Error('category_exists');p.local_categories.push({id:op.entity_id,scope:p.source.scope,family_id:p.source.family_id,creator_id:userId,name:(op.data as {name:string}).name,version:1})}
  else if(op.kind==='delete'){if(!before)throw new Error('category_not_found');const target=(op.data as {target_category_id:string|null}).target_category_id;for(const memo of p.local.filter(m=>m.category_id===before.id)){memo.category_id=target;memo.version++}p.local_categories=p.local_categories.filter(c=>c.id!==before.id)}
  else{if(!before)throw new Error('category_not_found');before.name=(op.data as {name:string}).name;before.version++}return
 }
 const index=p.local.findIndex(m=>m.id===op.entity_id),before=p.local[index]
 if((before?.version??0)!==op.base_version)throw new Error('memo_conflict')
 let next:MemoRecord
 if(op.kind==='create'){if(before)throw new Error('memo_exists');const now=new Date().toISOString();next={...op.data as MemoData,id:op.entity_id,scope:p.source.scope,family_id:p.source.family_id,author_id:userId,updated_by:userId,completed:false,archived:false,deleted:false,version:1,created_at:now,updated_at:now}}
 else{
  if(!before)throw new Error('memo_not_found')
  let data:Partial<MemoRecord>
  if(op.kind==='complete'||op.kind==='archive'){
   const input=op.data as {completed?:boolean;archived?:boolean;occurrence_date?:string;occurrence_at?:string},desired=op.kind==='complete'?!!input.completed:!!input.archived
   const cached=Object.values(p.calendar??{}).flatMap(cache=>cache.occurrences.filter(row=>row.memo_id===before.id))
   let target=input.occurrence_at
   if(!target&&input.occurrence_date&&(before.reminders?.length??0)>1){
    const all=before.reminders!.flatMap(reminder=>{const initial=reminder.mode==='absolute'?Date.parse(reminder.at!):Date.parse(`${before.schedule!.start_date}T${before.schedule!.start_time??'00:00'}:00+08:00`)-reminder.offset_minutes*60000;const origin=before.recurrence?.start_date??before.schedule?.start_date??occurrenceAt(new Date(initial).toISOString()).slice(0,10);return reminderInstances(before,initial+Date.parse(input.occurrence_date!+'T00:00:00Z')-Date.parse(origin+'T00:00:00Z'),cached)}).filter(row=>row.occurrence_date===input.occurrence_date)
    const archived=(before.reminder_occurrences??[]).filter(slot=>slot.archived_at&&all.some(row=>row.occurrence_at===occurrenceAt(slot.occurrence_at)))
    const candidates=all.filter(row=>!archived.some(slot=>occurrenceAt(slot.occurrence_at)===row.occurrence_at)).sort((a,b)=>a.occurrence_at!.localeCompare(b.occurrence_at!)),due=candidates.filter(row=>Date.parse(row.occurrence_at!)<=Date.parse(timestamp))
    target=!desired&&archived.length?archived.sort((a,b)=>a.occurrence_at.localeCompare(b.occurrence_at)).at(-1)!.occurrence_at:(due.length?due:candidates)[0]?.occurrence_at
    if(!target)throw new Error('no_pending_occurrence')
   }
   if(!target&&!input.occurrence_date&&op.kind==='complete'&&!before.completed&&(before.recurrence||(before.reminders?.length??0)>1)&&before.reminders?.length){target=currentOccurrenceAt(before,Date.parse(timestamp),cached)??undefined;if(!target)throw new Error('no_pending_occurrence')}
   if(target){
    const at=occurrenceAt(target),prior=before.reminder_occurrences?.find(slot=>occurrenceAt(slot.occurrence_at)===at)
    const instance=[...cached,...reminderInstances(before,Date.parse(at),cached)].find(row=>row.occurrence_at&&occurrenceAt(row.occurrence_at)===at)
    const confirmed=before.recipient_occurrence?.occurrence_at===at?before.recipient_occurrence.reminder_id:undefined
    const reminderId=prior?.reminder_id??instance?.reminder_id??confirmed??(before.current_occurrence_at&&occurrenceAt(before.current_occurrence_at)===at?before.reminders?.find(reminder=>reminder.mode==='absolute'&&occurrenceAt(reminder.at??'').slice(11,16)===at.slice(11,16))?.id:undefined)
    if(!at||!reminderId)throw new Error('invalid_occurrence')
    data={reminder_occurrences:[...(before.reminder_occurrences??[]).filter(slot=>occurrenceAt(slot.occurrence_at)!==at),{occurrence_at:at,reminder_id:reminderId,archived_at:desired?prior?.archived_at??timestamp:null,completed:op.kind==='complete'?desired:desired?prior?.completed??false:false}],current_occurrence_at:null}
   }else if(before.kind==='schedule'&&input.occurrence_date&&(before.recurrence||(before.archived_occurrences??[]).some(e=>e.start_date===input.occurrence_date))){
    const day=input.occurrence_date??before.schedule!.start_date,entries=(before.archived_occurrences??[]).filter(e=>e.start_date!==day),prior=before.archived_occurrences?.find(e=>e.start_date===day)
    const schedule=prior?.schedule??{...before.schedule!,start_date:day,end_date:before.schedule!.end_date?new Date(Date.parse(day)+Date.parse(before.schedule!.end_date)-Date.parse(before.schedule!.start_date)).toISOString().slice(0,10):null}
    entries.push({start_date:day,archived_at:desired?prior?.archived_at??timestamp:null,completed:op.kind==='complete'?desired:desired?prior?.completed??false:false,suppressed:!desired,schedule})
    data={archived_occurrences:entries}
   }else data={archived:desired,archived_at:desired?before.archived_at??timestamp:null,completed:op.kind==='complete'?desired:desired?before.completed:false,completed_at:op.kind==='complete'&&desired?timestamp:null,auto_archive_suppressed:!desired}
  }else if(op.kind==='check_item'){
   const input=op.data as {item_id:string;checked:boolean;occurrence_at?:string},checklist=copyChecklist(before.checklist),key=input.occurrence_at?occurrenceAt(input.occurrence_at):'whole',entry=checklist.states[key]??{checked_ids:[]},items=entry.items_snapshot??checklist.items
   if(!items.some(item=>item.id===input.item_id)||before.archived)throw new Error('checklist_item_not_found')
   entry.checked_ids=items.filter(item=>item.id===input.item_id?input.checked:entry.checked_ids.includes(item.id)).map(item=>item.id);checklist.states[key]=entry;data={checklist}
  }else if(op.kind==='delete'||op.kind==='restore')data={deleted:op.kind==='delete'}
  else{data=op.data as MemoData;if(JSON.stringify(data.schedule)!==JSON.stringify(before.schedule)||JSON.stringify(data.recurrence)!==JSON.stringify(before.recurrence)||JSON.stringify(data.reminders)!==JSON.stringify(before.reminders))data={...data,current_occurrence_at:undefined,recipient_occurrence:undefined,auto_archive_suppressed:false,archived_occurrences:(before.archived_occurrences??[]).filter(e=>e.archived_at)}}
  if(op.kind==='update'&&(data.reminders?.length??0)>1&&before.reminders?.length===1){const history=[...(before.reminder_occurrences??[])];for(const slot of legacyReminderHistory(before))if(!history.some(existing=>occurrenceAt(existing.occurrence_at)===slot.occurrence_at))history.push(slot);data={...data,reminder_occurrences:history}}
  if(op.kind==='update'&&(op.data as MemoData).checklist_items!==undefined){const checklist=copyChecklist(before.checklist);checklist.items=(op.data as MemoData).checklist_items!.map(item=>({...item}));for(const entry of Object.values(checklist.states))if(!entry.items_snapshot)entry.checked_ids=entry.checked_ids.filter(id=>checklist.items.some(item=>item.id===id));data={...data,checklist}}
  if((op.kind==='complete'||op.kind==='archive')&&(data.archived||data.reminder_occurrences?.some(slot=>slot.archived_at&&!before.reminder_occurrences?.some(old=>old.occurrence_at===slot.occurrence_at&&old.archived_at)))){const checklist=copyChecklist(before.checklist),input=op.data as {occurrence_at?:string;occurrence_date?:string},key=input.occurrence_at?occurrenceAt(input.occurrence_at):data.reminder_occurrences?.find(slot=>slot.archived_at&&!before.reminder_occurrences?.some(old=>old.occurrence_at===slot.occurrence_at&&old.archived_at))?.occurrence_at??legacyChecklistKey(before,input.occurrence_date),entry=checklist.states[key]??{checked_ids:[]};entry.items_snapshot??=checklist.items.map(item=>({...item}));checklist.states[key]=entry;data={...data,checklist}}
  next={...before,...data,updated_by:userId,version:before.version+1,updated_at:timestamp}
 }
 if(op.kind==='create')next.checklist={items:(next.checklist_items??[]).map(item=>({...item})),states:{}}
 if(next.recurrence&&next.current_occurrence_at===undefined){const cached=Object.values(p.calendar??{}).flatMap(cache=>cache.occurrences.filter(row=>row.memo_id===next.id));next.current_occurrence_at=currentOccurrenceAt(next,Date.parse(timestamp),cached,timestamp)}
 if(op.kind==='complete'&&(op.data as {message_id?:string}).message_id)p.messages=p.messages?.filter(message=>message.id!==(op.data as {message_id?:string}).message_id)
 if((op.kind==='create'||op.kind==='update')&&(op.data as MemoData).checklist_checks?.length){const data=op.data as MemoData,checklist=copyChecklist(next.checklist),key=data.checklist_occurrence_at??(completionScope(next)==='occurrence'?next.current_occurrence_at:null)??'whole',entry=checklist.states[key]??{checked_ids:[]},checked=new Set(entry.checked_ids);for(const check of data.checklist_checks!){if(check.checked)checked.add(check.item_id);else checked.delete(check.item_id)}entry.checked_ids=checklist.items.filter(item=>checked.has(item.id)).map(item=>item.id);checklist.states[key]=entry;next.checklist=checklist}
 if(index<0)p.local.push(next);else p.local[index]=next
}
export function projectMemos(p:MemoPartition):void{
 const prior=p.local,oldCategories=p.local_categories
 p.local=p.snapshot.map(m=>({...m,checklist:copyChecklist(m.checklist),attachments:m.attachments.map(a=>({...a})),reminders:m.reminders?.map(reminder=>({...reminder,recipient_ids:[...reminder.recipient_ids]})),recurrence:m.recurrence?{...m.recurrence,...(m.recurrence.weekdays?{weekdays:[...m.recurrence.weekdays]}:{}),...(m.recurrence.month_days?{month_days:[...m.recurrence.month_days]}:{})}:null,reminder_occurrences:m.reminder_occurrences?.map(slot=>({...slot})),archived_occurrences:m.archived_occurrences?.map(entry=>({...entry,schedule:entry.schedule?{...entry.schedule}:undefined}))}));p.local_categories=p.categories.filter(c=>!c.deleted).map(c=>({...c}));p.local_focus=p.focus?{...p.focus,targets:p.focus.targets.map(t=>({...t}))}:undefined;p.local_category_order=p.category_order?{...p.category_order,category_ids:[...p.category_order.category_ids]}:undefined;p.local_deletion_requests=(p.deletion_requests??[]).map(r=>({...r}))
 const blocked=new Set<string>()
 for(const pending of p.queue){const op=pending.operation;if(pending.frozen||pending.restore_review){blocked.add(op.entity_id);continue}if(blocked.has(op.entity_id))continue;try{pending.local_at??=prior.find(m=>m.id===op.entity_id)?.updated_at??new Date().toISOString();applyMemoOperation(p,op,pending.source.user_id,pending.local_at)}catch{const previous=prior.find(m=>m.id===op.entity_id);if(previous)p.local=p.local.filter(m=>m.id!==previous.id).concat(previous);const category=oldCategories.find(c=>c.id===op.entity_id);if(category&&!p.local_categories.some(c=>c.id===category.id))p.local_categories.push(category);blocked.add(op.entity_id)}}
}
export function memoPendingSummary(partitions:MemoPartition[]){let active=0,frozen=0;for(const p of partitions)for(const item of [...p.queue,...p.blobs.filter(b=>b.pending)])item.frozen?frozen++:active++;return{active,frozen}}
export function reconcileMemos(partitions:MemoPartition[],account:Account,_restored:boolean,previous?:AccountContext){
 for(const p of partitions){
  if(sourceValid(account,p.source))continue
  const changedRestore=p.source.restore_id!==account.restore_id
  const before=p.source.scope==='shared'?previous?.families.find(f=>f.id===p.source.family_id):undefined
  const after=p.source.scope==='shared'?account.context?.families.find(f=>f.id===p.source.family_id):undefined
  const currentRelationChanged=previous?.restore_id===account.restore_id&&!!before&&(!after||before.relation_epoch!==after.relation_epoch)
  const relation=p.source.scope==='private'||!!after&&(changedRestore||after.relation_epoch===p.source.relation_epoch)
  for(const item of [...p.queue,...p.blobs.filter(b=>b.pending)]){
   if(!relation||!changedRestore||currentRelationChanged||item.frozen){item.frozen=true;item.error='原家庭访问已失效；本机备忘与附件已冻结，不会投向其他范围。'}
   else{item.restore_review=true;item.error='恢复域已变化，请逐项核对本机备忘，尚未自动重放。'}
  }
  p.snapshot=[];p.categories=[];p.local=[];p.local_categories=[];p.attachments=[];p.users=[];p.blobs=p.blobs.filter(b=>b.pending);p.focus=undefined;p.local_focus=undefined;p.category_order=undefined;p.local_category_order=undefined;p.deletion_requests=[];p.local_deletion_requests=[];p.messages=[];p.calendar={}
 }
}
export function memoProjection(partitions:MemoPartition[],source:Source){return partitions.find(p=>sameSource(p.source,source))??newMemoPartition(source)}
