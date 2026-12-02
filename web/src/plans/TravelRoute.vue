<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import MemoMarkdown from '../memos/MemoMarkdown.vue'
import { travelStops, placeMap, travelDayLabel, type TravelBrief } from './travel'
type Day={id:string;title:string;body_markdown?:string}
const props=defineProps<{days:Day[];brief:TravelBrief;initialDay?:string;editableIds?:string[];aiIds?:string[]}>()
defineEmits<{edit:[id:string];revise:[id:string]}>()
const chosen=ref(props.initialDay??'')
const day=computed(()=>props.days.find(value=>value.id===chosen.value)??props.days[0])
watch(()=>props.initialDay,id=>{if(id)chosen.value=id})
const stops=computed(()=>travelStops(day.value?.body_markdown??''))
watch(()=>props.days.map(value=>value.id), ids=>{if(!ids.includes(chosen.value))chosen.value=ids[0]??''},{immediate:true})
</script>
<template>
 <section v-if="day" class="wp-section travel-route" aria-label="逐日行程">
  <h3>逐日行程</h3><p v-if="brief.destination||brief.days||brief.preferences" class="wp-muted">{{ [brief.destination,brief.days,brief.preferences].filter(Boolean).join(' · ') }}</p>
  <div class="travel-days" aria-label="选择行程日期"><button v-for="item in days" :key="item.id" type="button" :aria-pressed="day.id===item.id" @click="chosen=item.id">{{ travelDayLabel(item.title) || item.title }}</button></div>
  <h4>{{ day.title }}</h4><p v-if="brief.bookings" class="wp-note">已订与固定安排 · {{ brief.bookings }}</p>
  <ol v-if="stops.length" class="travel-stops"><li v-for="(stop,index) in stops" :key="index">
   <small>{{ stop.time }}</small><div><strong>{{ stop.place }}</strong><p>{{ stop.activity }}</p><p v-if="stop.transit" class="wp-muted">{{ stop.transit }}</p>
   <a :href="placeMap(brief.destination,stop.place)" target="_blank" rel="noopener noreferrer">地图查地点 ↗</a></div>
  </li></ol>
  <MemoMarkdown v-else-if="day.body_markdown" :markdown="day.body_markdown"/>
  <p class="wp-muted">建议时段。出发前核对开放时间、预约、票价与实际路程。</p>
  <div v-if="editableIds?.includes(day.id) || aiIds?.includes(day.id) || $slots['day-actions']" class="travel-day-actions">
   <button v-if="editableIds?.includes(day.id)" type="button" class="wp-link travel-day-adjust" @click="$emit('edit',day.id)">调整这一天</button>
   <button v-if="aiIds?.includes(day.id)" type="button" class="wp-link" @click="$emit('revise',day.id)">让 AI 只调整这一天</button>
   <slot name="day-actions" :day="day"/>
  </div>
 </section>
</template>
