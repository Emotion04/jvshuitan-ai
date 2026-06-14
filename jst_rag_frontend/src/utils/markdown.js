import DOMPurify from 'dompurify'
import MarkdownIt from 'markdown-it'

const md = new MarkdownIt({
  breaks: true,
  html: false,
  linkify: true,
})

export function renderMarkdown(text) {
  const source = String(text || '').trim()
  if (!source) {
    return '<div class="md-empty">暂无内容</div>'
  }
  return DOMPurify.sanitize(md.render(source))
}
