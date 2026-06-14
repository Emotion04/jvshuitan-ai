<script setup>
const props = defineProps({
  modelValue: {
    type: String,
    default: 'auto',
  },
})

const emit = defineEmits(['update:model-value'])

const options = [
  { label: '自动', value: 'auto' },
  { label: 'API调用', value: 'api' },
  { label: '正常聊天', value: 'chat' },
]
</script>

<template>
  <div class="mode-switch" role="tablist" aria-label="对话模式切换">
    <button
      v-for="option in options"
      :key="option.value"
      type="button"
      :class="['mode-btn', { active: props.modelValue === option.value }]"
      :aria-pressed="props.modelValue === option.value"
      @click="emit('update:model-value', option.value)"
    >
      {{ option.label }}
    </button>
  </div>
</template>
