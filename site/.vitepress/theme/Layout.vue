<script setup lang="ts">
import DefaultTheme from 'vitepress/theme'
import { onMounted, ref } from 'vue'

const authBase = (import.meta.env.VITE_YZ_AUTH as string | undefined) || ''
const name = ref('')
const loading = ref(false)

function readToken(): string {
  const params = new URLSearchParams(location.search)
  const token = params.get('token')
  if (!token) return localStorage.getItem('yz_token') || ''
  localStorage.setItem('yz_token', token)
  if (params.get('name')) localStorage.setItem('yz_name', params.get('name'))
  params.delete('token'); params.delete('name'); params.delete('qq')
  const q = params.toString()
  history.replaceState(null, '', location.pathname + (q ? '?' + q : '') + location.hash)
  return token
}

function readIdentity() {
  // 只显示回调带回来的名字，不请求 HTTP 接口，避免 HTTPS 页面被混合内容拦截。
  const saved = localStorage.getItem('yz_name') || ''
  if (saved) name.value = saved
}

function login() {
  if (!authBase) return
  const next = location.origin + location.pathname
  location.href = authBase + '/oauth/start?next=' + encodeURIComponent(next)
}

function logout() {
  localStorage.removeItem('yz_token')
  localStorage.removeItem('yz_name')
  name.value = ''
}

onMounted(() => {
  loading.value = true
  readToken()
  readIdentity()
  loading.value = false
})
</script>

<template>
  <DefaultTheme.Layout>
    <template #nav-bar-content-after>
      <div v-if="authBase" class="yz-auth">
        <button v-if="!name && !loading" class="yz-auth-btn" @click="login">登录</button>
        <template v-else-if="name">
          <span class="yz-auth-name">{{ name }}</span>
          <button class="yz-auth-btn" @click="logout">退出</button>
        </template>
      </div>
    </template>
  </DefaultTheme.Layout>
</template>

<style>
.yz-auth { display: flex; align-items: center; gap: 8px; margin-left: 12px; }
.yz-auth-btn {
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg-soft);
  color: var(--vp-c-text-1);
  border-radius: 8px;
  padding: 4px 10px;
  font-size: 13px;
  cursor: pointer;
}
.yz-auth-btn:hover { border-color: var(--vp-c-brand-1); }
.yz-auth-name { font-size: 13px; color: var(--vp-c-text-2); }
</style>
