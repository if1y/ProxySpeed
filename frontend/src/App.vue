<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { getSchemas, getStoredAccessPassword, health, parseLink, runTestStream, setStoredAccessPassword, validateConfig, verifyAccess } from './api/client'

type AnyObj = Record<string, any>

const STORAGE_CONFIG = 'proxyspeed.config.v1'
const STORAGE_SETTINGS = 'proxyspeed.settings.v1'

const defaultConfig: AnyObj = {
  name: '',
  protocol: 'vless',
  address: '',
  port: 443,
  settings: { id: '', encryption: 'none', flow: '' },
  streamSettings: {
    network: 'tcp',
    security: 'none',
    tlsSettings: { serverName: '', alpn: [], fingerprint: '', allowInsecure: false },
    realitySettings: { serverName: '', publicKey: '', shortId: '', fingerprint: 'chrome', spiderX: '/' },
    wsSettings: { path: '/', host: '', headers: {} },
    grpcSettings: { serviceName: '', multiMode: false, authority: '' },
    httpupgradeSettings: { path: '/', host: '' },
    xhttpSettings: { path: '/', host: '', mode: '' },
    tcpSettings: { headerType: 'none' }
  },
  mux: { enabled: false, concurrency: 8 }
}

const defaultSettings: AnyObj = {
  connectivityUrl: 'https://cp.cloudflare.com/generate_204',
  downloadUrl: 'http://cachefly.cachefly.net/100mb.test',
  runs: 3,
  timeoutSec: 3600,
  logLevel: 'warning'
}

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v))
}

function mergeDeep(target: any, source: any) {
  for (const k of Object.keys(source || {})) {
    const sv = source[k]
    const tv = target[k]
    if (sv && typeof sv === 'object' && !Array.isArray(sv)) {
      if (!tv || typeof tv !== 'object' || Array.isArray(tv)) target[k] = {}
      mergeDeep(target[k], sv)
    } else {
      target[k] = sv
    }
  }
  return target
}

function loadStored<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return clone(fallback)
    return mergeDeep(clone(fallback), JSON.parse(raw))
  } catch {
    return clone(fallback)
  }
}

const form = reactive<AnyObj>(loadStored(STORAGE_CONFIG, defaultConfig))
const settings = reactive<AnyObj>(loadStored(STORAGE_SETTINGS, defaultSettings))
const draft = reactive<AnyObj>(clone(form))
const schemas = ref<AnyObj | null>(null)
const healthInfo = ref<AnyObj | null>(null)

const showNodeModal = ref(false)
const showSettingsModal = ref(false)
const busy = ref(false)
const controller = ref<AbortController | null>(null)

// web access password
const accessRequired = ref(false)
const accessUnlocked = ref(false)
const accessInput = ref('')
const accessError = ref('')
const checkingAccess = ref(true)

const parseInput = ref('')
const parseMsg = ref<{ type: 'ok' | 'warn' | 'error'; text: string } | null>(null)
const parseWarnings = ref<string[]>([])

const validationMsg = ref<{ ok: boolean; text: string } | null>(null)

const phase = ref<'idle' | 'starting' | 'latency' | 'download' | 'done' | 'error'>('idle')
const phaseText = ref('准备就绪，点击“开始测速”')
const phaseLive = computed(() => busy.value && (phase.value === 'starting' || phase.value === 'latency' || phase.value === 'download'))

const latency = ref<number | null>(null)
const jitter = ref<number | null>(null)
const speedMbps = ref(0)
const speedMbpsPeak = ref(0)
const bytesDone = ref(0)
const totalBytes = ref<number | null>(null)
const elapsedMs = ref(0)
const progressPercent = ref(0)
const result = ref<AnyObj | null>(null)
const errorMsg = ref('')

const gaugePct = computed(() => {
  // map 0-200 Mbps to 0-100 gauge arc
  return Math.max(0, Math.min(100, (speedMbps.value / 200) * 100))
})

const protocolLabel = computed(() => {
  const map: AnyObj = { vmess: 'VMess', vless: 'VLESS', trojan: 'Trojan', shadowsocks: 'Shadowsocks' }
  return map[form.protocol] || form.protocol
})
const networkLabel = computed(() => {
  const label = (schemas.value?.networks || []).find((n: AnyObj) => n.value === form.streamSettings?.network)?.label
  return label || form.streamSettings?.network || '-'
})
const securityLabel = computed(() => {
  const label = (schemas.value?.securities || []).find((s: AnyObj) => s.value === form.streamSettings?.security)?.label
  return label || form.streamSettings?.security || '-'
})
const nodeConfigured = computed(() => !!form.address && (!!form.settings?.id || !!form.settings?.password))

function fmtBytes(n: number | null | undefined): string {
  if (n == null) return '-'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}
function fmtMs(n: number | null | undefined): string {
  if (n == null) return '-'
  return `${Math.round(n)} ms`
}
function pretty(v: any) {
  return JSON.stringify(v, null, 2)
}
function saveConfigAndClose() {
  ensureDraftByProtocol()
  for (const k of Object.keys(form)) delete form[k]
  Object.assign(form, clone(draft))
  localStorage.setItem(STORAGE_CONFIG, JSON.stringify(form))
  showNodeModal.value = false
  validationMsg.value = null
}
function openNodeModal() {
  Object.assign(draft, clone(form))
  parseMsg.value = null
  parseWarnings.value = []
  validationMsg.value = null
  showNodeModal.value = true
}
function saveSettingsAndClose() {
  localStorage.setItem(STORAGE_SETTINGS, JSON.stringify(settings))
  showSettingsModal.value = false
}
function resetAll() {
  localStorage.removeItem(STORAGE_CONFIG)
  localStorage.removeItem(STORAGE_SETTINGS)
  for (const k of Object.keys(form)) delete form[k]
  Object.assign(form, clone(defaultConfig))
  for (const k of Object.keys(settings)) delete settings[k]
  Object.assign(settings, clone(defaultSettings))
  for (const k of Object.keys(draft)) delete draft[k]
  Object.assign(draft, clone(defaultConfig))
  result.value = null
  errorMsg.value = ''
  resetProgress()
}

function ensureByProtocol(target: AnyObj) {
  const p = target.protocol
  if (p === 'vmess') {
    target.settings = { id: target.settings?.id || '', alterId: Number(target.settings?.alterId ?? 0), security: target.settings?.security || 'auto' }
  } else if (p === 'vless') {
    target.settings = { id: target.settings?.id || '', encryption: target.settings?.encryption || 'none', flow: target.settings?.flow || '' }
  } else if (p === 'trojan') {
    target.settings = { password: target.settings?.password || '' }
  } else if (p === 'shadowsocks') {
    target.settings = { method: target.settings?.method || 'aes-128-gcm', password: target.settings?.password || '', uot: !!target.settings?.uot }
  }
  const d = defaultConfig.streamSettings
  target.streamSettings = target.streamSettings || {}
  for (const k of Object.keys(d)) {
    if (target.streamSettings[k] === undefined) target.streamSettings[k] = clone(d[k])
  }
  target.mux = target.mux || clone(defaultConfig.mux)
}
function ensureFormByProtocol() { ensureByProtocol(form) }
function ensureDraftByProtocol() { ensureByProtocol(draft) }

function currentConfig() {
  ensureFormByProtocol()
  const cfg = clone(form)
  const alpn = cfg.streamSettings?.tlsSettings?.alpn
  if (typeof alpn === 'string') {
    cfg.streamSettings.tlsSettings.alpn = alpn.split(',').map((s: string) => s.trim()).filter(Boolean)
  }
  return cfg
}

async function doParse() {
  parseMsg.value = null
  parseWarnings.value = []
  const link = parseInput.value.trim()
  if (!link) {
    parseMsg.value = { type: 'error', text: '请先粘贴分享链接。' }
    return
  }
  busy.value = true
  try {
    const res = await parseLink(link)
    if (!res?.ok) {
      parseMsg.value = { type: 'error', text: res?.error || '链接解析失败' }
      return
    }
    for (const k of Object.keys(draft)) delete draft[k]
    Object.assign(draft, clone(res.config))
    ensureDraftByProtocol()
    parseWarnings.value = res.warnings || []
    parseMsg.value = { type: parseWarnings.value.length ? 'warn' : 'ok', text: parseWarnings.value.length ? '解析成功，请确认后保存。' : '解析成功，请点击“保存节点”应用。' }
  } catch (e: any) {
    parseMsg.value = { type: 'error', text: e?.message || String(e) }
  } finally {
    busy.value = false
  }
}

async function doValidateDraft() {
  ensureDraftByProtocol()
  const cfg = clone(draft)
  const alpn = cfg.streamSettings?.tlsSettings?.alpn
  if (typeof alpn === 'string') {
    cfg.streamSettings.tlsSettings.alpn = alpn.split(',').map((s: string) => s.trim()).filter(Boolean)
  }
  try {
    const res = await validateConfig(cfg)
    if (res.ok) {
      validationMsg.value = { ok: true, text: '配置校验通过（尚未保存）' }
    } else {
      validationMsg.value = { ok: false, text: `校验失败：${(res.errors || []).join('; ')}` }
    }
  } catch (e: any) {
    validationMsg.value = { ok: false, text: e?.message || String(e) }
  }
}

function resetProgress() {
  latency.value = null
  jitter.value = null
  speedMbps.value = 0
  speedMbpsPeak.value = 0
  bytesDone.value = 0
  totalBytes.value = null
  elapsedMs.value = 0
  progressPercent.value = 0
  phase.value = 'idle'
  phaseText.value = '准备就绪，点击“开始测速”'
  errorMsg.value = ''
  result.value = null
}

function handleEvent(evt: AnyObj) {
  if (evt.type === 'stage') {
    phase.value = evt.stage === 'starting_xray' ? 'starting' : evt.stage === 'latency' ? 'latency' : evt.stage === 'download' ? 'download' : phase.value
    phaseText.value = evt.message || '测速进行中...'
  } else if (evt.type === 'latency_sample') {
    phase.value = 'latency'
    phaseText.value = `连通性 / 延迟测试中（${evt.index}/${evt.total}）...`
  } else if (evt.type === 'latency_done') {
    const l = evt.latencyMs?.avg
    latency.value = typeof l === 'number' ? l : null
    const samples = evt.latencyMs?.samples || []
    if (samples.length >= 2) {
      jitter.value = Math.max(...samples) - Math.min(...samples)
    }
  } else if (evt.type === 'download_progress') {
    phase.value = 'download'
    phaseText.value = '下载测速中...'
    speedMbps.value = Number(evt.mbps || 0)
    speedMbpsPeak.value = Math.max(speedMbpsPeak.value, speedMbps.value)
    bytesDone.value = Number(evt.bytes || 0)
    totalBytes.value = evt.totalBytes == null ? null : Number(evt.totalBytes)
    elapsedMs.value = Number(evt.elapsedMs || 0)
    progressPercent.value = evt.percent != null
      ? Number(evt.percent)
      : totalBytes.value ? Math.min(100, bytesDone.value / totalBytes.value * 100) : 0
  } else if (evt.type === 'download_done') {
    phase.value = 'download'
    phaseText.value = '下载完成，正在整理结果...'
    if (evt.download?.mbps != null) speedMbps.value = Number(evt.download.mbps)
    if (evt.download?.bytes != null) bytesDone.value = Number(evt.download.bytes)
    if (evt.download?.totalBytes != null) totalBytes.value = Number(evt.download.totalBytes)
    if (evt.download?.durationMs != null) elapsedMs.value = Number(evt.download.durationMs)
    progressPercent.value = 100
  } else if (evt.type === 'result') {
    result.value = evt.result
    if (!evt.result?.ok) {
      phase.value = 'error'
      phaseText.value = `测试失败：${evt.result?.error || '未知错误'}`
      errorMsg.value = evt.result?.error || ''
    } else {
      phase.value = 'done'
      phaseText.value = '测速完成'
    }
  }
}

async function startTest() {
  if (!form.address) {
    errorMsg.value = '请先配置节点（地址不能为空）。'
    showNodeModal.value = true
    return
  }
  if (busy.value) return
  resetProgress()
  busy.value = true
  controller.value = new AbortController()
  phase.value = 'starting'
  phaseText.value = '启动临时 xray 进程...'
  try {
    const opt = clone(settings)
    opt.runs = Number(opt.runs)
    opt.timeoutSec = Number(opt.timeoutSec)
    await runTestStream(currentConfig(), opt, handleEvent, controller.value!.signal)
  } catch (e: any) {
    phase.value = 'error'
    phaseText.value = '测速请求失败'
    errorMsg.value = e?.message || String(e)
  } finally {
    busy.value = false
    controller.value = null
    if (phase.value === 'done') {
      phaseText.value = '测速完成'
    }
  }
}

function cancelTest() {
  controller.value?.abort()
  errorMsg.value = '已取消测速'
  phase.value = 'error'
  phaseText.value = '已取消'
}

async function submitAccess() {
  accessError.value = ''
  checkingAccess.value = true
  try {
    const res = await verifyAccess(accessInput.value.trim())
    accessRequired.value = res.required
    if (!res.required || res.ok) {
      setStoredAccessPassword(accessInput.value.trim())
      accessUnlocked.value = true
    } else {
      accessError.value = '访问密码不正确，请重新输入。'
    }
  } catch (e: any) {
    accessError.value = e?.message || '验证失败'
  } finally {
    checkingAccess.value = false
  }
}

function changeAccessPassword() {
  setStoredAccessPassword('')
  accessInput.value = ''
  accessUnlocked.value = false
  accessRequired.value = true
}

async function loadApp() {
  ensureFormByProtocol()
  const [s, h] = await Promise.allSettled([getSchemas(), health()])
  if (s.status === 'fulfilled') {
    schemas.value = s.value
    if (s.value?.defaults?.options?.downloadUrl && !localStorage.getItem(STORAGE_SETTINGS)) {
      Object.assign(settings, clone(s.value.defaults.options))
    }
  } else if ((s.reason as any)?.message?.includes('WEB_PASSWORD_REQUIRED')) {
    accessRequired.value = true
    accessUnlocked.value = false
  }
  if (h.status === 'fulfilled') {
    healthInfo.value = h.value
    accessRequired.value = !!h.value?.accessRequired
  }
}

onMounted(async () => {
  const stored = getStoredAccessPassword()
  const probe = await verifyAccess(stored).catch(() => ({ ok: false, required: true }))
  checkingAccess.value = false
  accessRequired.value = probe.required
  if (!probe.required || probe.ok) {
    accessUnlocked.value = true
    await loadApp()
  } else {
    accessInput.value = stored
    accessUnlocked.value = false
  }
})
</script>

<template>
  <div v-if="accessUnlocked" class="page">
    <div class="topbar">
      <div class="brand">
        <div class="brand-mark"></div>
        <div>
          <h1>Xray Web Tester</h1>
          <p>临时节点测速 · 不保存服务器数据</p>
        </div>
      </div>
      <div class="top-actions">
        <span class="badge" :class="healthInfo?.xrayVersion ? 'ok' : 'warn'">
          {{ healthInfo?.xrayVersion ? healthInfo.xrayVersion : '后端未连接' }}
        </span>
        <button class="btn icon-btn" @click="openNodeModal">⚙ 配置节点</button>
        <button class="btn icon-btn" @click="showSettingsModal = true">⚙ 设置</button>
        <button v-if="accessRequired" class="btn ghost icon-btn" @click="changeAccessPassword">切换密码</button>
      </div>
    </div>

    <div class="main">
      <section class="panel">
        <div class="panel-hd">
          <h2>实时测速</h2>
          <span class="badge" :class="phase === 'error' ? 'err' : phase === 'done' ? 'ok' : phaseLive ? 'ok' : ''">
            <span class="dot" :class="{ live: phaseLive }"></span>
            {{ phase === 'idle' ? '待机' : phase === 'starting' ? '启动中' : phase === 'latency' ? '延迟' : phase === 'download' ? '下载' : phase === 'done' ? '完成' : '错误' }}
          </span>
        </div>
        <div class="panel-bd">
          <div class="gauge-wrap">
            <div class="gauge" :style="{ '--pct': gaugePct }">
              <div class="gauge-inner">
                <div class="speed-value">{{ speedMbps.toFixed(1) }}</div>
                <div class="speed-unit">Mbps</div>
                <div class="speed-label">Download Speed</div>
              </div>
            </div>
            <div class="phase-pill">
              <span class="dot" :class="{ live: phaseLive }"></span>
              {{ phaseText }}
            </div>
          </div>

          <div class="progress-block">
            <div class="progress-meta">
              <span>下载进度</span>
              <span>{{ progressPercent.toFixed(1) }}%</span>
            </div>
            <div class="progress-track">
              <div class="progress-bar" :style="{ width: progressPercent + '%' }"></div>
            </div>
            <div class="progress-sub">
              <span>{{ fmtBytes(bytesDone) }} / {{ totalBytes == null ? '未知大小' : fmtBytes(totalBytes) }}</span>
              <span>{{ elapsedMs }} ms</span>
            </div>
          </div>

          <div class="stats">
            <div class="stat">
              <div class="k">延迟</div>
              <div class="v">{{ latency == null ? '-' : latency.toFixed(0) }}</div>
              <div class="s">ms · 平均</div>
            </div>
            <div class="stat">
              <div class="k">抖动</div>
              <div class="v">{{ jitter == null ? '-' : jitter.toFixed(0) }}</div>
              <div class="s">ms · max-min</div>
            </div>
            <div class="stat">
              <div class="k">峰值速度</div>
              <div class="v">{{ speedMbpsPeak.toFixed(1) }}</div>
              <div class="s">Mbps</div>
            </div>
          </div>

          <div class="hero-actions">
            <button class="btn primary" :disabled="busy" @click="startTest">{{ busy ? '测速中...' : '开始测速' }}</button>
            <button class="btn" :disabled="!busy" @click="cancelTest">取消</button>
          </div>

          <div v-if="errorMsg" class="msg error" style="margin-top:14px;">{{ errorMsg }}</div>

          <details v-if="result" class="log-box">
            <summary class="small" style="cursor:pointer;">查看详细结果与 xray 日志</summary>
            <div v-if="result.warnings?.length" class="msg warn" style="margin-top:10px;">
              <div v-for="(w, i) in result.warnings" :key="i">{{ w }}</div>
            </div>
            <pre class="code" style="margin-top:10px;">{{ pretty(result) }}</pre>
          </details>
        </div>
      </section>

      <section class="panel">
        <div class="panel-hd">
          <h2>当前测试节点</h2>
          <button class="btn ghost" @click="openNodeModal">编辑</button>
        </div>
        <div class="panel-bd node-card">
          <div class="node-row">
            <span class="k">名称</span>
            <span class="v">{{ form.name || '(未命名)' }}</span>
          </div>
          <div class="node-row">
            <span class="k">协议</span>
            <span class="v">{{ protocolLabel }}</span>
          </div>
          <div class="node-row">
            <span class="k">地址</span>
            <span class="v">{{ form.address || '-' }}:{{ form.port }}</span>
          </div>
          <div class="node-row">
            <span class="k">传输</span>
            <span class="v">{{ networkLabel }}</span>
          </div>
          <div class="node-row">
            <span class="k">安全</span>
            <span class="v">{{ securityLabel }}</span>
          </div>
          <div class="node-row">
            <span class="k">配置状态</span>
            <span class="v">
              <span class="badge" :class="nodeConfigured ? 'ok' : 'warn'">{{ nodeConfigured ? '已配置' : '待完善' }}</span>
            </span>
          </div>
          <div class="hr"></div>
          <div class="small">
            节点配置与测速设置保存在此浏览器中，刷新后自动恢复；不会上传到服务器。
          </div>
          <button class="btn ghost" @click="resetAll">清除本地保存</button>
        </div>
      </section>
    </div>

    <div class="footer-note">临时模式：测试进程与配置仅在本次请求中存在 · 测速结果仅供估算参考</div>

    <!-- node config modal -->
    <div v-if="showNodeModal" class="modal-mask" @click.self="showNodeModal = false">
      <div class="modal">
        <div class="modal-hd">
          <h3>配置测试节点</h3>
          <button class="btn ghost" @click="showNodeModal = false">✕ 关闭</button>
        </div>
        <div class="modal-bd">
          <div class="section-title">分享链接导入</div>
          <div class="grid">
            <div class="field full">
              <label>vmess:// / vless:// / trojan:// / ss://</label>
              <textarea v-model="parseInput" placeholder="粘贴分享链接"></textarea>
            </div>
          </div>
          <div style="display:flex; gap:10px; margin-top:10px; flex-wrap:wrap;">
            <button class="btn" :disabled="busy" @click="doParse">解析并填充</button>
            <button class="btn ghost" :disabled="busy" @click="parseInput=''; parseMsg=null; parseWarnings=[]">清空链接</button>
          </div>
          <div v-if="parseMsg" class="msg" :class="parseMsg.type" style="margin-top:10px;">{{ parseMsg.text }}</div>
          <div v-if="parseWarnings.length" class="msg warn" style="margin-top:8px;">
            <div v-for="(w, i) in parseWarnings" :key="i">{{ w }}</div>
          </div>

          <div class="hr"></div>
          <div class="section-title">节点基础</div>
          <div class="grid">
            <div class="field third">
              <label>协议</label>
              <select v-model="draft.protocol" @change="ensureDraftByProtocol">
                <option v-for="p in (schemas?.protocols || [{value:'vmess',label:'VMess'},{value:'vless',label:'VLESS'},{value:'trojan',label:'Trojan'},{value:'shadowsocks',label:'Shadowsocks'}])" :key="p.value" :value="p.value">{{ p.label }}</option>
              </select>
            </div>
            <div class="field third"><label>地址</label><input v-model="draft.address" type="text" placeholder="example.com" /></div>
            <div class="field quarter"><label>端口</label><input v-model.number="draft.port" type="number" min="1" max="65535" /></div>
            <div class="field quarter"><label>备注</label><input v-model="draft.name" type="text" placeholder="可选" /></div>
          </div>

          <div class="hr"></div>
          <div class="section-title">协议参数</div>
          <div class="grid" v-if="draft.protocol === 'vless'">
            <div class="field third"><label>UUID</label><input v-model="draft.settings.id" type="text" /></div>
            <div class="field third"><label>Encryption</label><input v-model="draft.settings.encryption" type="text" /></div>
            <div class="field third"><label>Flow</label><input v-model="draft.settings.flow" type="text" /></div>
          </div>
          <div class="grid" v-else-if="draft.protocol === 'vmess'">
            <div class="field third"><label>UUID</label><input v-model="draft.settings.id" type="text" /></div>
            <div class="field quarter"><label>AlterID</label><input v-model.number="draft.settings.alterId" type="number" /></div>
            <div class="field third">
              <label>Security</label>
              <select v-model="draft.settings.security">
                <option v-for="s in (schemas?.vmessSecurities || ['auto','aes-128-gcm','chacha20-poly1305','none','zero'])" :key="s" :value="s">{{ s }}</option>
              </select>
            </div>
          </div>
          <div class="grid" v-else-if="draft.protocol === 'trojan'">
            <div class="field full"><label>Password</label><input v-model="draft.settings.password" type="text" /></div>
          </div>
          <div class="grid" v-else-if="draft.protocol === 'shadowsocks'">
            <div class="field third">
              <label>Method</label>
              <select v-model="draft.settings.method">
                <option v-for="m in (schemas?.ssMethods || ['aes-128-gcm','aes-256-gcm','chacha20-ietf-poly1305','2022-blake3-aes-128-gcm','2022-blake3-aes-256-gcm','2022-blake3-chacha20-poly1305','none'])" :key="m" :value="m">{{ m }}</option>
              </select>
            </div>
            <div class="field third"><label>Password</label><input v-model="draft.settings.password" type="text" /></div>
            <div class="field quarter"><label class="inline" style="margin-top:24px;"><input type="checkbox" v-model="draft.settings.uot" /> uot</label></div>
          </div>

          <div class="hr"></div>
          <div class="section-title">传输与安全</div>
          <div class="grid">
            <div class="field third">
              <label>传输</label>
              <select v-model="draft.streamSettings.network">
                <option v-for="n in (schemas?.networks || [{value:'tcp',label:'TCP'},{value:'ws',label:'WebSocket'},{value:'grpc',label:'gRPC'},{value:'httpupgrade',label:'HTTPUpgrade'},{value:'xhttp',label:'XHTTP'}])" :key="n.value" :value="n.value">{{ n.label }}</option>
              </select>
            </div>
            <div class="field third">
              <label>安全</label>
              <select v-model="draft.streamSettings.security">
                <option v-for="s in (schemas?.securities || [{value:'none',label:'None'},{value:'tls',label:'TLS'},{value:'reality',label:'REALITY'}])" :key="s.value" :value="s.value">{{ s.label }}</option>
              </select>
            </div>
          </div>
          <div class="grid" v-if="draft.streamSettings.network === 'ws'" style="margin-top:10px;">
            <div class="field third"><label>WS Path</label><input v-model="draft.streamSettings.wsSettings.path" type="text" /></div>
            <div class="field third"><label>WS Host</label><input v-model="draft.streamSettings.wsSettings.host" type="text" /></div>
          </div>
          <div class="grid" v-if="draft.streamSettings.network === 'grpc'" style="margin-top:10px;">
            <div class="field third"><label>serviceName</label><input v-model="draft.streamSettings.grpcSettings.serviceName" type="text" /></div>
            <div class="field third"><label>authority</label><input v-model="draft.streamSettings.grpcSettings.authority" type="text" /></div>
            <div class="field third"><label class="inline" style="margin-top:24px;"><input type="checkbox" v-model="draft.streamSettings.grpcSettings.multiMode" /> multiMode</label></div>
          </div>
          <div class="grid" v-if="draft.streamSettings.security === 'tls'" style="margin-top:10px;">
            <div class="field third"><label>SNI</label><input v-model="draft.streamSettings.tlsSettings.serverName" type="text" /></div>
            <div class="field third"><label>Fingerprint</label><input v-model="draft.streamSettings.tlsSettings.fingerprint" type="text" /></div>
            <div class="field third"><label>ALPN</label><input v-model="draft.streamSettings.tlsSettings.alpn" type="text" /></div>
            <div class="field full"><label class="inline"><input type="checkbox" v-model="draft.streamSettings.tlsSettings.allowInsecure" /> allowInsecure</label></div>
          </div>
          <div class="grid" v-if="draft.streamSettings.security === 'reality'" style="margin-top:10px;">
            <div class="field third"><label>SNI</label><input v-model="draft.streamSettings.realitySettings.serverName" type="text" /></div>
            <div class="field third"><label>Public Key</label><input v-model="draft.streamSettings.realitySettings.publicKey" type="text" /></div>
            <div class="field quarter"><label>Short ID</label><input v-model="draft.streamSettings.realitySettings.shortId" type="text" /></div>
            <div class="field quarter"><label>Fingerprint</label><input v-model="draft.streamSettings.realitySettings.fingerprint" type="text" /></div>
          </div>

          <div v-if="validationMsg" class="msg" :class="validationMsg.ok ? 'ok' : 'error'" style="margin-top:14px;">{{ validationMsg.text }}</div>
        </div>
        <div class="modal-ft">
          <button class="btn ghost" @click="showNodeModal = false">取消</button>
          <button class="btn" :disabled="busy" @click="doValidateDraft">校验</button>
          <button class="btn primary" @click="saveConfigAndClose">保存节点</button>
        </div>
      </div>
    </div>

    <!-- settings modal -->
    <div v-if="showSettingsModal" class="modal-mask" @click.self="showSettingsModal = false">
      <div class="modal sm">
        <div class="modal-hd">
          <h3>测速设置</h3>
          <button class="btn ghost" @click="showSettingsModal = false">✕ 关闭</button>
        </div>
        <div class="modal-bd">
          <div class="section-title">测速目标（下载整个文件）</div>
          <div class="grid">
            <div class="field full">
              <label>连通性 / 延迟测试 URL</label>
              <input v-model="settings.connectivityUrl" type="text" />
            </div>
            <div class="field full">
              <label>下载测速 URL</label>
              <input v-model="settings.downloadUrl" type="text" />
            </div>
            <div class="field third"><label>延迟采样次数</label><input v-model.number="settings.runs" type="number" min="1" max="10" /></div>
            <div class="field third">
              <label>xray 日志级别</label>
              <select v-model="settings.logLevel">
                <option value="warning">warning</option>
                <option value="info">info</option>
                <option value="debug">debug</option>
                <option value="error">error</option>
              </select>
            </div>
          </div>
          <div class="msg warn" style="margin-top:14px;">默认下载目标：<code>http://cachefly.cachefly.net/100mb.test</code>。测速会下载完整个文件，不限制最大数据量；进程与配置不会保存。</div>
        </div>
        <div class="modal-ft">
          <button class="btn ghost" @click="showSettingsModal = false">取消</button>
          <button class="btn primary" @click="saveSettingsAndClose">保存设置</button>
        </div>
      </div>
    </div>
  </div>

  <!-- access password modal -->
  <div v-if="accessRequired && !accessUnlocked" class="modal-mask">
    <div class="modal sm">
      <div class="modal-hd">
        <h3>Web 访问密码</h3>
      </div>
      <form @submit.prevent="submitAccess">
        <div class="modal-bd">
          <div class="msg">此页面受访问密码保护。请输入 Docker 环境变量 <code>WEB_PASSWORD</code> 设置的密码。</div>
          <div class="grid" style="margin-top:14px;">
            <div class="field full">
              <label>访问密码</label>
              <input v-model="accessInput" type="password" autocomplete="current-password" autofocus placeholder="输入访问密码" />
            </div>
          </div>
          <div v-if="accessError" class="msg error" style="margin-top:12px;">{{ accessError }}</div>
        </div>
        <div class="modal-ft">
          <button class="btn primary" type="submit" :disabled="checkingAccess">{{ checkingAccess ? '验证中...' : '进入' }}</button>
        </div>
      </form>
    </div>
  </div>
</template>
