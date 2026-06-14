import { createRouter, createWebHistory } from 'vue-router'
import ChatWorkspace from '../views/ChatWorkspace.vue'
import AdminDashboard from '../views/AdminDashboard.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'chat-workspace',
      component: ChatWorkspace,
    },
    {
      path: '/admin',
      name: 'admin-dashboard',
      component: AdminDashboard,
    },
  ],
})

export default router
