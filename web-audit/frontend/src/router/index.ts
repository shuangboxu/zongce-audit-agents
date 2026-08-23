import { createRouter, createWebHistory } from 'vue-router'
import TaskView from '../views/TaskView.vue'
import FillAssistantView from '../views/FillAssistantView.vue'
import LeaderAuditView from '../views/LeaderAuditView.vue'
import AuditClassOverviewView from '../views/audit/AuditClassOverviewView.vue'
import AuditRecordPageView from '../views/audit/AuditRecordPageView.vue'
import AuditStudentOverviewView from '../views/audit/AuditStudentOverviewView.vue'

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/student' },
    { path: '/student', component: TaskView, props: { role: 'student' } },
    { path: '/student/fill', component: FillAssistantView },
    { path: '/leader', component: TaskView, props: { role: 'leader' } },
    {
      path: '/leader/audit', component: LeaderAuditView,
      children: [
        { path: '', name: 'leader-audit-overview', component: AuditClassOverviewView },
        { path: 'student/:studentKey', name: 'leader-audit-student', component: AuditStudentOverviewView },
        { path: 'student/:studentKey/review/:targetId', name: 'leader-audit-review', component: AuditRecordPageView },
      ],
    },
    { path: '/counselor', component: TaskView, props: { role: 'counselor' } },
  ],
})
