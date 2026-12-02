<script setup lang="ts">
import { nextTick, ref } from 'vue'

const props = defineProps<{
  name: string
  writable: boolean
  saving: boolean
  editing: boolean
  save: (name: string) => Promise<boolean>
}>()
const emit = defineEmits<{ edit: []; close: [] }>()
const draft = ref('')
const trigger = ref<HTMLButtonElement>()
const input = ref<HTMLInputElement>()

async function start() {
  if (!props.writable || props.saving) return
  draft.value = props.name
  emit('edit')
  await nextTick()
  input.value?.focus()
  input.value?.select()
}

async function close() {
  emit('close')
  await nextTick()
  trigger.value?.focus()
}

async function submit() {
  const name = draft.value.trim()
  if (!props.writable || props.saving || !name) return
  if (name === props.name || await props.save(name)) await close()
  else input.value?.focus()
}
</script>

<template>
  <form v-if="editing" class="shopping-name-edit" @submit.prevent="submit" @keydown.esc.stop.prevent="!saving && close()">
    <input ref="input" v-model="draft" type="text" maxlength="120" aria-label="物品名称" :readonly="!writable || saving">
    <button type="submit" class="text-button" :disabled="!writable || saving || !draft.trim()">保存</button>
    <button type="button" class="text-button" :disabled="saving" @click="close">取消</button>
  </form>
  <button v-else ref="trigger" type="button" class="shopping-name-button" :title="name"
    :aria-label="'编辑：' + name" :disabled="!writable || saving" @click="start">{{ name }}</button>
</template>

<style scoped>
.shopping-name-edit { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: center; gap: 4px; flex: 1; min-width: 0; }
.shopping-name-edit input { min-width: 0; width: 100%; min-height: 44px; margin: 0; padding: 4px 8px; font-size: 16px; }
.shopping-name-edit button { min-height: 44px; padding-inline: 4px; white-space: nowrap; font-size: 13px; }
.shopping-name-button {
  flex: 1; min-width: 0; min-height: 44px; margin: 0; padding: 0; text-align: start;
  border: 0; background: transparent; color: inherit; overflow-wrap: anywhere; font-size: 14px; line-height: 1.35;
}
.shopping-name-button:not(:disabled):hover { text-decoration: underline; }
</style>
