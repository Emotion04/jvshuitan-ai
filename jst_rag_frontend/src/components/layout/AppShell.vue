<script setup>
import { darkTheme, NConfigProvider, NDialogProvider, NMessageProvider } from 'naive-ui'
import { computed } from 'vue'

const prefersDark = computed(() => window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false)

const themeOverrides = {
  common: {
    primaryColor: '#2563eb',
    primaryColorHover: '#1d4ed8',
    primaryColorPressed: '#1e40af',
    borderRadius: '16px',
  },
  Card: {
    borderRadius: '24px',
  },
}
</script>

<template>
  <NConfigProvider :theme="prefersDark ? darkTheme : null" :theme-overrides="themeOverrides">
    <NDialogProvider>
      <NMessageProvider>
        <div class="app-shell">
          <slot />
        </div>
      </NMessageProvider>
    </NDialogProvider>
  </NConfigProvider>
</template>
