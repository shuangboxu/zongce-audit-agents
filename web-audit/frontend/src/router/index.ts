import { createRouter, createWebHistory } from 'vue-router'
import TaskView from '../views/TaskView.vue'
import FillAssistantView from '../views/FillAssistantView.vue'
import LeaderAuditView from '../views/LeaderAuditView.vue'
import AuditClassOverviewView from '../views/audit/AuditClassOverviewView.vue'
import AuditRecordPageView from '../views/audit/AuditRecordPageView.vue'
import AuditStudentOverviewView from '../views/audit/AuditStudentOverviewView.vue'
import CounselorAuditView from '../views/CounselorAuditView.vue'
import CounselorClassOverviewView from '../views/counselor/CounselorClassOverviewView.vue'
import CounselorClassDetailView from '../views/counselor/CounselorClassDetailView.vue'
import CounselorStudentView from '../views/counselor/CounselorStudentView.vue'
import CounselorRecordReviewView from '../views/counselor/CounselorRecordReviewView.vue'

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
    {
      path: '/counselor/audit', component: CounselorAuditView,
      children: [
        { path: '', name: 'counselor-audit-overview', component: CounselorClassOverviewView },
        { path: 'class/:classKey', name: 'counselor-audit-class', component: CounselorClassDetailView },
        { path: 'student/:studentKey', name: 'counselor-audit-student', component: CounselorStudentView },
        { path: 'student/:studentKey/review/:recordId', name: 'counselor-audit-review', component: CounselorRecordReviewView },
      ],
    },
  ],
})
