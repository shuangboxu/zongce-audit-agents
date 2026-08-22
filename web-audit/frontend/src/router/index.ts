import { createRouter, createWebHistory } from 'vue-router'
import TaskView from '../views/TaskView.vue'
import FillAssistantView from '../views/FillAssistantView.vue'
import LeaderAuditView from '../views/LeaderAuditView.vue'

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/student' },
    { path: '/student', component: TaskView, props: { role: 'student' } },
    { path: '/student/fill', component: FillAssistantView },
    { path: '/leader', component: TaskView, props: { role: 'leader' } },
    { path: '/leader/audit', component: LeaderAuditView },
    { path: '/counselor', component: TaskView, props: { role: 'counselor' } },
  ],
})
