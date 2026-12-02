<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { readTravelBrief, travelFields, writeTravelBrief, type TravelBrief } from './travel'
const MarkdownEditor=defineAsyncComponent(()=>import('../MarkdownEditor.vue'))
const props=defineProps<{modelValue:string;disabled:boolean}>()
const emit=defineEmits<{'update:modelValue':[value:string];'composition-state':[value:boolean]}>()
const parts=computed(()=>readTravelBrief(props.modelValue))
function field(key:keyof TravelBrief, value:string){
  emit('update:modelValue',writeTravelBrief({...parts.value.brief,[key]:value},parts.value.notes))
}
</script>
<template>
 <fieldset class="travel-brief" :disabled="disabled"><legend>出行条件</legend>
  <label v-for="item in travelFields" :key="item.key" class="wp-field">{{ item.label }}
   <input :value="parts.brief[item.key]" :placeholder="item.hint" @input="field(item.key,($event.target as HTMLInputElement).value)">
  </label>
 </fieldset>
 <div class="wp-body-label"><span>其他想法</span><span>Markdown</span></div>
 <MarkdownEditor :model-value="parts.notes" :disabled="disabled" placeholder="写下其他期待或补充说明" @update:model-value="emit('update:modelValue',writeTravelBrief(parts.brief,$event))" @composition-state="emit('composition-state',$event)"/>
</template>
