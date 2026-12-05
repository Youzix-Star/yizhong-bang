import { defineConfig } from 'vitepress'

export default defineConfig({
  title: '一中帮',
  description: '城固一中成绩分析系统的只读客户端使用文档',
  lang: 'zh-CN',
  outDir: '../docs',
  lastUpdated: true,
  head: [
    ['link', { rel: 'icon', type: 'image/png', href: '/icon.png' }],
    ['meta', { property: 'og:image', content: 'https://bang.youzix.top/icon.png' }],
  ],
  themeConfig: {
    logo: '/icon.png',
    nav: [
      { text: '首页', link: '/' },
      {
        text: '指南',
        items: [
          { text: '快速开始', link: '/guide/' },
          { text: '下载与安装', link: '/guide/install' },
          { text: '使用说明', link: '/guide/usage' },
          { text: '常见问题', link: '/guide/faq' },
          { text: '更新记录', link: '/guide/changelog' },
        ],
      },
      { text: 'GitHub', link: 'https://github.com/Youzix-Star/yizhong-bang' },
    ],
    sidebar: [
      {
        text: '指南',
        items: [
          { text: '快速开始', link: '/guide/' },
          { text: '下载与安装', link: '/guide/install' },
          { text: '使用说明', link: '/guide/usage' },
          { text: '常见问题', link: '/guide/faq' },
          { text: '更新记录', link: '/guide/changelog' },
        ],
      },
    ],
    search: { provider: 'local' },
    socialLinks: [
      { icon: 'github', link: 'https://github.com/Youzix-Star/yizhong-bang' },
    ],
    footer: {
      message: '只读访问 · 不保存账号 · 开源免费',
      copyright: '邦邦咔邦',
    },
  },
})
