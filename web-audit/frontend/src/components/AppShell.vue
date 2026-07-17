<script setup lang="ts">
const links = [{ path: '/student', label: '学生' }, { path: '/leader', label: '班长' }, { path: '/counselor', label: '辅导员' }]
</script>

<template>
  <header class="app-header"><RouterLink class="brand" to="/student">综测表格工具</RouterLink><nav aria-label="任务入口"><RouterLink v-for="link in links" :key="link.path" :to="link.path">{{ link.label }}</RouterLink></nav></header>
  <main><slot /></main>
  <footer>如果这个工具为你节约了时间，欢迎到 <a href="https://github.com/shuangboxu/zongce-audit-agents" target="_blank" rel="noreferrer">GitHub 点亮一颗 Star</a>。</footer>
</template>
