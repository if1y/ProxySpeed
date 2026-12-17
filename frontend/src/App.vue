<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { generateConfig, getSchemas, health, parseLink, runTest, validateConfig } from './api/client'

type AnyObj = Record<string, any>

const loading = ref(false)
const schemas = ref<AnyObj | null>(null)
const healthInfo = ref<AnyObj | null>(null)
const parseInput = ref('')
const parseMsg = ref<{ type: 'ok' | 'warn' | 'error'; text: string } | null>(null)
const parseWarnings = ref<string[]>([])
const testResult = ref<AnyObj | null>(null)
const generatedConfig = ref<AnyObj | null>(null)
const validation = ref<AnyObj | null>(null)
const busy = ref(false)

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v))
}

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

const defaultOptions: AnyObj = {
  connectivityUrl: 'https://cp.cloudflare.com/generate_204',
  downloadUrl: 'https://speed.cloudflare.com/__down?bytes=10000000',
  runs: 3,
  timeoutSec: 30,
  downloadMaxBytes: 20971520,
  downloadMaxSeconds: 10,
  includeUpload: false,
  logLevel: 'warning'
}

const form = reactive<AnyObj>(clone(defaultConfig))
const options = reactive<AnyObj>(clone(defaultOptions))

const protocol = computed(() => form.protocol)
const network = computed(() => form.streamSettings?.network || 'tcp')
const security = computed(() => form.streamSettings?.security || 'none')

function ensurePath(path: string, fallback: any) {
  const parts = path.split('.')
  let cur: any = form
  for (let i = 0; i < parts.length - 1; i++) {
    const p = parts[i]
    if (cur[p] == null || typeof cur[p] !== 'object') cur[p] = {}
    cur = cur[p]
  }
  const last = parts[parts.length - 1]
  if (cur[last] === undefined) cur[last] = fallback
}

function normalizeFormByProtocol() {
  const p = form.protocol
  if (p === 'vmess') {
    form.settings = {
      id: form.settings?.id || '',
      alterId: Number(form.settings?.alterId ?? 0),
      security: form.settings?.security || 'auto'
    }
  } else if (p === 'vless') {
    form.settings = {
      id: form.settings?.id || '',
      encryption: form.settings?.encryption || 'none',
      flow: form.settings?.flow || ''
    }
  } else if (p === 'trojan') {
    form.settings = { password: form.settings?.password || '' }
  } else if (p === 'shadowsocks') {
    form.settings = {
      method: form.settings?.method || 'aes-128-gcm',
      password: form.settings?.password || '',
      uot: !!form.settings?.uot
    }
  }
  ensurePath('streamSettings.tlsSettings', clone(defaultConfig.streamSettings.tlsSettings))
  ensurePath('streamSettings.realitySettings', clone(defaultConfig.streamSettings.realitySettings))
  ensurePath('streamSettings.wsSettings', clone(defaultConfig.streamSettings.wsSettings))
  ensurePath('streamSettings.grpcSettings', clone(defaultConfig.streamSettings.grpcSettings))
  ensurePath('streamSettings.httpupgradeSettings', clone(defaultConfig.streamSettings.httpupgradeSettings))
  ensurePath('streamSettings.xhttpSettings', clone(defaultConfig.streamSettings.xhttpSettings))
  ensurePath('streamSettings.tcpSettings', clone(defaultConfig.streamSettings.tcpSettings))
  ensurePath('mux', clone(defaultConfig.mux))
}

function onProtocolChange() {
  normalizeFormByProtocol()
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

function applyConfigToForm(cfg: AnyObj) {
  const next = clone(defaultConfig)
  mergeDeep(next, cfg || {})
  for (const k of Object.keys(form)) delete (form as any)[k]
  Object.assign(form, next)
  normalizeFormByProtocol()
}

function resetAll() {
  parseInput.value = ''
  parseMsg.value = null
  parseWarnings.value = []
  testResult.value = null
  generatedConfig.value = null
  validation.value = null
  applyConfigToForm(clone(defaultConfig))
  Object.assign(options, clone(defaultOptions))
}

async function loadInitial() {
  loading.value = true
  try {
    const [s, h] = await Promise.allSettled([getSchemas(), health()])
    if (s.status === 'fulfilled') {
      schemas.value = s.value
      if (s.value?.defaults?.config) {
        applyConfigToForm(s.value.defaults.config)
      }
      if (s.value?.defaults?.options) {
        Object.assign(options, clone(defaultOptions), s.value.defaults.options)
      }
    }
    if (h.status === 'fulfilled') healthInfo.value = h.value
  } finally {
    loading.value = false
  }
}

async function doParse() {
  parseMsg.value = null
  parseWarnings.value = []
  validation.value = null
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
    applyConfigToForm(res.config)
    parseWarnings.value = res.warnings || []
    parseMsg.value = { type: parseWarnings.value.length ? 'warn' : 'ok', text: parseWarnings.value.length ? '解析成功，但有一些提示需要确认。' : '解析成功，已填充表单。' }
  } catch (e: any) {
    parseMsg.value = { type: 'error', text: e?.message || String(e) }
  } finally {
    busy.value = false
  }
}

function currentConfig() {
  normalizeFormByProtocol()
  const cfg = clone(form)
  const alpn = cfg.streamSettings?.tlsSettings?.alpn
  if (typeof alpn === 'string') {
    cfg.streamSettings.tlsSettings.alpn = alpn.split(',').map((s: string) => s.trim()).filter(Boolean)
  }
  return cfg
}

async function doValidate() {
  busy.value = true
  validation.value = null
  try {
    const res = await validateConfig(currentConfig())
    validation.value = res
  } catch (e: any) {
    validation.value = { ok: false, errors: [e?.message || String(e)], warnings: [] }
  } finally {
    busy.value = false
  }
}

async function doGenerate() {
  busy.value = true
  generatedConfig.value = null
  try {
    const res = await generateConfig(currentConfig())
    generatedConfig.value = res
  } catch (e: any) {
    generatedConfig.value = { ok: false, error: e?.message || String(e) }
  } finally {
    busy.value = false
  }
}

async function doTest() {
  busy.value = true
  testResult.value = null
  try {
    const cfg = currentConfig()
    const opt = clone(options)
    opt.runs = Number(opt.runs)
    opt.timeoutSec = Number(opt.timeoutSec)
    opt.downloadMaxBytes = Number(opt.downloadMaxBytes)
    opt.downloadMaxSeconds = Number(opt.downloadMaxSeconds)
    const res = await runTest(cfg, opt)
    testResult.value = res
  } catch (e: any) {
    testResult.value = { ok: false, errorStage: 'REQUEST_FAILED', error: e?.message || String(e) }
  } finally {
    busy.value = false
  }
}

function pretty(v: any) {
  return JSON.stringify(v, null, 2)
}

const statusBadge = computed(() => {
  if (!healthInfo.value) return { text: '后端未连接', cls: 'warn' }
  return { text: healthInfo.value.xrayVersion ? `xray: ${healthInfo.value.xrayVersion}` : '后端已连接', cls: 'ok' }
})

const tlsEnabled = computed(() => ['tls', 'reality'].includes(form.streamSettings?.security))

const alpnText = computed({
  get() {
    const v = form.streamSettings?.tlsSettings?.alpn
    if (Array.isArray(v)) return v.join(',')
    return v || ''
  },
  set(v: string) {
    form.streamSettings.tlsSettings.alpn = v
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
  }
})

onMounted(() => {
  loadInitial()
})
</script>

<template>
  <div class="container">
    <div class="header">
      <div class="title">
        <h1>Xray Web Tester</h1>
        <p>临时配置代理节点并测试连通性 / 延迟 / 下载速度（不保存任何数据）</p>
      </div>
      <div class="badges">
        <span class="badge" :class="statusBadge.cls">{{ statusBadge.text }}</span>
        <span class="badge warn">临时模式：刷新即清空</span>
      </div>
    </div>

    <div class="grid">
      <div class="stack">
        <div class="card">
          <div class="card-hd">
            <h2>1. 分享链接导入（可选）</h2>
            <span class="subtle">支持 vmess:// vless:// trojan:// ss://</span>
          </div>
          <div class="card-bd">
            <div class="field full">
              <label>分享链接</label>
              <textarea v-model="parseInput" placeholder="粘贴 vmess:// / vless:// / trojan:// / ss:// 链接"></textarea>
            </div>
            <div class="actions">
              <button class="primary" :disabled="busy" @click="doParse">解析并填充</button>
              <button class="ghost" :disabled="busy" @click="parseInput=''; parseMsg=null; parseWarnings=[]">清空链接</button>
            </div>
            <div v-if="parseMsg" class="msg" :class="parseMsg.type" style="margin-top:12px;">{{ parseMsg.text }}</div>
            <div v-if="parseWarnings.length" class="msg warn" style="margin-top:10px;">
              <div style="font-weight:600; margin-bottom:6px;">解析提示</div>
              <ul style="margin:0; padding-left:18px;">
                <li v-for="(w, i) in parseWarnings" :key="i">{{ w }}</li>
              </ul>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-hd">
            <h2>2. 节点配置</h2>
            <span class="subtle">手动填写或使用上方解析结果</span>
          </div>
          <div class="card-bd">
            <div class="row">
              <div class="field third">
                <label>协议</label>
                <select v-model="form.protocol" @change="onProtocolChange">
                  <option v-for="p in (schemas?.protocols || [{value:'vmess',label:'VMess'},{value:'vless',label:'VLESS'},{value:'trojan',label:'Trojan'},{value:'shadowsocks',label:'Shadowsocks'}])" :key="p.value" :value="p.value">{{ p.label }}</option>
                </select>
              </div>
              <div class="field third">
                <label>地址 (Host / IP)</label>
                <input v-model="form.address" type="text" placeholder="example.com" />
              </div>
              <div class="field quarter">
                <label>端口</label>
                <input v-model.number="form.port" type="number" min="1" max="65535" placeholder="443" />
              </div>
              <div class="field quarter">
                <label>备注（仅页面显示）</label>
                <input v-model="form.name" type="text" placeholder="可选" />
              </div>
            </div>

            <div class="hr"></div>
            <div class="section-title">协议参数</div>
            <div class="row" v-if="protocol === 'vless'">
              <div class="field third"><label>UUID</label><input v-model="form.settings.id" type="text" placeholder="UUID" /></div>
              <div class="field third"><label>Encryption</label><input v-model="form.settings.encryption" type="text" placeholder="none" /></div>
              <div class="field third"><label>Flow（可选）</label><input v-model="form.settings.flow" type="text" placeholder="xtls-rprx-vision" /></div>
            </div>
            <div class="row" v-else-if="protocol === 'vmess'">
              <div class="field third"><label>UUID</label><input v-model="form.settings.id" type="text" placeholder="UUID" /></div>
              <div class="field quarter"><label>AlterID</label><input v-model.number="form.settings.alterId" type="number" min="0" max="65535" /></div>
              <div class="field third">
                <label>Security</label>
                <select v-model="form.settings.security">
                  <option v-for="s in (schemas?.vmessSecurities || ['auto','aes-128-gcm','chacha20-poly1305','none','zero'])" :key="s" :value="s">{{ s }}</option>
                </select>
              </div>
            </div>
            <div class="row" v-else-if="protocol === 'trojan'">
              <div class="field full"><label>Password</label><input v-model="form.settings.password" type="text" placeholder="密码" /></div>
            </div>
            <div class="row" v-else-if="protocol === 'shadowsocks'">
              <div class="field third">
                <label>Method</label>
                <select v-model="form.settings.method">
                  <option v-for="m in (schemas?.ssMethods || ['aes-128-gcm','aes-256-gcm','chacha20-ietf-poly1305','2022-blake3-aes-128-gcm','2022-blake3-aes-256-gcm','2022-blake3-chacha20-poly1305','none'])" :key="m" :value="m">{{ m }}</option>
                </select>
              </div>
              <div class="field third"><label>Password</label><input v-model="form.settings.password" type="text" placeholder="密码" /></div>
              <div class="field quarter" style="display:flex; align-items:flex-end;">
                <label class="inline" style="margin:0;"><input type="checkbox" v-model="form.settings.uot" /> <span>UDP over TCP (uot)</span></label>
              </div>
            </div>

            <div class="hr"></div>
            <div class="section-title">传输与安全</div>
            <div class="row">
              <div class="field third">
                <label>传输 (Network)</label>
                <select v-model="form.streamSettings.network">
                  <option v-for="n in (schemas?.networks || [{value:'tcp',label:'TCP'},{value:'ws',label:'WebSocket'},{value:'grpc',label:'gRPC'},{value:'httpupgrade',label:'HTTPUpgrade'},{value:'xhttp',label:'XHTTP'}])" :key="n.value" :value="n.value">{{ n.label }}</option>
                </select>
              </div>
              <div class="field third">
                <label>安全 (Security)</label>
                <select v-model="form.streamSettings.security">
                  <option v-for="s in (schemas?.securities || [{value:'none',label:'None'},{value:'tls',label:'TLS'},{value:'reality',label:'REALITY'}])" :key="s.value" :value="s.value">{{ s.label }}</option>
                </select>
              </div>
              <div class="field third" style="display:flex; align-items:flex-end;">
                <label class="inline" style="margin:0;"><input type="checkbox" v-model="form.mux.enabled" /> <span>启用 Mux（通常测速不需要）</span></label>
              </div>
            </div>

            <div class="row" v-if="network === 'ws'" style="margin-top:10px;">
              <div class="field third"><label>WS Path</label><input v-model="form.streamSettings.wsSettings.path" type="text" placeholder="/" /></div>
              <div class="field third"><label>WS Host</label><input v-model="form.streamSettings.wsSettings.host" type="text" placeholder="example.com" /></div>
            </div>
            <div class="row" v-if="network === 'grpc'" style="margin-top:10px;">
              <div class="field third"><label>gRPC serviceName</label><input v-model="form.streamSettings.grpcSettings.serviceName" type="text" placeholder="serviceName" /></div>
              <div class="field third"><label>gRPC authority（可选）</label><input v-model="form.streamSettings.grpcSettings.authority" type="text" placeholder="" /></div>
              <div class="field third" style="display:flex; align-items:flex-end;">
                <label class="inline" style="margin:0;"><input type="checkbox" v-model="form.streamSettings.grpcSettings.multiMode" /> <span>multiMode</span></label>
              </div>
            </div>
            <div class="row" v-if="network === 'httpupgrade'" style="margin-top:10px;">
              <div class="field third"><label>HTTPUpgrade Path</label><input v-model="form.streamSettings.httpupgradeSettings.path" type="text" placeholder="/" /></div>
              <div class="field third"><label>HTTPUpgrade Host</label><input v-model="form.streamSettings.httpupgradeSettings.host" type="text" placeholder="" /></div>
            </div>
            <div class="row" v-if="network === 'xhttp'" style="margin-top:10px;">
              <div class="field third"><label>XHTTP Path</label><input v-model="form.streamSettings.xhttpSettings.path" type="text" placeholder="/" /></div>
              <div class="field third"><label>XHTTP Host</label><input v-model="form.streamSettings.xhttpSettings.host" type="text" placeholder="" /></div>
              <div class="field third"><label>XHTTP Mode（可选）</label><input v-model="form.streamSettings.xhttpSettings.mode" type="text" placeholder="auto/packet-up/stream-up" /></div>
            </div>

            <div v-if="security === 'tls'" class="row" style="margin-top:10px;">
              <div class="field third"><label>TLS SNI (serverName)</label><input v-model="form.streamSettings.tlsSettings.serverName" type="text" placeholder="example.com" /></div>
              <div class="field third"><label>TLS Fingerprint（可选）</label><input v-model="form.streamSettings.tlsSettings.fingerprint" type="text" placeholder="chrome" /></div>
              <div class="field third"><label>ALPN（逗号分隔）</label><input v-model="alpnText" type="text" placeholder="h2,http/1.1" /></div>
              <div class="field full">
                <label class="inline"><input type="checkbox" v-model="form.streamSettings.tlsSettings.allowInsecure" /> <span>允许不安全证书（allowInsecure，仅测试用途）</span></label>
              </div>
            </div>

            <div v-if="security === 'reality'" class="row" style="margin-top:10px;">
              <div class="field third"><label>REALITY serverName (SNI)</label><input v-model="form.streamSettings.realitySettings.serverName" type="text" placeholder="www.microsoft.com" /></div>
              <div class="field third"><label>REALITY Public Key</label><input v-model="form.streamSettings.realitySettings.publicKey" type="text" placeholder="pbk" /></div>
              <div class="field quarter"><label>Short ID</label><input v-model="form.streamSettings.realitySettings.shortId" type="text" placeholder="" /></div>
              <div class="field quarter"><label>Fingerprint</label><input v-model="form.streamSettings.realitySettings.fingerprint" type="text" placeholder="chrome" /></div>
              <div class="field full"><label>spiderX</label><input v-model="form.streamSettings.realitySettings.spiderX" type="text" placeholder="/" /></div>
            </div>

            <div class="hr"></div>
            <div class="section-title">测试选项（临时）</div>
            <div class="row">
              <div class="field third"><label>连通性 URL</label><input v-model="options.connectivityUrl" type="text" /></div>
              <div class="field third"><label>下载测速 URL</label><input v-model="options.downloadUrl" type="text" /></div>
              <div class="field quarter"><label>延迟采样次数</label><input v-model.number="options.runs" type="number" min="1" max="10" /></div>
              <div class="field quarter"><label>总超时（秒）</label><input v-model.number="options.timeoutSec" type="number" min="5" max="120" /></div>
              <div class="field quarter"><label>下载上限（字节）</label><input v-model.number="options.downloadMaxBytes" type="number" min="1024" /></div>
              <div class="field quarter"><label>下载最长（秒）</label><input v-model.number="options.downloadMaxSeconds" type="number" min="2" max="60" /></div>
              <div class="field quarter">
                <label>xray 日志级别</label>
                <select v-model="options.logLevel">
                  <option value="warning">warning</option>
                  <option value="info">info</option>
                  <option value="debug">debug</option>
                  <option value="error">error</option>
                </select>
              </div>
              <div class="field quarter" style="display:flex; align-items:flex-end;">
                <label class="inline" style="margin:0;"><input type="checkbox" v-model="options.includeUpload" /> <span>测试上传（MVP占位）</span></label>
              </div>
            </div>

            <div class="actions">
              <button :disabled="busy" @click="doValidate">校验配置</button>
              <button :disabled="busy" @click="doGenerate">生成 xray JSON</button>
              <button class="primary" :disabled="busy" @click="doTest">{{ busy ? '测试中...' : '开始测试' }}</button>
              <button class="ghost" :disabled="busy" @click="resetAll">清空表单</button>
            </div>

            <div v-if="validation" class="msg" :class="validation.ok ? 'ok' : 'error'" style="margin-top:12px;">
              <div style="font-weight:600; margin-bottom:6px;">{{ validation.ok ? '配置校验通过' : '配置校验失败' }}</div>
              <div v-if="validation.errors?.length">
                <ul style="margin:0; padding-left:18px;">
                  <li v-for="(e,i) in validation.errors" :key="i">{{ e }}</li>
                </ul>
              </div>
              <div v-if="validation.warnings?.length" style="margin-top:8px; color:#ffe8b8;">
                <div style="font-weight:600; margin-bottom:4px;">Warnings</div>
                <ul style="margin:0; padding-left:18px;">
                  <li v-for="(w,i) in validation.warnings" :key="'vw'+i">{{ w }}</li>
                </ul>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <div class="card-hd">
            <h2>3. 测试结果</h2>
            <span class="subtle">单次临时测试</span>
          </div>
          <div class="card-bd">
            <div v-if="!testResult" class="small">尚未开始测试。点击“开始测试”后，这里会显示连通性、延迟、下载速度和日志。</div>

            <template v-else>
              <div class="msg" :class="testResult.ok ? 'ok' : 'error'" style="margin-bottom:12px;">
                <div style="font-weight:600;">{{ testResult.ok ? '测试完成：节点可用' : `测试失败${testResult.errorStage ? '（' + testResult.errorStage + '）' : ''}` }}</div>
                <div v-if="testResult.error" style="margin-top:6px;">{{ testResult.error }}</div>
              </div>

              <div class="kv" style="margin-bottom:12px;">
                <div class="k">连通性</div>
                <div class="v">
                  <span v-if="testResult.connectivity?.ok">✅ 成功 (HTTP {{ testResult.connectivity.httpCode }})</span>
                  <span v-else-if="testResult.connectivity">❌ 失败 <span v-if="testResult.connectivity.httpCode">(HTTP {{ testResult.connectivity.httpCode }})</span> <span v-if="testResult.connectivity.error"> - {{ testResult.connectivity.error }}</span></span>
                  <span v-else>-</span>
                </div>

                <div class="k">延迟 (ms)</div>
                <div class="v">
                  <template v-if="testResult.latencyMs && testResult.latencyMs.avg != null">
                    min {{ testResult.latencyMs.min }} / avg {{ testResult.latencyMs.avg }} / max {{ testResult.latencyMs.max }}
                    <div class="small">samples: {{ (testResult.latencyMs.samples || []).join(', ') }}</div>
                  </template>
                  <template v-else>-</template>
                </div>

                <div class="k">下载速度</div>
                <div class="v">
                  <template v-if="testResult.download?.ok">
                    {{ testResult.download.mbps }} Mbps ({{ testResult.download.mbytesPerSec }} MB/s)
                    <div class="small">{{ testResult.download.bytes }} bytes / {{ testResult.download.durationMs }} ms <span v-if="testResult.download.capped">（达到上限提前停止）</span></div>
                  </template>
                  <template v-else-if="testResult.download?.error">❌ {{ testResult.download.error }}</template>
                  <template v-else>-</template>
                </div>

                <div class="k">上传测速</div>
                <div class="v">
                  <template v-if="testResult.upload?.skipped">未执行（MVP 占位，默认关闭）</template>
                  <template v-else-if="testResult.upload">{{ pretty(testResult.upload) }}</template>
                  <template v-else>-</template>
                </div>

                <div class="k">xray 启动</div>
                <div class="v">
                  <template v-if="testResult.xray">
                    {{ testResult.xray.started ? '已启动' : '未启动' }}
                    <span v-if="testResult.xray.bootstrapMs != null"> / 启动耗时 {{ testResult.xray.bootstrapMs }} ms</span>
                    <span v-if="testResult.xray.exitCode != null"> / exitCode {{ testResult.xray.exitCode }}</span>
                  </template>
                  <template v-else>-</template>
                </div>

                <div class="k">总耗时</div>
                <div class="v">{{ testResult.durationMs != null ? (testResult.durationMs + ' ms') : '-' }}</div>
              </div>

              <div v-if="testResult.warnings?.length" class="msg warn" style="margin-bottom:12px;">
                <div style="font-weight:600; margin-bottom:6px;">Warnings</div>
                <ul style="margin:0; padding-left:18px;">
                  <li v-for="(w, i) in testResult.warnings" :key="i">{{ w }}</li>
                </ul>
              </div>

              <details>
                <summary class="small" style="cursor:pointer; margin-bottom:8px;">查看 xray 日志尾部（已做简单脱敏）</summary>
                <pre class="code">{{ (testResult.logTail || []).join('\n') || '(no logs)' }}</pre>
              </details>

              <details style="margin-top:10px;">
                <summary class="small" style="cursor:pointer; margin-bottom:8px;">查看原始结果 JSON</summary>
                <pre class="code">{{ pretty(testResult) }}</pre>
              </details>
            </template>
          </div>
        </div>

        <div class="card">
          <div class="card-hd">
            <h2>生成的 xray 配置（预览）</h2>
            <span class="subtle">用于调试，不会保存</span>
          </div>
          <div class="card-bd">
            <div v-if="!generatedConfig" class="small">点击“生成 xray JSON”后显示。</div>
            <template v-else>
              <div v-if="generatedConfig.ok === false" class="msg error" style="margin-bottom:10px;">
                {{ generatedConfig.error || '生成失败' }}
                <div v-if="generatedConfig.errors?.length" style="margin-top:8px;">
                  <ul style="margin:0; padding-left:18px;"><li v-for="(e,i) in generatedConfig.errors" :key="i">{{ e }}</li></ul>
                </div>
              </div>
              <details open>
                <summary class="small" style="cursor:pointer; margin-bottom:8px;">脱敏配置（展示用）</summary>
                <pre class="code">{{ pretty(generatedConfig.xrayConfigRedacted || generatedConfig) }}</pre>
              </details>
              <details style="margin-top:10px;">
                <summary class="small" style="cursor:pointer; margin-bottom:8px;">原始配置（仅本地调试，含敏感字段）</summary>
                <pre class="code">{{ pretty(generatedConfig.xrayConfig || generatedConfig) }}</pre>
              </details>
            </template>
          </div>
        </div>

        <div class="card">
          <div class="card-hd">
            <h2>说明</h2>
          </div>
          <div class="card-bd small">
            <ul style="margin:0; padding-left:18px; line-height:1.7;">
              <li>本工具以 xray-core 客户端身份临时连接你填写的节点，仅用于测试。</li>
              <li>不保存节点配置、测试历史、日志；页面刷新或容器重启即清空。</li>
              <li>速度结果受测试 URL、目标线路、容器网络环境影响，仅供参考。</li>
              <li>请勿将本服务暴露到公网未授权访问环境。</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
