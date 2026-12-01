import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import BanklinePhotoGroupView from '@/views/BanklinePhotoGroupView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    {
      path: '/bankline-photo-group',
      name: 'bankline-photo-group',
      component: BanklinePhotoGroupView,
      alias: '/bankline_photo_group',
    },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
