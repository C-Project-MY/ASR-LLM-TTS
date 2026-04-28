<template>
  <div id="app-container" :class="{ dark: chatStore.isDarkMode }">
    <router-view />
  </div>
</template>

<script setup lang="ts">
import { useChatStore } from '@/stores/chat'

const chatStore = useChatStore()
</script>

<style>
html, body, #app, #app-container {
  margin: 0;
  padding: 0;
  height: 100%;
  width: 100%;
}
</style>
