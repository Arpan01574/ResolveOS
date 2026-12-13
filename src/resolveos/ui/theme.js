const root = document.documentElement
const system = matchMedia('(prefers-color-scheme: dark)')
function paint(mode) {
  root.dataset.theme = mode === 'system' ? (system.matches ? 'dark' : 'light') : mode
  root.dataset.preference = mode
}
paint(localStorage.getItem('appearance') || 'light')
system.onchange = () => { if (root.dataset.preference === 'system') paint('system') }
function appearance(mode) {
  localStorage.setItem('appearance', mode)
  paint(mode)
}
function navToggle() {
  root.classList.toggle(matchMedia('(max-width: 900px)').matches ? 'drawer' : 'compact')
}
addEventListener('keydown', e => {
  if (e.key === 'Escape') root.classList.remove('drawer')
})
addEventListener('pageshow', e => { if(e.persisted) location.reload() })
addEventListener('pagehide', () => { document.body.style.visibility = 'hidden' })
addEventListener('storage', e => {
  if(e.key === 'session-change') location.replace('/')
  if(e.key === 'appearance') paint(e.newValue || 'light')
})
