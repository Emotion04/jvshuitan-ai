<script setup>
import { computed } from 'vue'
import { NButton, NCard, NTag } from 'naive-ui'
import { buildCandidateInputSchema, formatStructuredJson, isNonEmptyObject } from '../../../utils/chat'

const props = defineProps({
  promptText: {
    type: String,
    default: '',
  },
  originalQuery: {
    type: String,
    default: '',
  },
  candidates: {
    type: Array,
    default: () => [],
  },
})

const emit = defineEmits(['select-api'])

const normalizedCandidates = computed(() => props.candidates.map((item, index) => ({
  ...item,
  displayRank: item.is_recommended ? '优先推荐' : `候选 ${item.rank || index + 1}`,
  reasonTags: Array.isArray(item.reason_tags) ? item.reason_tags : [],
  requiredParams: Array.isArray(item.required_params) ? item.required_params : [],
  optionalParams: Array.isArray(item.optional_params_sample) ? item.optional_params_sample : [],
  outputFields: Array.isArray(item.output_fields_sample) ? item.output_fields_sample : [],
  standardInputSchema: buildCandidateInputSchema(item),
  inputSchemaText: formatStructuredJson(buildCandidateInputSchema(item)),
})))
</script>

<template>
  <div class="notice-stack api-selection-notice">
    <div class="notice-toolbar">
      <span class="notice-chip api-selection-chip">候选接口</span>
      <span class="notice-toolbar-meta">共 {{ normalizedCandidates.length }} 个候选</span>
    </div>
    <div v-if="promptText" class="summary-note">{{ promptText }}</div>
    <div v-if="originalQuery" class="api-choice-query notice-query-panel">原始问题：{{ originalQuery }}</div>
    <div class="api-choice-list">
      <NCard v-for="(item, index) in normalizedCandidates" :key="`${item.api_path}-${index}`" class="notice-card api-choice-card" :class="{ 'is-recommended': item.is_recommended }" :bordered="false">
        <div class="api-choice-main">
          <div class="api-choice-top">
            <div class="api-choice-title">
              <div :class="['api-choice-rank', { 'is-recommended': item.is_recommended }]">
                {{ item.displayRank }}
              </div>
              <div class="api-choice-api">{{ item.api_path || '未命名接口' }}</div>
            </div>
            <div class="api-choice-badges">
              <NTag v-if="item.action_label" class="candidate-badge" size="small" round>{{ item.action_label }}</NTag>
              <NTag v-if="typeof item.score === 'number' && item.score > 0" class="candidate-badge candidate-badge-info" size="small" round type="info">匹配分 {{ item.score }}</NTag>
            </div>
          </div>

          <div class="api-choice-meta">{{ item.description || item.name || '未命名接口' }}</div>
          <div v-if="item.recommendation_reason" class="api-choice-meta">{{ item.recommendation_reason }}</div>

          <div class="api-choice-details">
            <div v-if="item.reasonTags.length">
              <div class="api-choice-label">推荐依据</div>
              <div class="api-choice-tags">
                <span v-for="tag in item.reasonTags" :key="tag" class="api-choice-tag">{{ tag }}</span>
              </div>
            </div>
            <div class="api-choice-meta">必填参数：{{ item.requiredParams.length ? item.requiredParams.join('、') : '无' }}</div>
            <div v-if="item.optionalParams.length" class="api-choice-meta">常用筛选：{{ item.optionalParams.join('、') }}</div>
            <div v-if="item.outputFields.length" class="api-choice-meta">常见返回：{{ item.outputFields.join('、') }}</div>
            <div v-if="item.selection_hint" class="api-choice-tip">{{ item.selection_hint }}</div>
            <div v-if="isNonEmptyObject(item.standardInputSchema)" class="api-choice-meta">
              标准入参：{{ (item.standardInputSchema.required || []).length || 0 }} 个必填，{{ Object.keys(item.standardInputSchema.properties || {}).length || 0 }} 个字段
            </div>
            <details v-if="item.inputSchemaText" class="schema-viewer">
              <summary>标准入参 schema</summary>
              <pre class="meta-pre">{{ item.inputSchemaText }}</pre>
            </details>
          </div>
        </div>

        <div class="api-choice-actions">
          <NButton class="notice-action-btn primary" type="primary" @click="emit('select-api', { ...item, originalQuery })">选择这个接口</NButton>
        </div>
      </NCard>
    </div>
  </div>
</template>
