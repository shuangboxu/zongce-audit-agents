<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

const links = [
  { path: '/student', label: '表1 → 表2', description: '学生表格检查与转换' },
  { path: '/student/fill', label: '填写助手', description: '本地填写综测材料' },
  { path: '/leader', label: '表2合并', description: '班级成绩表汇总' },
  { path: '/leader/audit', label: '本地审核', description: '班长流水审核工作区' },
  { path: '/counselor/audit', label: '辅导员审核', description: '多班级逐项审核工作区' },
  { path: '/counselor', label: '多班表2合并', description: '辅导员成绩表汇总' },
]

const route = useRoute()
const menuOpen = ref(false)
const menuButton = ref<HTMLButtonElement | null>(null)
const navigation = ref<HTMLElement | null>(null)

function isActive(path: string): boolean {
  if (path === '/student' || path === '/leader' || path === '/counselor') return route.path === path
  return route.path === path || route.path.startsWith(`${path}/`)
}

async function toggleMenu() {
  menuOpen.value = !menuOpen.value
  if (menuOpen.value) {
    await nextTick()
    navigation.value?.focus()
  }
}

function closeMenu(restoreFocus = false) {
  if (!menuOpen.value) return
  menuOpen.value = false
  if (restoreFocus) void nextTick(() => menuButton.value?.focus())
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && menuOpen.value) closeMenu(true)
}

watch(() => route.fullPath, () => closeMenu())
onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <button ref="menuButton" class="app-menu-button" :class="{ open: menuOpen }" type="button" aria-label="功能菜单" aria-controls="app-navigation" :aria-expanded="menuOpen" @click="toggleMenu"><span></span><span></span><span></span></button>
  <Transition name="app-nav">
    <div v-if="menuOpen" class="app-navigation-backdrop" @click.self="closeMenu(true)">
      <aside id="app-navigation" ref="navigation" class="app-navigation" role="dialog" aria-modal="true" aria-label="功能菜单" tabindex="-1">
        <header><RouterLink to="/student" @click="closeMenu()">综测表格工具</RouterLink><span>选择需要使用的功能</span></header>
        <nav class="app-side-nav" aria-label="任务入口">
          <RouterLink v-for="link in links" :key="link.path" :to="link.path" :class="{ active: isActive(link.path) }" @click="closeMenu()"><strong>{{ link.label }}</strong><span>{{ link.description }}</span></RouterLink>
        </nav>
        <footer><span>所有审核与填写操作均在对应工作区内完成。</span></footer>
      </aside>
    </div>
  </Transition>
  <main><slot /></main>
  <footer>如果这个工具为你节约了时间，欢迎到 <a href="https://github.com/shuangboxu/zongce-audit-agents" target="_blank" rel="noreferrer">GitHub 点亮一颗 Star</a>。</footer>
</template>
