import { defineConfig } from 'vitepress'

export default defineConfig({
  lang: 'zh-CN',
  title: '一中帮',
  description: '一中帮是城固一中成绩分析系统的只读 Android 客户端：粘贴链接，自动汇总班级总览、九科对比与答题卡。',
  outDir: '../docs',
  cleanUrls: false,
  lastUpdated: false,
  head: [
    ['link', { rel: 'icon', href: '/icon.png' }],
    ['meta', { property: 'og:image', content: 'https://bang.youzix.top/icon.png' }],
  ],
  themeConfig: {
    logo: '/icon.png',
    siteTitle: '一中帮',
    nav: [
      { text: '特性', link: '/#features' },
      { text: '下载', link: '/#download' },
      { text: '更新', link: '/#changelog' },
      { text: '关于', link: '/#about' },
    ],
    socialLinks: [
      { icon: 'github', link: 'https://github.com/Youzix-Star/yizhong-bang' },
    ],
    footer: {
      message: '只读访问 · 不保存账号 · 开源免费',
      copyright: '邦邦咔邦 · 与城固一中及任何学校系统没有隶属或合作关系',
    },
    outline: false,
  },
})
