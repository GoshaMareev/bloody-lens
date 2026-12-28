import { useEffect, useState } from 'react'
import {
  Activity,
  ArrowDownLeft,
  ArrowUpRight,
  Boxes,
  Clock3,
  Cpu,
  MemoryStick,
  Pause,
  Play,
  TriangleAlert,
} from 'lucide-react'
import { Select } from './views'
import { request, url } from './api'
import './metrics.css'

const specs = [
  { key: 'cpu', title: 'CPU', value: 'c', color: '#b39aff', Icon: Cpu },
  { key: 'ram', title: 'Память', value: 'm', color: '#5cdec3', Icon: MemoryStick },
  { key: 'rx', title: 'Входящий трафик', value: 'r', color: '#74b6ff', Icon: ArrowDownLeft },
  { key: 'tx', title: 'Исходящий трафик', value: 't', color: '#e9b571', Icon: ArrowUpRight },
] as const
type Spec = (typeof specs)[number]
type Key = Spec['key']
type Row = Record<Key, number | null> & {
  cid: string
  name: string
  ts: number
  capacity: number | null
  alerts: Partial<Record<Key, number>>
}
type Point = Record<Spec['value'], number | null> & { stamp: number; flags: Key[] }
type Episode = {
  cid: string
  container: string
  metric: Key
  threshold: number
  started: number
  last: number
  peak: number
}
type Data = {
  now: number
  collector: { stamp: number; skipped: number; count: number }
  containers: Row[]
  selected: string
  series: Point[]
  incidents: Episode[]
}
const utc = (ts: number) => new Date(ts).toISOString().slice(11, 19)
const short = (n: number) => Number(n.toFixed(n < 10 ? 2 : 1)).toLocaleString('ru')
function format(k: Key, n: number | null) {
  if (n === null) return '—'
  if (k === 'cpu') return short(n) + ' %'
  const i = n >= 1024 ** 3 ? 3 : n >= 1024 ** 2 ? 2 : n >= 1024 ? 1 : 0
  return short(n / 1024 ** i) + ' ' + ['Б', 'КиБ', 'МиБ', 'ГиБ'][i] + (k === 'ram' ? '' : '/с')
}
function Chart({
  spec,
  data,
  row,
  minutes,
  hover,
  focus,
}: {
  spec: Spec
  data: Data
  row: Row
  minutes: number
  hover: number | null
  focus: (stamp: number | null) => void
}) {
  const windowMs = minutes * 60000
  const step = windowMs / 180
  const padding = Math.min(step, 5000)
  const end = Math.min(data.now, row.ts + padding)
  const first = data.series[0]?.stamp ?? end
  const start = Math.max(data.now - windowMs, Math.min(first - padding, end - 60000))
  const duration = Math.max(1000, end - start)
  const { Icon, key, color, value } = spec
  const peak = Math.max(0, ...data.series.map((p) => p[value] ?? 0))
  const top = peak || 1
  const x = (t: number) => Math.min(500, Math.max(0, ((t - start) / duration) * 500))
  const y = (n: number) => 81 - (n / top) * 74
  const segments: string[][] = []
  let last = 0
  for (const p of data.series) {
    const v = p[value]
    if (v === null) {
      last = 0
      continue
    }
    if (!last || p.stamp - last > step * 2.5) segments.push([])
    segments[segments.length - 1].push(x(p.stamp) + ',' + y(v))
    last = p.stamp
  }
  const point = hover === null ? undefined : data.series.find((p) => p.stamp === hover)
  const val = point ? point[value] : row[key]
  const alert = point ? point.flags.includes(key) : row.alerts[key]
  return (
    <section className="card metric-panel">
      <div className="metric-title">
        <Icon color={color} />
        {spec.title}
        <small>
          {point
            ? utc(point.stamp) + ' UTC'
            : peak || segments.length
              ? 'Макс. ' + format(key, peak)
              : 'Нет замеров'}
        </small>
      </div>
      <div className="metric-number">
        {format(key, val)}
        {key === 'ram' && row.capacity != null && <span>из {format('ram', row.capacity)}</span>}
        {!!alert && <TriangleAlert className="red" />}
      </div>
      <svg
        className="metric-plot"
        viewBox="0 0 500 86"
        preserveAspectRatio="none"
        role="img"
        aria-label={spec.title + ' за ' + minutes + ' минут'}
        onPointerLeave={() => focus(null)}
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect()
          const stamp = start + (duration * (e.clientX - box.left)) / box.width
          const nearest = data.series.reduce<Point | undefined>(
            (best, p) =>
              !best || Math.abs(p.stamp - stamp) < Math.abs(best.stamp - stamp) ? p : best,
            undefined,
          )
          focus(nearest && Math.abs(nearest.stamp - stamp) < step * 1.8 ? nearest.stamp : null)
        }}
      >
        <defs>
          <linearGradient id={'glow-' + key} x1="0" x2="0" y1="0" y2="1">
            <stop stopColor={color} stopOpacity=".25" />
            <stop offset="1" stopColor={color} stopOpacity=".025" />
          </linearGradient>
        </defs>
        {[7, 44, 81].map((at) => (
          <line key={at} x1="0" y1={at} x2="500" y2={at} stroke="#33343b" strokeDasharray="3 4" />
        ))}
        {segments.map((s, i) => (
          <g key={i}>
            <polygon
              fill={'url(#glow-' + key + ')'}
              points={
                s[0].split(',')[0] +
                ',81 ' +
                s.join(' ') +
                ' ' +
                s[s.length - 1].split(',')[0] +
                ',81'
              }
            />
            <polyline
              vectorEffect="non-scaling-stroke"
              points={s.join(' ')}
              stroke={color}
              strokeWidth="1.8"
              fill="none"
              strokeLinejoin="round"
            />
          </g>
        ))}
        {data.series
          .filter((p) => p[value] !== null && (p.flags.includes(key) || p === data.series.at(-1)))
          .map((p) => (
            <circle
              key={p.stamp}
              cx={x(p.stamp)}
              cy={y(p[value]!)}
              r="2.6"
              fill={p.flags.includes(key) ? '#ff737d' : color}
            />
          ))}
        {point && <line x1={x(point.stamp)} x2={x(point.stamp)} y1="0" y2="83" stroke="#9296a5" />}
      </svg>
      <div className="metric-axis">
        {[0, 1, 2, 3, 4].map((i) => (
          <span key={i}>{utc(start + (duration * i) / 4).slice(0, duration < 300000 ? 8 : 5)}</span>
        ))}
      </div>
    </section>
  )
}

export function Metrics() {
  const [page, setPage] = useState<Data>()
  const [cid, select] = useState(() => new URLSearchParams(location.search).get('container') || '')
  const [minutes, period] = useState(() =>
    new URLSearchParams(location.search).get('range') === 'day' ? '1440' : '15',
  )
  const [paused, pause] = useState(false)
  const [error, fail] = useState('')
  const [hover, focus] = useState<number | null>(null)
  const [showAll, expand] = useState(false)
  const [running, onlyRunning] = useState(false)
  const choose = (key: string) => {
    select(key)
    pause(false)
    focus(null)
  }
  useEffect(() => {
    if (paused) return
    let active = true,
      timer: number
    async function load() {
      try {
        const result: Data = await request(url('metrics', { cid, minutes }))
        if (active) {
          setPage(result)
          fail('')
          if (result.selected && cid !== result.selected) select(result.selected)
        }
      } catch (e) {
        if (active) fail((e as Error).message)
      }
      if (active) timer = window.setTimeout(load, 5000)
    }
    load()
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [minutes, cid, paused])
  const current = page?.containers.find((r) => r.cid === page.selected)
  const fresh = (ts: number) => !!page && ts === page.collector.stamp && page.now - ts <= 15000
  const online = page?.containers.filter((r) => fresh(r.ts)) || []
  const incidents = page?.incidents || []
  const active = (a: Episode) =>
    online.some((r) => r.cid === a.cid && r.alerts[a.metric] === a.started)
  const interrupted = (a: Episode) =>
    page?.containers.some((r) => r.cid === a.cid && r.ts === a.last && !fresh(r.ts))
  const missing = page && !fresh(page.collector.stamp)
  return (
    <div className="telemetry">
      <div className="metrics-tools">
        <Select icon={<Boxes />} value={page?.selected || ''} label="Контейнер" set={choose}>
          {page?.containers.map((r) => (
            <option value={r.cid} key={r.cid}>
              {r.name}
              {fresh(r.ts) ? '' : ' · архив ' + r.cid.slice(0, 6)}
            </option>
          ))}
        </Select>
        <span className={'metrics-led ' + (error || missing ? 'lost' : paused ? 'parked' : '')}>
          {error
            ? 'Нет связи'
            : paused
              ? 'Пауза'
              : !page
                ? 'Загрузка…'
                : missing
                  ? 'Нет свежих данных'
                  : online.length + ' в работе · ' + utc(page.collector.stamp) + ' UTC'}
        </span>
        <Select
          icon={<Clock3 />}
          value={minutes}
          label="Период метрик"
          set={(v) => {
            period(v)
            pause(false)
            focus(null)
          }}
        >
          <option value="15">15 минут</option>
          <option value="60">1 час</option>
          <option value="1440">24 часа</option>
        </Select>
        <button className="btn" onClick={() => pause(!paused)}>
          {paused ? <Play /> : <Pause />}
          {paused ? 'Продолжить' : 'Пауза'}
        </button>
      </div>
      {error && (
        <p className="red" role="alert">
          {error}
        </p>
      )}
      {page && missing && (
        <p className="amber">Сборщик не передаёт свежие метрики. Проверьте сервис collector.</p>
      )}
      {!!page?.collector.skipped && (
        <p className="amber">Нет замеров для контейнеров — {page.collector.skipped}</p>
      )}
      {page && current && (
        <>
          {!fresh(current.ts) && (
            <p className="amber">
              Последний замер в {utc(current.ts)} UTC. Показана история контейнера за время
              наблюдения.
            </p>
          )}
          <div className="metric-grid">
            {specs.map((spec) => (
              <Chart
                key={spec.key}
                data={page}
                spec={spec}
                row={current}
                minutes={Number(minutes)}
                hover={hover}
                focus={focus}
              />
            ))}
          </div>
          <div className="metric-legend">
            <span>CPU 100% = одно ядро</span>
            <span>Пики за {Number(minutes) / 3} с · UTC</span>
            <span>Красные точки — аномалии</span>
          </div>
        </>
      )}
      {page && (
        <section className="card metric-list">
          <div className="metric-heading">
            <h2>Контейнеры</h2>
            <button className="metric-link" onClick={() => onlyRunning(!running)}>
              {running ? 'Показать все' : 'Только активные'}
            </button>
          </div>
          <div className="mt-row mt-header">
            <span>Имя</span>
            <span>CPU</span>
            <span>Память</span>
            <span>Вход</span>
            <span>Выход</span>
          </div>
          {(running ? online : page.containers).map((r) => (
            <button
              key={r.cid}
              className={'mt-row ' + (current === r ? 'chosen' : '')}
              aria-pressed={current === r}
              onClick={() => {
                choose(r.cid)
                window.scrollTo({ top: 0, behavior: 'smooth' })
              }}
            >
              <span title={r.name + ' · ' + r.cid.slice(0, 12)}>
                <i className={!fresh(r.ts) ? 'gone' : Object.keys(r.alerts).length ? 'hot' : ''} />
                {r.name}
                {!fresh(r.ts) && ' · архив'}
              </span>
              {specs.map((s) => (
                <span data-key={s.title} key={s.key} className={r.alerts[s.key] ? 'red' : ''}>
                  {format(s.key, r[s.key])}
                </span>
              ))}
            </button>
          ))}
          {!(running ? online : page.containers).length && <p>За этот период нет данных.</p>}
        </section>
      )}
      <section className="card metric-list">
        <div className="metric-heading">
          <h2>
            Аномалии <small>{incidents.length}</small>
          </h2>
          <a className="blue" href="#incidents">
            Расследования →
          </a>
        </div>
        {!incidents.length && (
          <p>
            <Activity />
            {missing || error
              ? 'Нет актуальных данных'
              : 'За выбранный период аномалий не обнаружено.'}
          </p>
        )}
        {incidents.slice(0, showAll ? 50 : 5).map((a) => (
          <button
            className="episode"
            key={a.cid + a.metric + a.started}
            onClick={() => {
              choose(a.cid)
              window.scrollTo({ top: 0, behavior: 'smooth' })
            }}
          >
            <span className={active(a) ? 'red' : ''}>
              {active(a) ? 'Активна' : interrupted(a) ? 'Нет данных' : 'Завершена'}
            </span>
            <span>
              {utc(a.started)} – {utc(a.last)}
            </span>
            <b>{a.container}</b>
            <span>{specs.find((s) => s.key === a.metric)?.title}</span>
            <span>
              {format(a.metric, a.peak)} · порог {format(a.metric, a.threshold)}
            </span>
          </button>
        ))}
        {incidents.length > 5 && (
          <button className="metric-link more" onClick={() => expand(!showAll)}>
            {showAll ? 'Свернуть' : 'Показать все'}
          </button>
        )}
      </section>
      <details className="metric-help">
        <summary>Как определяются аномалии</summary>
        <p>
          Замеры каждые 5 секунд. Сигнал появляется после двух превышений подряд. Порог зависит от
          медианы и разброса предыдущих 60 замеров. Для CPU и памяти действуют также пороги 90%
          одного ядра и 85% лимита памяти. На графиках и в журнале видны максимумы. Прочерк означает
          отсутствие данных. Метрики всех проектов локальны.
        </p>
      </details>
    </div>
  )
}
