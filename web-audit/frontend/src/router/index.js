import { createRouter, createWebHistory } from 'vue-router';
import TaskView from '../views/TaskView.vue';
export default createRouter({
    history: createWebHistory(),
    routes: [
        { path: '/', redirect: '/student' },
        { path: '/student', component: TaskView, props: { role: 'student' } },
        { path: '/leader', component: TaskView, props: { role: 'leader' } },
        { path: '/counselor', component: TaskView, props: { role: 'counselor' } },
    ],
});
