import { toPng } from 'html-to-image'
import * as XLSX from 'xlsx'

export function buildExportFilename(prefix, ext) {
  const now = new Date()
  const pad = (value) => String(value).padStart(2, '0')
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
  return `${prefix}_${stamp}.${ext}`
}

export function downloadTextFile(content, filename, mimeType = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}

function normalizeCellValue(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value, null, 2)
    } catch {
      return String(value)
    }
  }
  return value
}

export function exportRowsToXlsx(headers, rows, scopeLabel = 'data', columnKeys) {
  const lookupKeys = Array.isArray(columnKeys) && columnKeys.length === headers.length ? columnKeys : headers
  const tableRows = (Array.isArray(rows) ? rows : []).map((row, index) => {
    const mapped = { 序号: index + 1 }
    headers.forEach((header, idx) => {
      mapped[header] = normalizeCellValue(row?.[lookupKeys[idx]])
    })
    return mapped
  })

  const worksheet = XLSX.utils.json_to_sheet(tableRows, {
    header: ['序号', ...headers],
  })
  const workbook = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(workbook, worksheet, '结果数据')
  XLSX.writeFile(workbook, buildExportFilename(scopeLabel, 'xlsx'))
}

function buildExportTableDom(headers, rows, columnKeys) {
  const lookupKeys = Array.isArray(columnKeys) && columnKeys.length === headers.length ? columnKeys : headers
  const container = document.createElement('div')
  container.style.position = 'absolute'
  container.style.left = '0'
  container.style.top = '0'
  container.style.width = '1200px'
  container.style.background = '#ffffff'
  container.style.padding = '24px'
  container.style.zIndex = '99999'
  container.style.opacity = '1'

  const wrap = document.createElement('div')
  wrap.style.background = '#ffffff'
  wrap.style.overflow = 'visible'
  wrap.style.maxHeight = 'none'
  wrap.style.height = 'auto'
  wrap.style.borderRadius = '14px'
  wrap.style.border = '1px solid rgba(148, 163, 184, 0.18)'
  wrap.style.boxShadow = '0 18px 60px rgba(15, 23, 42, 0.14)'

  const table = document.createElement('table')
  table.style.width = '100%'
  table.style.borderCollapse = 'separate'
  table.style.borderSpacing = '0'
  table.style.fontSize = '13px'
  table.style.lineHeight = '1.65'
  table.style.color = '#0f172a'

  const thead = document.createElement('thead')
  const headRow = document.createElement('tr')
  const noTh = document.createElement('th')
  noTh.textContent = '#'
  noTh.style.padding = '12px 16px'
  noTh.style.background = '#f8fafc'
  noTh.style.borderBottom = '1px solid rgba(226, 232, 240, 0.76)'
  noTh.style.textAlign = 'left'
  headRow.appendChild(noTh)
  headers.forEach((header) => {
    const th = document.createElement('th')
    th.textContent = header
    th.style.padding = '12px 16px'
    th.style.background = '#f8fafc'
    th.style.borderBottom = '1px solid rgba(226, 232, 240, 0.76)'
    th.style.textAlign = 'left'
    headRow.appendChild(th)
  })
  thead.appendChild(headRow)
  table.appendChild(thead)

  const tbody = document.createElement('tbody')
  rows.forEach((row, index) => {
    const tr = document.createElement('tr')
    const noTd = document.createElement('td')
    noTd.textContent = String(index + 1)
    noTd.style.padding = '12px 16px'
    noTd.style.borderBottom = '1px solid rgba(226, 232, 240, 0.76)'
    noTd.style.verticalAlign = 'top'
    tr.appendChild(noTd)

    headers.forEach((header, idx) => {
      const td = document.createElement('td')
      td.textContent = String(row?.[lookupKeys[idx]] || '')
      td.style.padding = '12px 16px'
      td.style.borderBottom = '1px solid rgba(226, 232, 240, 0.76)'
      td.style.verticalAlign = 'top'
      tr.appendChild(td)
    })
    tbody.appendChild(tr)
  })
  table.appendChild(tbody)
  wrap.appendChild(table)
  container.appendChild(wrap)
  document.body.appendChild(container)
  return container
}

export async function exportElementToImage(element, scopeLabel = 'table') {
  const dataUrl = await toPng(element, {
    backgroundColor: '#ffffff',
    pixelRatio: 2,
    cacheBust: true,
  })
  const anchor = document.createElement('a')
  anchor.href = dataUrl
  anchor.download = buildExportFilename(scopeLabel, 'png')
  anchor.click()
}

export async function exportTableRowsToImage(headers, rows, scopeLabel = 'table', columnKeys) {
  const exportDom = buildExportTableDom(headers, rows, columnKeys)
  // 强制浏览器完成布局和绘制
  exportDom.offsetHeight
  await new Promise(r => requestAnimationFrame(r))
  await new Promise(r => setTimeout(r, 200))
  try {
    await exportElementToImage(exportDom, scopeLabel)
  } finally {
    exportDom.remove()
  }
}
