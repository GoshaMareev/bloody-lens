import { useEffect, useState } from 'react'
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  Boxes,
  ChevronRight,
  Logs,
  ScanSearch,
  Sparkles,
} from 'lucide-react'
import { request } from './api'
import { Select, State } from './views'
import './incidents.css'

type LogsData = {
  lines: number
  errors: number
  server: number
  http: number
  codes: Record<string, number>
  p95: Record<string, number | null>
  coverage: Record<string, number>
  examples: { at: number; status: number; ms?: number }[]
}
type Evidence = {
  lo: number
  end: number
  project: string | null
  before: LogsData
  during: LogsData
  metrics: Record<string, { before: number | null; during: number | null; unit: string }>
  guide: { body: string; title: string }
  prompt: string
}
const states = {
  open: 'Сбор данных',
  ready: 'Собрано',
  running: 'Анализ AI',
  failed: 'Сбой AI',
  done: 'Разбор AI',
}
type Case = {
  cid: string
  name: string
  started: number
  id: string
  signals: { metric: string }[]
  state: keyof typeof states
  evidence?: Evidence
  answer: string | null
  cost: number | null
  elapsed: number | null
  automatic: boolean
}
type Info = {
  cases: Case[]
  model: string
  ready: boolean
  containers: { name: string; cid: string }[]
  grant: { cid: string; expires: number } | null
}
const utc = (ms: number) => new Date(ms).toISOString().slice(11, 19)
const date = (ms: number) =>
  new Date(ms).toLocaleDateString('ru', { day: '2-digit', month: 'short', timeZone: 'UTC' })
const values = (v: number | null, unit: string) =>
  v === null ? '—' : v.toLocaleString('ru') + ' ' + unit
const pct = (v: LogsData) =>
  v.http
    ? v.server + ' / ' + v.http + ' · ' + Math.round((1000 * v.server) / v.http) / 10 + '%'
    : '—'
const timing = (v: LogsData, key: string) =>
  values(v.p95[key], 'мс') +
  (v.coverage[key] && v.coverage[key] < v.http ? ' (' + v.coverage[key] + '/' + v.http + ')' : '')
const tags = (item: Case) =>
  [...new Set(item.signals.map((s) => s.metric.toUpperCase()))].join(' + ')

function Sources({ e }: { e: Evidence }) {
  const { before: b, during: d } = e
  const codes = Object.entries(d.codes)
    .map(([k, v]) => k + ' × ' + v)
    .join(', ')
  return (
    <>
      <div className="ic-sources">
        <section className="card">
          <h2>
            <Activity />
            Метрики <small>[1] · Пики</small>
          </h2>
          <div className="ic-line">
            <small>Показатель</small>
            <small>До · 30 с</small>
            <small>В окне</small>
          </div>
          {Object.entries(e.metrics)
            .sort(([a], [b]) => a.localeCompare(b))
            .map(([key, row]) => (
              <div className="ic-line" key={key}>
                <span>{key.toUpperCase()}</span>
                <span>{values(row.before, row.unit)}</span>
                <b>{values(row.during, row.unit)}</b>
              </div>
            ))}
          <p>100% CPU соответствует одному ядру.</p>
        </section>
        <section className="card">
          <h2>
            <Logs />
            Логи <small>[2] · {d.lines} строк</small>
          </h2>
          {d.lines ? (
            <>
              <div className="ic-line">
                <small>Показатель</small>
                <small>До · 30 с</small>
                <small>В окне</small>
              </div>
              {d.http ? (
                <>
                  <div className="ic-line">
                    <span>5xx / HTTP</span>
                    <span>{pct(b)}</span>
                    <b className={d.server ? 'red' : ''}>{pct(d)}</b>
                  </div>
                  {Object.entries({
                    ms: 'P95 всего',
                    queue_ms: 'Очередь',
                    upstream_ms: 'Upstream',
                  }).map(([key, label]) => (
                    <div className="ic-line" key={key}>
                      <span>{label}</span>
                      <span>{timing(b, key)}</span>
                      <b>{timing(d, key)}</b>
                    </div>
                  ))}
                </>
              ) : (
                <p>Строк уровня error в окне — {d.errors}. Нет HTTP-статусов.</p>
              )}
              <p>
                {e.project} · {codes || 'Нет 5xx'}
                {d.http ? ' · Задержки P95' : ''}
              </p>
              {d.examples.length > 0 && (
                <details>
                  <summary>Примеры ошибок</summary>
                  {d.examples.map((r, i) => (
                    <code key={i}>
                      {utc(r.at)} · HTTP {r.status} · {values(r.ms ?? null, 'мс')}
                      <br />
                    </code>
                  ))}
                </details>
              )}
            </>
          ) : (
            <p>
              В этом окне нет связанных логов. Подключите поток через <code>./bin/connect</code> до
              начала инцидента.
            </p>
          )}
        </section>
      </div>
      <section className="card ic-guide">
        <h2>
          <BookOpen />
          {e.guide.title}
          <small>[3] · База знаний</small>
        </h2>
        <p>{e.guide.body}</p>
      </section>
    </>
  )
}

export function Incidents() {
  const [data, set] = useState<Info>()
  const [error, fail] = useState('')
  const [busy, block] = useState(false)
  const [cid, choose] = useState('')
  const [selected, pick] = useState('')
  const [revision, refresh] = useState(0)
  useEffect(() => {
    let active = true,
      timer: number
    async function poll() {
      try {
        const value = await request('/api/incidents')
        if (active) set(value)
      } catch (e) {
        if (active) fail((e as Error).message)
      }
      if (active) timer = window.setTimeout(poll, 4000)
    }
    poll()
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [revision])
  async function send(path: string, payload: object) {
    block(true)
    fail('')
    try {
      await request('/api/incidents/' + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Lens': 'local' },
        body: JSON.stringify(payload),
      })
      choose('')
      refresh((x) => x + 1)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      block(false)
    }
  }
  if (!data) return <State error={error} />
  const { cases, grant, ready, containers } = data
  const item = cases.find((x) => x.id === selected) ?? cases[0],
    e = item?.evidence
  return (
    <div className="ic">
      <div className="card ic-tools">
        <ScanSearch />
        <div>
          <h2>Авторазбор {grant ? 'включён' : ''}</h2>
          <p>
            {grant
              ? (containers.find((x) => x.cid === grant.cid)?.name ?? grant.cid.slice(0, 12)) +
                ' · до ' +
                utc(grant.expires) +
                ' UTC'
              : 'Локальный сбор включён · AI по разрешению'}
          </p>
        </div>
        {grant ? (
          <button className="btn" disabled={busy} onClick={() => send('arm', { cid: '' })}>
            Отменить разрешение
          </button>
        ) : ready ? (
          <>
            <Select icon={<Boxes />} label="Контейнер для авторазбора" set={choose} value={cid}>
              <option value="">Выберите контейнер</option>
              {containers.map((x) => (
                <option key={x.cid} value={x.cid}>
                  {x.name} · {x.cid.slice(0, 8)}
                </option>
              ))}
            </Select>
            <button
              className="btn primary"
              disabled={busy || !containers.some((x) => x.cid === cid)}
              onClick={() => send('arm', { cid })}
            >
              Разрешить один раз
            </button>
          </>
        ) : (
          <a className="btn" href="#rag">
            Подключить OpenRouter <ArrowUpRight />
          </a>
        )}
      </div>
      <p className="ic-note">
        Один платный запрос на следующий инцидент с логами за 30 минут. В OpenRouter уйдут числовая
        сводка и встроенная инструкция. Исходные строки останутся в Docker.
      </p>
      {error && (
        <p role="alert" className="red">
          {error}
        </p>
      )}
      {!item ? (
        <State empty="Пока нет инцидентов. Проверяем метрики каждые 5 секунд." />
      ) : (
        <div className="ic-grid">
          <section className="card ic-list">
            <h2>
              Инциденты <small>{cases.length} · UTC</small>
            </h2>
            {cases.map((c) => (
              <button key={c.id} aria-pressed={c.id === item.id} onClick={() => pick(c.id)}>
                <b>{c.name}</b>
                <ChevronRight />
                <small>
                  {date(c.started)} · {utc(c.started)}
                </small>
                <span>
                  {tags(c)} <em className={'ic-' + c.state}>{states[c.state]}</em>
                </span>
              </button>
            ))}
          </section>
          <div key={item.id} className="ic-body">
            <div className="ic-heading">
              <div>
                <h2>{item.name}</h2>
                <p>
                  {item.cid.slice(0, 12)} · {date(item.started)} ·{' '}
                  {e ? utc(e.lo) + ' – ' + utc(e.end) : utc(item.started)} UTC
                </p>
              </div>
              {Date.now() - item.started < 86400000 && (
                <a
                  href={
                    '?container=' +
                    item.cid +
                    (Date.now() - item.started > 840000 ? '&range=day' : '') +
                    '#metrics'
                  }
                  className="btn"
                >
                  Метрики <ArrowUpRight />
                </a>
              )}
            </div>
            {!e ? (
              <State empty="Собираем сигналы. Сводка появится после 22 секунд тишины или минуты непрерывной аномалии." />
            ) : (
              <>
                <section className="card ic-ai">
                  <h2>
                    <Sparkles />
                    {item.automatic ? 'Автоматический разбор' : 'Разбор инцидента'}
                    <small>{data.model}</small>
                  </h2>
                  {item.answer ? (
                    <div className={item.state === 'failed' ? 'red' : ''}>
                      {item.answer.split(/(\[[123]\])/).map((s, i) =>
                        /^\[[123]\]$/.test(s) ? (
                          <b key={i} className="blue">
                            {s}
                          </b>
                        ) : (
                          s
                        ),
                      )}
                    </div>
                  ) : item.state === 'running' ? (
                    <p>OpenRouter анализирует данные…</p>
                  ) : (
                    <p>Сводка готова. Проверьте данные перед отправкой в OpenRouter.</p>
                  )}
                  <div className="ic-foot">
                    <details>
                      <summary>Контекст запроса</summary>
                      <pre>{e.prompt}</pre>
                      {item.state === 'ready' &&
                        (ready ? (
                          <button
                            className="btn primary"
                            disabled={busy}
                            onClick={() => send('analyze', { id: item.id, approved: e.prompt })}
                          >
                            Отправить платный запрос
                          </button>
                        ) : (
                          <a href="#rag" className="blue">
                            Подключить OpenRouter →
                          </a>
                        ))}
                    </details>
                    {item.elapsed !== null && (
                      <small>
                        {(item.elapsed / 1000).toFixed(1)} с ·{' '}
                        {item.cost === null ? 'Стоимость неизвестна' : '$' + item.cost.toFixed(7)}
                      </small>
                    )}
                  </div>
                </section>
                <Sources e={e} />
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
