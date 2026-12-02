import { isReminderRecipient, occurrenceAt, rotationAt, rotationOwner } from './reminderSlots'
import type { MemoPartition } from './domain'
import type { MemoOccurrence } from './calendarCache'
import type { MemoRecordView, ScheduleView } from './types'

/** Calendar rows are reminders; storage kind remains an implementation detail. */
export function reminderCalendarViews(partition:MemoPartition|undefined,records:MemoRecordView[]):ScheduleView[]{
 if(!partition)return[]
 return records.filter(record=>(!record.archived||record.completed&&record.recurrence)&&!record.occurrence_key).flatMap(record=>{
  const raw=partition.local.find(item=>item.id===record.id)
  if(!raw?.reminders?.length)return[]
  const hasRotation=Boolean(raw.rotation||raw.past_rotations)
  if((hasRotation||raw.rotation_first_id)&&record.pending)return[]
  if(raw.rotation_first_id&&!raw.rotation)return[]
  const matching=hasRotation?raw.reminders:raw.reminders.filter(rule=>isReminderRecipient(rule,partition.source.user_id))
  if(!matching.length)return[]
  const ruleIds=new Set(matching.map(rule=>rule.id))
  const pending=partition.queue.filter(q=>q.operation.entity_type==='memo'&&q.operation.entity_id===record.id)
  const version=pending.length&&pending.every(q=>['complete','archive'].includes(q.operation.kind))?partition.snapshot.find(item=>item.id===record.id)?.version??record.version:record.version
  const months=Object.entries(partition.calendar??{}).filter(([,cache])=>cache.versions[record.id]===version)
  let occurrences=months.flatMap(([,cache])=>cache.occurrences.filter(item=>item.memo_id===record.id&&item.record_version===version))
  if(record.completed)occurrences=occurrences.filter(item=>item.date>new Date(Date.parse(raw.completed_at??raw.updated_at)+8*3600000).toISOString().slice(0,10))
  // Nonrepeating reminders also work before the first online calendar fetch.
  if(!record.recurrence){occurrences=matching.flatMap(reminder=>{
   const instant=reminder.mode==='absolute'?Date.parse(reminder.at??''):raw.schedule?Date.parse(`${raw.schedule.start_date}T${raw.schedule.start_time??'00:00'}:00+08:00`)-reminder.offset_minutes*60000:NaN
   if(!Number.isFinite(instant))return[]
   const local=new Date(instant+8*3600000).toISOString(),day=local.slice(0,10)
   return[{memo_id:record.id,record_version:record.version,date:day,start_date:day,end_date:null,start_time:local.slice(11,16),end_time:null,reminder_id:reminder.id,occurrence_date:raw.schedule?.start_date??day,occurrence_at:occurrenceAt(new Date(instant).toISOString())} satisfies MemoOccurrence]
  })}
  occurrences=occurrences.filter(item=>(raw.reminders!.length>1||!raw.archived_occurrences?.some(entry=>entry.start_date===(item.occurrence_date??item.start_date)&&entry.archived_at)))
  occurrences=occurrences.filter(item=>!raw.reminder_occurrences?.some(slot=>slot.archived_at&&occurrenceAt(slot.occurrence_at)===occurrenceAt(item.occurrence_at??`${item.date}T${item.start_time??'00:00'}:00+08:00`)))
  occurrences=occurrences.filter(item=>item.reminder_ids
   ?item.reminder_ids.some(id=>ruleIds.has(id))
   :item.reminder_id?ruleIds.has(item.reminder_id):matching.length===raw.reminders!.length)
  occurrences=[...new Map(occurrences.map(item=>[item.occurrence_at??`${item.date}T${item.start_time}`,item])).values()]
  if(hasRotation)occurrences=occurrences.filter(item=>{
   const period=rotationAt(raw,item.occurrence_at)
   if(!period){
    const ids=item.reminder_ids??[item.reminder_id]
    return raw.reminders!.some(rule=>ids.includes(rule.id)&&isReminderRecipient(rule,partition.source.user_id))
   }
   return rotationOwner(period,item.occurrence_at)===partition.source.user_id
  })
  occurrences=occurrences.filter(item=>!item.occurrence_at||!raw.excluded_occurrences?.includes(item.occurrence_at))
  if(hasRotation)occurrences=occurrences.map(item=>{
   if(!rotationAt(raw,item.occurrence_at))return item
   const delay=raw.snoozed_occurrences?.find(slot=>slot.occurrence_at===item.occurrence_at)
   if(!delay)return item
   const effective=occurrenceAt(delay.delivery_at)
   return {...item,date:effective.slice(0,10),start_date:effective.slice(0,10),start_time:effective.slice(11,16)}
  })
  const first=occurrences[0]
  return[{...record,archived:false,completed:false,kind:'schedule' as const,start_date:first?.start_date??'',end_date:null,start_time:first?.start_time??null,end_time:null,occurrences,occurrence_months:months.map(([month])=>month),calendar_projection:true}]
 })
}
