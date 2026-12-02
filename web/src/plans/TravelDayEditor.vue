<script setup lang="ts">
import { ref } from 'vue'
import { travelStops, type TravelStop } from './travel'
const props=defineProps<{modelValue:string;disabled?:boolean}>()
const emit=defineEmits<{'update:modelValue':[value:string]}>()
const rows=ref(travelStops(props.modelValue))
const structured=rows.value.length>0||!props.modelValue
const labels:Record<keyof TravelStop,string>={time:'时段',place:'地点',activity:'安排',transit:'交通与衔接'}
function update(){emit('update:modelValue',rows.value.map(row=>'- '+Object.values(row).map(value=>value.replaceAll('｜',' / ')).join('｜')).join('\n'))}
function add(){rows.value.push({time:'待定',place:'待定',activity:'',transit:''});update()}
</script>
<template>
 <div v-if="structured" class="travel-edit">
  <fieldset v-for="(row,i) in rows" :key="i" class="travel-brief" :disabled="disabled"><legend>第 {{ i+1 }} 站</legend>
   <label v-for="(label,key) in labels" :key="key" class="wp-field">{{ label }}<input v-model="row[key]" @input="update"></label>
   <button type="button" class="wp-link" @click="rows.splice(i,1);update()">移除此站</button>
  </fieldset>
  <button type="button" class="wp-link" :disabled="disabled" @click="add">＋ 添加一站</button>
 </div>
 <label v-else class="wp-field">当天安排<textarea rows="8" :value="modelValue" :disabled="disabled" @input="emit('update:modelValue',($event.target as HTMLTextAreaElement).value)"></textarea></label>
</template>
